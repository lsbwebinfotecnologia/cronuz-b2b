import csv
import io
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, tuple_
from sqlalchemy.orm import Session
import openpyxl

from app.core.dependencies import get_current_user
from app.core.upload_security import validate_file_size_and_extension
from app.db.session import get_db
from app.models.product_address import ProductAddress
from app.models.seller_branch import SellerBranch
from app.models.user import User
from app.schemas.product_address import (
    HorusSyncResult,
    ProductAddressCreate,
    ProductAddressHorusImportRequest,
    ProductAddressHorusSyncRequest,
    ProductAddressSetDefaultRequest,
    ProductAddressSyncBatchRequest,
    ProductAddressSyncBatchResponse,
    ProductAddressUpdate,
    ProductAddressUploadSummary,
)
from app.services.horus_gavetas_service import (
    ensure_default_address_invariant,
    fetch_horus_gavetas_for_local,
    get_horus_direct_status,
    normalize_gaveta,
    normalize_isbn,
    push_gavetas_to_horus,
    resolve_branch_and_local,
    split_horus_gaveta_string,
)

router = APIRouter(prefix="/addressing", tags=["addressing"])


def _get_user_company_id(current_user: User) -> int:
    if not current_user.company_id and current_user.type == "MASTER":
        return 1
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Usuário sem empresa vinculada.",
        )
    return current_user.company_id


def _parse_int_qty(raw: Optional[str], default: int = 0) -> int:
    if raw is None:
        return default
    s = str(raw).strip().replace(",", ".")
    if not s:
        return default
    try:
        return max(0, int(float(s)))
    except Exception:
        return default


def _parse_bool_flag(raw: Optional[str]) -> Optional[bool]:
    if raw is None:
        return None
    s = str(raw).strip().upper()
    if not s:
        return None
    if s in ("S", "SIM", "TRUE", "1", "X", "YES", "Y", "PADRAO", "PADRÃO", "PRINCIPAL"):
        return True
    if s in ("N", "NAO", "NÃO", "FALSE", "0", "NO"):
        return False
    return None


def _sync_isbn_groups_to_horus(
    db: Session,
    company_id: int,
    groups: List[Tuple[int, Optional[str], str]],
    current_user: User,
    horus_mode: str = "replace",
) -> HorusSyncResult:
    """
    Recebe grupos (branch_id, cod_local_estoque, isbn), busca TODOS os endereços
    cadastrados no Cronuz para cada ISBN (ordenados por padrão/maior quantidade primeiro),
    envia concatenados como 'GAVETA1 | GAVETA2 ...' ao Horus Direct no modo escolhido
    ('replace' ou 'append') e, no modo 'append', incorpora automaticamente no Cronuz
    quaisquer gavetas anteriores que já estavam cadastradas no Horus.
    """
    clean_mode = (horus_mode or "replace").strip().lower()
    if clean_mode not in ("replace", "append"):
        clean_mode = "replace"

    if not groups:
        return HorusSyncResult(attempted=True, mode=clean_mode)

    errors: List[str] = []
    branch_ids = list({g[0] for g in groups})
    branches_map = {
        b.id: b
        for b in db.query(SellerBranch).filter(
            SellerBranch.company_id == company_id,
            SellerBranch.id.in_(branch_ids),
        ).all()
    }

    by_branch_local: Dict[Tuple[int, str], set] = {}
    for b_id, raw_loc, raw_isbn in groups:
        clean_isbn = normalize_isbn(raw_isbn)[:32]
        if not clean_isbn:
            continue
        local_val = (raw_loc or "").strip()
        if not local_val:
            br = branches_map.get(b_id)
            if br:
                if br.cod_local and str(br.cod_local).strip():
                    local_val = str(br.cod_local).strip()
                elif isinstance(br.cod_local_estoque, list) and br.cod_local_estoque:
                    local_val = str(br.cod_local_estoque[0]).strip()
        if not local_val:
            errors.append(
                f"ISBN {clean_isbn} (Filial #{b_id}): sem Local de Estoque configurado para atualizar no Horus."
            )
            continue
        by_branch_local.setdefault((b_id, local_val), set()).add(clean_isbn)

    op_user = (getattr(current_user, "name", None) or "CRONUZ").split()[0].upper()[:20]
    total_updated = 0
    total_inserted = 0
    total_not_found = 0
    total_cronuz_from_horus = 0
    not_found_sample: List[str] = []
    now = datetime.utcnow()

    for (b_id, loc_str), isbn_set in by_branch_local.items():
        isbn_list = list(isbn_set)
        all_rows: List[ProductAddress] = []
        for idx in range(0, len(isbn_list), 1000):
            chunk = isbn_list[idx:idx + 1000]
            rows = (
                db.query(ProductAddress)
                .filter(
                    ProductAddress.company_id == company_id,
                    ProductAddress.branch_id == b_id,
                    or_(
                        ProductAddress.cod_local_estoque == loc_str,
                        ProductAddress.cod_local_estoque.is_(None),
                        ProductAddress.cod_local_estoque == "",
                    ),
                    ProductAddress.isbn.in_(chunk),
                )
                .order_by(
                    ProductAddress.is_default.desc(),
                    ProductAddress.quantity.desc(),
                    ProductAddress.address.asc(),
                )
                .all()
            )
            all_rows.extend(rows)

        rows_by_isbn: Dict[str, List[ProductAddress]] = {}
        for r in all_rows:
            norm_i = normalize_isbn(r.isbn)
            rows_by_isbn.setdefault(norm_i, []).append(r)

        payload_items = []
        for norm_i, recs in rows_by_isbn.items():
            addrs = [r.address for r in recs if r.address]
            if not addrs:
                continue
            cod_hint = next((r.horus_cod_item for r in recs if r.horus_cod_item), None)
            payload_items.append({
                "isbn": norm_i,
                "horus_cod_item": cod_hint,
                "addresses": addrs,
            })

        if not payload_items:
            continue

        res = push_gavetas_to_horus(
            db=db,
            company_id=company_id,
            branch_id=b_id,
            cod_local_estoque=loc_str,
            items=payload_items,
            operator_user=op_user,
            horus_mode=clean_mode,
        )
        total_updated += int(res.get("updated") or 0)
        total_inserted += int(res.get("inserted") or 0)
        total_not_found += int(res.get("not_found") or 0)
        for nf in res.get("not_found_sample", []):
            if len(not_found_sample) < 30:
                not_found_sample.append(nf)

        synced_set = set(res.get("synced_isbns", []))
        cod_map = res.get("cod_item_by_isbn", {})
        prior_horus_map = res.get("prior_horus_gavetas_by_isbn", {})

        for norm_i, recs in rows_by_isbn.items():
            if norm_i not in synced_set:
                continue
            cod_val = cod_map.get(norm_i)
            existing_addrs = set()
            ref_title = None
            for r in recs:
                r.horus_synced_at = now
                if not r.cod_local_estoque:
                    r.cod_local_estoque = loc_str
                if cod_val and not r.horus_cod_item:
                    r.horus_cod_item = cod_val
                existing_addrs.add(normalize_gaveta(r.address))
                if not ref_title and r.title:
                    ref_title = r.title

            # No modo concatenar, incorpora no Cronuz quaisquer gavetas anteriores que estavam no Horus
            if clean_mode == "append" and prior_horus_map.get(norm_i):
                added_any = False
                for prior_gav in prior_horus_map[norm_i]:
                    clean_pg = normalize_gaveta(prior_gav)
                    if not clean_pg or clean_pg in existing_addrs:
                        continue
                    db.add(
                        ProductAddress(
                            company_id=company_id,
                            branch_id=b_id,
                            cod_local_estoque=loc_str,
                            isbn=norm_i[:32],
                            horus_cod_item=cod_val or next((r.horus_cod_item for r in recs if r.horus_cod_item), None),
                            title=ref_title,
                            address=clean_pg[:100],
                            quantity=0,
                            is_default=False,
                            horus_synced_at=now,
                            notes="Sincronizado do Horus (Concatenado)",
                            created_by_user_id=current_user.id,
                            created_at=now,
                            updated_at=now,
                        )
                    )
                    existing_addrs.add(clean_pg)
                    total_cronuz_from_horus += 1
                    added_any = True
                if added_any:
                    db.flush()
                    ensure_default_address_invariant(db, company_id, b_id, loc_str, norm_i[:32])

    db.commit()
    return HorusSyncResult(
        attempted=True,
        mode=clean_mode,
        updated=total_updated,
        inserted=total_inserted,
        not_found=total_not_found,
        cronuz_synced_from_horus=total_cronuz_from_horus,
        not_found_sample=not_found_sample,
        errors=errors[:30],
    )


@router.get("/horus-status")
def get_addressing_horus_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retorna se o seller possui Horus Direct ativo e as filiais/locais disponíveis."""
    company_id = _get_user_company_id(current_user)
    return get_horus_direct_status(db, company_id)


@router.get("", response_model=dict)
def list_addresses(
    branch_id: Optional[int] = Query(None),
    cod_local_estoque: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    only_default: bool = Query(False),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Lista os endereçamentos cadastrados com filtros, saldo distribuído por ISBN e status Horus."""
    company_id = _get_user_company_id(current_user)

    query = (
        db.query(
            ProductAddress,
            SellerBranch.nome.label("branch_name"),
            User.name.label("creator_name"),
        )
        .outerjoin(SellerBranch, ProductAddress.branch_id == SellerBranch.id)
        .outerjoin(User, ProductAddress.created_by_user_id == User.id)
        .filter(ProductAddress.company_id == company_id)
    )

    if branch_id:
        query = query.filter(ProductAddress.branch_id == branch_id)

    if cod_local_estoque:
        query = query.filter(ProductAddress.cod_local_estoque == cod_local_estoque)

    if only_default:
        query = query.filter(ProductAddress.is_default == True)

    if search:
        search_term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                ProductAddress.isbn.ilike(search_term),
                ProductAddress.horus_cod_item.ilike(search_term),
                ProductAddress.title.ilike(search_term),
                ProductAddress.address.ilike(search_term),
                ProductAddress.notes.ilike(search_term),
            )
        )

    total = query.count()
    items_raw = (
        query.order_by(ProductAddress.updated_at.desc(), ProductAddress.is_default.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )

    # Calcula soma de quantidade distribuída e qtd de endereços por (branch_id, local, isbn) em 1 query
    keys_in_page = list({
        (addr.branch_id, addr.cod_local_estoque or "", addr.isbn)
        for addr, _, _ in items_raw
    })
    group_stats: Dict[Tuple[int, str, str], Tuple[int, int]] = {}
    if keys_in_page:
        stats_rows = (
            db.query(
                ProductAddress.branch_id,
                func.coalesce(ProductAddress.cod_local_estoque, "").label("loc"),
                ProductAddress.isbn,
                func.coalesce(func.sum(ProductAddress.quantity), 0).label("tot_qty"),
                func.count(ProductAddress.id).label("cnt"),
            )
            .filter(
                ProductAddress.company_id == company_id,
                tuple_(
                    ProductAddress.branch_id,
                    func.coalesce(ProductAddress.cod_local_estoque, ""),
                    ProductAddress.isbn,
                ).in_(keys_in_page),
            )
            .group_by(
                ProductAddress.branch_id,
                func.coalesce(ProductAddress.cod_local_estoque, ""),
                ProductAddress.isbn,
            )
            .all()
        )
        for b_id, loc, isbn_k, tot_qty, cnt in stats_rows:
            group_stats[(b_id, loc, isbn_k)] = (int(tot_qty or 0), int(cnt or 0))

    items = []
    for addr, branch_name, creator_name in items_raw:
        tot_qty, addr_cnt = group_stats.get((addr.branch_id, addr.cod_local_estoque or "", addr.isbn), (int(addr.quantity or 0), 1))
        items.append(
            {
                "id": addr.id,
                "company_id": addr.company_id,
                "branch_id": addr.branch_id,
                "cod_local_estoque": addr.cod_local_estoque,
                "isbn": addr.isbn,
                "horus_cod_item": addr.horus_cod_item,
                "title": addr.title,
                "address": addr.address,
                "quantity": int(addr.quantity or 0),
                "is_default": bool(addr.is_default),
                "horus_synced_at": addr.horus_synced_at,
                "notes": addr.notes,
                "created_by_user_id": addr.created_by_user_id,
                "created_at": addr.created_at,
                "updated_at": addr.updated_at,
                "branch_name": branch_name,
                "creator_name": creator_name,
                "total_isbn_quantity": tot_qty,
                "isbn_address_count": addr_cnt,
            }
        )

    return {
        "items": items,
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": (total + per_page - 1) // per_page if per_page else 1,
    }


@router.get("/by-product")
def get_addresses_by_product(
    isbn: Optional[str] = Query(None),
    horus_cod_item: Optional[str] = Query(None),
    branch_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retorna todos os endereços de um produto específico (multi-endereço + saldo dividido + padrão Horus)."""
    company_id = _get_user_company_id(current_user)

    if not isbn and not horus_cod_item:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Informe o ISBN ou o Código do Item para consulta de endereços.",
        )

    filters = [ProductAddress.company_id == company_id]
    if branch_id:
        filters.append(ProductAddress.branch_id == branch_id)

    match_conditions = []
    if isbn:
        clean_isbn = normalize_isbn(isbn)
        match_conditions.append(ProductAddress.isbn == clean_isbn)
        match_conditions.append(ProductAddress.isbn == isbn.strip())
    if horus_cod_item:
        match_conditions.append(ProductAddress.horus_cod_item == str(horus_cod_item).strip())

    filters.append(or_(*match_conditions))

    results = (
        db.query(
            ProductAddress,
            SellerBranch.nome.label("branch_name"),
            SellerBranch.cod_empresa.label("branch_cod_empresa"),
            SellerBranch.cod_filial.label("branch_cod_filial"),
        )
        .outerjoin(SellerBranch, ProductAddress.branch_id == SellerBranch.id)
        .filter(*filters)
        .order_by(
            ProductAddress.is_default.desc(),
            ProductAddress.quantity.desc(),
            ProductAddress.address.asc(),
        )
        .all()
    )

    addresses = []
    total_qty = 0
    for addr, b_name, b_cod_empresa, b_cod_filial in results:
        q = int(addr.quantity or 0)
        total_qty += q
        addresses.append(
            {
                "id": addr.id,
                "branch_id": addr.branch_id,
                "branch_name": b_name,
                "branch_cod_empresa": b_cod_empresa,
                "branch_cod_filial": b_cod_filial,
                "cod_local_estoque": addr.cod_local_estoque,
                "isbn": addr.isbn,
                "horus_cod_item": addr.horus_cod_item,
                "title": addr.title,
                "address": addr.address,
                "quantity": q,
                "is_default": bool(addr.is_default),
                "horus_synced_at": addr.horus_synced_at,
                "notes": addr.notes,
                "updated_at": addr.updated_at,
            }
        )

    return {"addresses": addresses, "total": len(addresses), "total_quantity": total_qty}


@router.post("", response_model=dict)
def create_address(
    data: ProductAddressCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Cadastra ou atualiza um endereço de produto individual (suporta quantidade, padrão e sync direto Horus)."""
    company_id = _get_user_company_id(current_user)

    branch = (
        db.query(SellerBranch)
        .filter(SellerBranch.id == data.branch_id, SellerBranch.company_id == company_id)
        .first()
    )
    if not branch:
        raise HTTPException(status_code=404, detail="Filial não encontrada.")

    clean_isbn = normalize_isbn(data.isbn)[:32]
    clean_address = normalize_gaveta(data.address)
    clean_local = data.cod_local_estoque.strip() if data.cod_local_estoque else None
    if not clean_local:
        if branch.cod_local and str(branch.cod_local).strip():
            clean_local = str(branch.cod_local).strip()
        elif isinstance(branch.cod_local_estoque, list) and branch.cod_local_estoque:
            clean_local = str(branch.cod_local_estoque[0]).strip()

    if not clean_isbn or not clean_address:
        raise HTTPException(status_code=400, detail="ISBN e Endereço são obrigatórios.")

    existing = (
        db.query(ProductAddress)
        .filter(
            ProductAddress.company_id == company_id,
            ProductAddress.branch_id == data.branch_id,
            func.coalesce(ProductAddress.cod_local_estoque, "") == (clean_local or ""),
            ProductAddress.isbn == clean_isbn,
            ProductAddress.address == clean_address,
        )
        .first()
    )

    now = datetime.utcnow()
    created_flag = False
    if existing:
        if data.notes is not None:
            existing.notes = data.notes
        if data.title:
            existing.title = data.title.strip()
        if data.horus_cod_item:
            existing.horus_cod_item = data.horus_cod_item.strip()
        existing.quantity = max(0, int(data.quantity or 0))
        existing.updated_at = now
        target_rec = existing
    else:
        target_rec = ProductAddress(
            company_id=company_id,
            branch_id=data.branch_id,
            cod_local_estoque=clean_local,
            isbn=clean_isbn,
            horus_cod_item=data.horus_cod_item.strip() if data.horus_cod_item else None,
            title=data.title.strip() if data.title else None,
            address=clean_address,
            quantity=max(0, int(data.quantity or 0)),
            is_default=bool(data.is_default),
            notes=data.notes.strip() if data.notes else None,
            created_by_user_id=current_user.id,
            created_at=now,
            updated_at=now,
        )
        db.add(target_rec)
        db.flush()
        created_flag = True

    default_rec = ensure_default_address_invariant(
        db,
        company_id,
        data.branch_id,
        clean_local,
        clean_isbn,
        preferred_id=target_rec.id if data.is_default else None,
    )
    db.commit()
    db.refresh(target_rec)

    horus_sync = None
    if data.sync_horus and default_rec is not None:
        horus_sync = _sync_isbn_groups_to_horus(
            db,
            company_id,
            [(data.branch_id, clean_local, clean_isbn)],
            current_user,
            horus_mode=data.horus_mode,
        )

    return {
        "message": "Endereço cadastrado com sucesso." if created_flag else "Endereço atualizado com sucesso.",
        "id": target_rec.id,
        "created": created_flag,
        "is_default": bool(target_rec.is_default),
        "horus_sync": horus_sync.model_dump() if horus_sync else None,
    }


@router.put("/{address_id}", response_model=dict)
def update_address(
    address_id: int,
    data: ProductAddressUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Atualiza dados de um endereço existente (incluindo quantidade, padrão e sync direto Horus)."""
    company_id = _get_user_company_id(current_user)

    addr = (
        db.query(ProductAddress)
        .filter(ProductAddress.id == address_id, ProductAddress.company_id == company_id)
        .first()
    )
    if not addr:
        raise HTTPException(status_code=404, detail="Registro de endereço não encontrado.")

    old_group = (addr.branch_id, addr.cod_local_estoque or "", addr.isbn)

    if data.branch_id is not None:
        branch = (
            db.query(SellerBranch)
            .filter(SellerBranch.id == data.branch_id, SellerBranch.company_id == company_id)
            .first()
        )
        if not branch:
            raise HTTPException(status_code=404, detail="Filial não encontrada.")
        addr.branch_id = data.branch_id

    if data.address is not None:
        addr.address = normalize_gaveta(data.address)
    if data.cod_local_estoque is not None:
        addr.cod_local_estoque = data.cod_local_estoque.strip() if data.cod_local_estoque else None
    if data.isbn is not None:
        addr.isbn = normalize_isbn(data.isbn)[:32]
    if data.horus_cod_item is not None:
        addr.horus_cod_item = data.horus_cod_item.strip() if data.horus_cod_item else None
    if data.title is not None:
        addr.title = data.title.strip() if data.title else None
    if data.quantity is not None:
        addr.quantity = max(0, int(data.quantity))
    if data.notes is not None:
        addr.notes = data.notes.strip() if data.notes else None

    addr.updated_at = datetime.utcnow()
    db.flush()

    default_rec = ensure_default_address_invariant(
        db,
        company_id,
        addr.branch_id,
        addr.cod_local_estoque,
        addr.isbn,
        preferred_id=addr.id if data.is_default is True else None,
    )

    new_group = (addr.branch_id, addr.cod_local_estoque or "", addr.isbn)
    if old_group != new_group:
        ensure_default_address_invariant(db, company_id, old_group[0], old_group[1], old_group[2])

    db.commit()

    horus_sync = None
    if data.sync_horus and default_rec is not None:
        horus_sync = _sync_isbn_groups_to_horus(
            db,
            company_id,
            [(addr.branch_id, addr.cod_local_estoque, addr.isbn)],
            current_user,
            horus_mode=data.horus_mode,
        )

    return {
        "message": "Endereço atualizado com sucesso.",
        "id": addr.id,
        "is_default": bool(addr.is_default),
        "horus_sync": horus_sync.model_dump() if horus_sync else None,
    }


@router.put("/{address_id}/set-default", response_model=dict)
def set_default_address(
    address_id: int,
    payload: Optional[ProductAddressSetDefaultRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Define este endereço como o Endereço Padrão (Gaveta Horus) para este produto na filial/local.
    Se sync_horus=True e Horus Direct estiver ativo, atualiza ITENS_LOCAL.NOM_GAVETA imediatamente.
    """
    company_id = _get_user_company_id(current_user)
    addr = (
        db.query(ProductAddress)
        .filter(ProductAddress.id == address_id, ProductAddress.company_id == company_id)
        .first()
    )
    if not addr:
        raise HTTPException(status_code=404, detail="Registro de endereço não encontrado.")

    default_rec = ensure_default_address_invariant(
        db,
        company_id,
        addr.branch_id,
        addr.cod_local_estoque,
        addr.isbn,
        preferred_id=addr.id,
    )
    db.commit()

    sync_horus = payload.sync_horus if payload is not None else True
    horus_mode = payload.horus_mode if payload is not None else "replace"
    horus_sync = None
    if sync_horus and default_rec is not None:
        h_status = get_horus_direct_status(db, company_id)
        if h_status["horus_sql_enabled"]:
            horus_sync = _sync_isbn_groups_to_horus(
                db,
                company_id,
                [(addr.branch_id, addr.cod_local_estoque, addr.isbn)],
                current_user,
                horus_mode=horus_mode,
            )

    return {
        "message": f"Endereço '{addr.address}' definido como Padrão (Gaveta Horus) para o ISBN {addr.isbn}.",
        "id": addr.id,
        "horus_sync": horus_sync.model_dump() if horus_sync else None,
    }


@router.post("/sync-horus", response_model=dict)
def sync_default_addresses_to_horus(
    payload: ProductAddressHorusSyncRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Sincroniza em lote todos os endereços cadastrados de uma Filial + Local de Estoque
    para o Horus Direct, concatenando múltiplas gavetas do mesmo ISBN como 'GAVETA1 | GAVETA2 ...'.
    Suporta modo 'replace' (substituir no Horus) e 'append' (concatenar com o Horus e atualizar o Cronuz).
    """
    company_id = _get_user_company_id(current_user)
    branch, cod_emp, cod_fil, cod_loc = resolve_branch_and_local(
        db, company_id, payload.branch_id, payload.cod_local_estoque, require_local=True
    )
    clean_local = str(cod_loc)

    q = db.query(ProductAddress.isbn).filter(
        ProductAddress.company_id == company_id,
        ProductAddress.branch_id == branch.id,
        or_(
            ProductAddress.cod_local_estoque == clean_local,
            ProductAddress.cod_local_estoque.is_(None),
            ProductAddress.cod_local_estoque == "",
        ),
    )
    if payload.only_unsynced:
        q = q.filter(ProductAddress.horus_synced_at.is_(None))

    distinct_isbns = [row[0] for row in q.distinct().all() if row[0]]
    if not distinct_isbns:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Nenhum endereço encontrado na filial '{branch.nome}' (Local {clean_local}) "
                "para sincronizar com o Horus."
            ),
        )

    groups = [(branch.id, clean_local, isbn_k) for isbn_k in distinct_isbns]
    horus_res = _sync_isbn_groups_to_horus(
        db=db,
        company_id=company_id,
        groups=groups,
        current_user=current_user,
        horus_mode=payload.horus_mode,
    )

    mode_lbl = "Concatenar" if horus_res.mode == "append" else "Substituir"
    extra_cronuz = (
        f", {horus_res.cronuz_synced_from_horus} gaveta(s) anterior(es) incorporada(s) no Cronuz"
        if horus_res.cronuz_synced_from_horus > 0
        else ""
    )

    return {
        "message": (
            f"Gavetas sincronizadas no Horus Direct ({branch.nome} · Local {cod_loc} · {mode_lbl}): "
            f"{horus_res.updated} atualizada(s), {horus_res.inserted} criada(s), "
            f"{horus_res.not_found} ISBN(s) não encontrado(s){extra_cronuz}."
        ),
        "horus_sync": horus_res.model_dump(),
    }


@router.post("/import-from-horus", response_model=dict)
def import_gavetas_from_horus(
    payload: ProductAddressHorusImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Importa as gavetas já cadastradas no Horus Direct para o módulo de Endereçamento do Cronuz.
    Se no Horus houver múltiplas gavetas concatenadas ('GAV1 | GAV2'), divide automaticamente
    em registros individuais estruturados no Cronuz.
    """
    company_id = _get_user_company_id(current_user)
    branch, cod_emp, cod_fil, cod_loc = resolve_branch_and_local(
        db, company_id, payload.branch_id, payload.cod_local_estoque, require_local=True
    )
    clean_local = str(cod_loc)

    horus_rows = fetch_horus_gavetas_for_local(db, company_id, branch.id, clean_local)
    if not horus_rows:
        return {
            "message": (
                f"Nenhuma gaveta preenchida encontrada no Horus para "
                f"'{branch.nome}' (Local {cod_loc})."
            ),
            "total_found": 0,
            "inserted": 0,
            "updated": 0,
        }

    now = datetime.utcnow()
    if payload.overwrite_existing:
        (
            db.query(ProductAddress)
            .filter(
                ProductAddress.company_id == company_id,
                ProductAddress.branch_id == branch.id,
                func.coalesce(ProductAddress.cod_local_estoque, "") == clean_local,
            )
            .delete(synchronize_session=False)
        )
        db.flush()

    existing_rows = (
        db.query(ProductAddress)
        .filter(
            ProductAddress.company_id == company_id,
            ProductAddress.branch_id == branch.id,
            func.coalesce(ProductAddress.cod_local_estoque, "") == clean_local,
        )
        .all()
    )
    existing_by_key = {(r.isbn, r.address): r for r in existing_rows}
    has_default_isbn = {r.isbn for r in existing_rows if r.is_default}

    inserted = 0
    updated = 0
    to_insert = []
    queued_keys = set()

    for h in horus_rows:
        addr_list = h.get("addresses") or [h["address"]]
        for idx_addr, addr_name in enumerate(addr_list):
            key = (h["isbn"], addr_name)
            ex = existing_by_key.get(key)
            row_qty = h["quantity"] if idx_addr == 0 else 0
            if ex:
                if h["title"] and not ex.title:
                    ex.title = h["title"]
                if h["horus_cod_item"]:
                    ex.horus_cod_item = h["horus_cod_item"]
                if ex.quantity == 0 and row_qty > 0:
                    ex.quantity = row_qty
                ex.horus_synced_at = now
                ex.updated_at = now
                updated += 1
            elif key not in queued_keys:
                queued_keys.add(key)
                is_def = h["isbn"] not in has_default_isbn
                if is_def:
                    has_default_isbn.add(h["isbn"])
                to_insert.append(
                    ProductAddress(
                        company_id=company_id,
                        branch_id=branch.id,
                        cod_local_estoque=clean_local,
                        isbn=h["isbn"],
                        horus_cod_item=h["horus_cod_item"],
                        title=h["title"],
                        address=addr_name,
                        quantity=row_qty,
                        is_default=is_def,
                        horus_synced_at=now,
                        notes="Importado do Horus Direct",
                        created_by_user_id=current_user.id,
                        created_at=now,
                        updated_at=now,
                    )
                )
                inserted += 1

    for idx in range(0, len(to_insert), 2000):
        db.bulk_save_objects(to_insert[idx:idx + 2000])
    db.commit()

    return {
        "message": (
            f"Importação de gavetas do Horus concluída ({branch.nome} · Local {cod_loc}): "
            f"{inserted} inserido(s), {updated} atualizado(s)."
        ),
        "total_found": len(horus_rows),
        "inserted": inserted,
        "updated": updated,
    }


@router.delete("/{address_id}")
def delete_address(
    address_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Exclui um registro de endereço e reelege padrão entre irmãos se necessário."""
    company_id = _get_user_company_id(current_user)

    addr = (
        db.query(ProductAddress)
        .filter(ProductAddress.id == address_id, ProductAddress.company_id == company_id)
        .first()
    )
    if not addr:
        raise HTTPException(status_code=404, detail="Registro de endereço não encontrado.")

    grp = (addr.branch_id, addr.cod_local_estoque, addr.isbn)
    was_default = bool(addr.is_default)

    db.delete(addr)
    db.flush()
    if was_default:
        ensure_default_address_invariant(db, company_id, grp[0], grp[1], grp[2])
    db.commit()
    return {"message": "Endereço removido com sucesso."}


@router.delete("/batch/delete")
def batch_delete_addresses(
    ids: List[int],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Exclui múltiplos endereços em lote e reelege padrão nos grupos afetados."""
    company_id = _get_user_company_id(current_user)

    affected_rows = (
        db.query(ProductAddress.branch_id, ProductAddress.cod_local_estoque, ProductAddress.isbn)
        .filter(ProductAddress.company_id == company_id, ProductAddress.id.in_(ids))
        .all()
    )
    affected_groups = set((r[0], r[1], r[2]) for r in affected_rows)

    deleted = (
        db.query(ProductAddress)
        .filter(ProductAddress.company_id == company_id, ProductAddress.id.in_(ids))
        .delete(synchronize_session=False)
    )
    db.flush()
    for b_id, loc, isbn_k in affected_groups:
        ensure_default_address_invariant(db, company_id, b_id, loc, isbn_k)
    db.commit()
    return {"message": f"{deleted} endereços removidos com sucesso.", "deleted_count": deleted}


@router.post("/sync-batch", response_model=ProductAddressSyncBatchResponse)
def sync_batch_addresses(
    payload: ProductAddressSyncBatchRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Sincroniza em lote os itens bipados no modo Coletor Mobile / Offline.
    Suporta quantidade distribuída por endereço, marcação de endereço padrão
    e atualização direta de gavetas (ITENS_LOCAL.NOM_GAVETA) no Horus Direct (sync_horus=True).
    """
    company_id = _get_user_company_id(current_user)

    if not payload.items:
        return ProductAddressSyncBatchResponse(
            inserted_count=0, updated_count=0, total_received=0, errors=[]
        )

    inserted = 0
    updated = 0
    errors = []
    now = datetime.utcnow()

    branches_map = {
        b.id: b
        for b in db.query(SellerBranch).filter(SellerBranch.company_id == company_id).all()
    }

    # Agrupa bips idênticos dentro do mesmo lote somando quantidades (caso operador bipe o mesmo ISBN 3x na mesma prateleira!)
    aggregated: Dict[Tuple[int, str, str, str], Dict[str, Any]] = {}
    for idx, item in enumerate(payload.items):
        if item.branch_id not in branches_map:
            errors.append(f"Linha {idx + 1}: Filial {item.branch_id} inválida ou não pertence à empresa.")
            continue

        clean_isbn = normalize_isbn(item.isbn)[:32]
        clean_address = normalize_gaveta(item.address)
        br = branches_map[item.branch_id]
        clean_local = item.cod_local_estoque.strip() if item.cod_local_estoque else None
        if not clean_local:
            if br.cod_local and str(br.cod_local).strip():
                clean_local = str(br.cod_local).strip()
            elif isinstance(br.cod_local_estoque, list) and br.cod_local_estoque:
                clean_local = str(br.cod_local_estoque[0]).strip()

        if not clean_isbn or not clean_address:
            errors.append(f"Linha {idx + 1}: ISBN e Endereço são obrigatórios.")
            continue

        qty = max(0, int(item.quantity if item.quantity is not None else 1))
        key = (item.branch_id, clean_local or "", clean_isbn, clean_address)
        if key not in aggregated:
            aggregated[key] = {
                "branch_id": item.branch_id,
                "cod_local_estoque": clean_local,
                "isbn": clean_isbn,
                "address": clean_address,
                "quantity": qty,
                "is_default": bool(item.is_default),
                "title": item.title.strip() if item.title else None,
                "horus_cod_item": item.horus_cod_item.strip() if item.horus_cod_item else None,
                "notes": item.notes.strip() if item.notes else None,
            }
        else:
            aggregated[key]["quantity"] += qty
            if item.is_default:
                aggregated[key]["is_default"] = True
            if item.title and not aggregated[key]["title"]:
                aggregated[key]["title"] = item.title.strip()
            if item.horus_cod_item and not aggregated[key]["horus_cod_item"]:
                aggregated[key]["horus_cod_item"] = item.horus_cod_item.strip()
            if item.notes:
                aggregated[key]["notes"] = item.notes.strip()

    touched_groups: Dict[Tuple[int, str, str], Optional[int]] = {}

    for agg in aggregated.values():
        try:
            existing = (
                db.query(ProductAddress)
                .filter(
                    ProductAddress.company_id == company_id,
                    ProductAddress.branch_id == agg["branch_id"],
                    func.coalesce(ProductAddress.cod_local_estoque, "") == (agg["cod_local_estoque"] or ""),
                    ProductAddress.isbn == agg["isbn"],
                    ProductAddress.address == agg["address"],
                )
                .first()
            )

            if existing:
                if agg["notes"]:
                    existing.notes = agg["notes"]
                if agg["title"] and not existing.title:
                    existing.title = agg["title"]
                if agg["horus_cod_item"] and not existing.horus_cod_item:
                    existing.horus_cod_item = agg["horus_cod_item"]
                existing.quantity = int(existing.quantity or 0) + int(agg["quantity"] or 0)
                existing.updated_at = now
                rec_id = existing.id
                updated += 1
            else:
                new_record = ProductAddress(
                    company_id=company_id,
                    branch_id=agg["branch_id"],
                    cod_local_estoque=agg["cod_local_estoque"],
                    isbn=agg["isbn"],
                    horus_cod_item=agg["horus_cod_item"],
                    title=agg["title"],
                    address=agg["address"],
                    quantity=int(agg["quantity"] or 0),
                    is_default=bool(agg["is_default"]),
                    notes=agg["notes"],
                    created_by_user_id=current_user.id,
                    created_at=now,
                    updated_at=now,
                )
                db.add(new_record)
                db.flush()
                rec_id = new_record.id
                inserted += 1

            g_key = (agg["branch_id"], agg["cod_local_estoque"] or "", agg["isbn"])
            if agg["is_default"]:
                touched_groups[g_key] = rec_id
            elif g_key not in touched_groups:
                touched_groups[g_key] = None
        except Exception as e:
            errors.append(f"ISBN {agg['isbn']}: {str(e)}")

    for (b_id, loc_str, isbn_k), pref_id in touched_groups.items():
        ensure_default_address_invariant(
            db, company_id, b_id, loc_str, isbn_k, preferred_id=pref_id
        )

    db.commit()

    horus_sync_res = None
    if payload.sync_horus and touched_groups:
        horus_sync_res = _sync_isbn_groups_to_horus(
            db,
            company_id,
            list(touched_groups.keys()),
            current_user,
            horus_mode=payload.horus_mode,
        )

    return ProductAddressSyncBatchResponse(
        inserted_count=inserted,
        updated_count=updated,
        total_received=len(payload.items),
        errors=errors[:50],
        horus_sync=horus_sync_res,
    )


@router.get("/template")
def download_addressing_template():
    """Gera e faz download de uma planilha modelo (.xlsx) com suporte a quantidade distribuída e padrão Horus."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Enderecamento"

    headers = [
        "ISBN",
        "ENDERECO",
        "QUANTIDADE",
        "PADRAO",
        "TITULO",
        "COD_ITEM",
        "COD_LOCAL_ESTOQUE",
        "OBSERVACOES",
    ]
    ws.append(headers)

    # Exemplos (incluindo multi-endereço dividido: 1 na Vitrine + 5 na Estante Padrão)
    ws.append(["9786555640000", "VITRINE-01", 1, "NAO", "Livro Exemplo 1", "102030", "1", "Exposição frente de loja"])
    ws.append(["9786555640000", "ESTANTE-B-05", 5, "SIM", "Livro Exemplo 1", "102030", "1", "Endereço principal (Gaveta Horus)"])
    ws.append(["9788535914849", "CORREDOR-3-C", 12, "SIM", "Livro Exemplo 2", "104050", "1", ""])

    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = max(max_len + 4, 15)

    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)

    filename = "modelo_enderecamento_produtos.xlsx"
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.post("/upload", response_model=ProductAddressUploadSummary)
async def upload_addressing_sheet(
    file: UploadFile = File(...),
    branch_id: int = Form(...),
    cod_local_estoque: Optional[str] = Form(None),
    mode: str = Form("append"),  # "append" ou "replace"
    sync_horus: bool = Form(False),
    horus_mode: str = Form("replace"),  # "replace" ou "append"
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Importa planilha Excel (.xlsx) ou CSV para endereçamento de produtos.
    - Validação mandatória de até 10 MB.
    - Suporta QUANTIDADE distribuída por endereço e coluna PADRAO (SIM/NAO).
    - Suporta atualização direta das gavetas (ITENS_LOCAL.NOM_GAVETA) no Horus Direct (sync_horus=True).
    """
    company_id = _get_user_company_id(current_user)

    validate_file_size_and_extension(file, category="sheet")

    branch = (
        db.query(SellerBranch)
        .filter(SellerBranch.id == branch_id, SellerBranch.company_id == company_id)
        .first()
    )
    if not branch:
        raise HTTPException(status_code=404, detail="Filial selecionada não existe ou não pertence à sua empresa.")

    content = await file.read()
    filename_lower = (file.filename or "").lower()

    rows = []
    if filename_lower.endswith(".xlsx"):
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
        sheet = wb.active
        raw_rows = list(sheet.iter_rows(values_only=True))
        if not raw_rows:
            raise HTTPException(status_code=400, detail="A planilha está vazia.")

        headers = [str(c or "").strip().upper() for c in raw_rows[0]]
        for r in raw_rows[1:]:
            if not any(r):
                continue
            row_dict = {}
            for idx, h in enumerate(headers):
                if idx < len(r):
                    val = r[idx]
                    row_dict[h] = str(val).strip() if val is not None else ""
            rows.append(row_dict)
    else:
        text_data = content.decode("utf-8-sig", errors="replace")
        sample = text_data[:2048]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=";,|\t,")
            delimiter = dialect.delimiter
        except Exception:
            delimiter = ";" if ";" in sample else ","

        reader = csv.DictReader(io.StringIO(text_data), delimiter=delimiter)
        for r in reader:
            clean_r = {str(k or "").strip().upper(): str(v or "").strip() for k, v in r.items() if k}
            if any(clean_r.values()):
                rows.append(clean_r)

    if not rows:
        raise HTTPException(status_code=400, detail="Nenhum registro encontrado no arquivo.")

    clean_default_local = cod_local_estoque.strip() if cod_local_estoque else None
    if not clean_default_local:
        if branch.cod_local and str(branch.cod_local).strip():
            clean_default_local = str(branch.cod_local).strip()
        elif isinstance(branch.cod_local_estoque, list) and branch.cod_local_estoque:
            clean_default_local = str(branch.cod_local_estoque[0]).strip()

    if mode == "replace":
        del_query = db.query(ProductAddress).filter(
            ProductAddress.company_id == company_id,
            ProductAddress.branch_id == branch_id,
        )
        if clean_default_local:
            del_query = del_query.filter(ProductAddress.cod_local_estoque == clean_default_local)
        del_query.delete(synchronize_session=False)
        db.commit()

    total_rows = len(rows)
    inserted = 0
    updated = 0
    skipped = 0
    errors = []
    now = datetime.utcnow()

    def _find_field(row: dict, keys: List[str]) -> Optional[str]:
        for k in keys:
            for actual_k, val in row.items():
                if k == actual_k or k in actual_k:
                    return val
        return None

    isbn_keys = ["ISBN", "BARRAS", "CODIGO DE BARRAS", "COD_BARRA", "EAN"]
    addr_keys = ["ENDERECO", "ENDEREÇO", "GAVETA", "LOCALIZACAO", "LOCALIZAÇÃO", "POSICAO", "POSIÇÃO", "PRATELEIRA"]
    qty_keys = ["QUANTIDADE", "QTD", "QTDE", "SALDO", "ESTOQUE"]
    default_keys = ["PADRAO", "PADRÃO", "PRINCIPAL", "DEFAULT", "HORUS_PADRAO"]
    title_keys = ["TITULO", "TÍTULO", "NOME", "DESCRICAO", "DESCRIÇÃO"]
    cod_item_keys = ["COD_ITEM", "CODIGO ITEM", "CÓDIGO ITEM", "COD ITEM"]
    local_keys = ["COD_LOCAL_ESTOQUE", "LOCAL_ESTOQUE", "LOCAL DE ESTOQUE", "LOCAL ESTOQUE", "COD_LOCAL"]
    notes_keys = ["OBSERVACOES", "OBSERVAÇÕES", "NOTAS", "OBS"]

    touched_groups: Dict[Tuple[int, str, str], Optional[int]] = {}

    for idx, r in enumerate(rows):
        line_num = idx + 2
        raw_isbn = _find_field(r, isbn_keys)
        raw_addr = _find_field(r, addr_keys)

        if not raw_isbn or not raw_addr:
            skipped += 1
            if len(errors) < 30:
                errors.append(f"Linha {line_num}: ISBN e Endereço são obrigatórios.")
            continue

        clean_isbn = normalize_isbn(raw_isbn)[:32]
        addr_parts = split_horus_gaveta_string(raw_addr)
        if not clean_isbn or not addr_parts:
            skipped += 1
            continue

        row_local = _find_field(r, local_keys) or clean_default_local
        if row_local:
            row_local = row_local.strip()
            if row_local.endswith(".0"):
                row_local = row_local[:-2]

        raw_qty = _find_field(r, qty_keys)
        qty_val = _parse_int_qty(raw_qty, default=0) if raw_qty is not None and raw_qty != "" else None
        is_def_flag = _parse_bool_flag(_find_field(r, default_keys))

        raw_title = _find_field(r, title_keys)
        clean_title = raw_title.strip()[:255] if raw_title else None

        raw_cod_item = _find_field(r, cod_item_keys)
        clean_cod_item = raw_cod_item.strip() if raw_cod_item else None
        if clean_cod_item and clean_cod_item.endswith(".0"):
            clean_cod_item = clean_cod_item[:-2]

        raw_notes = _find_field(r, notes_keys)
        clean_notes = raw_notes.strip()[:255] if raw_notes else None

        g_key = (branch_id, row_local or "", clean_isbn)
        for idx_part, clean_addr in enumerate(addr_parts):
            part_qty = qty_val if idx_part == 0 else (0 if qty_val is not None else None)
            part_def = bool(is_def_flag) if idx_part == 0 else False

            existing = (
                db.query(ProductAddress)
                .filter(
                    ProductAddress.company_id == company_id,
                    ProductAddress.branch_id == branch_id,
                    func.coalesce(ProductAddress.cod_local_estoque, "") == (row_local or ""),
                    ProductAddress.isbn == clean_isbn,
                    ProductAddress.address == clean_addr,
                )
                .first()
            )

            if existing:
                if clean_notes:
                    existing.notes = clean_notes
                if clean_title:
                    existing.title = clean_title
                if clean_cod_item:
                    existing.horus_cod_item = clean_cod_item
                if part_qty is not None:
                    existing.quantity = part_qty
                existing.updated_at = now
                rec_id = existing.id
                updated += 1
            else:
                new_record = ProductAddress(
                    company_id=company_id,
                    branch_id=branch_id,
                    cod_local_estoque=row_local,
                    isbn=clean_isbn,
                    horus_cod_item=clean_cod_item,
                    title=clean_title,
                    address=clean_addr,
                    quantity=part_qty if part_qty is not None else 0,
                    is_default=part_def,
                    notes=clean_notes,
                    created_by_user_id=current_user.id,
                    created_at=now,
                    updated_at=now,
                )
                db.add(new_record)
                db.flush()
                rec_id = new_record.id
                inserted += 1

            if part_def and is_def_flag is True:
                touched_groups[g_key] = rec_id
            elif g_key not in touched_groups:
                touched_groups[g_key] = None

    for (b_id, loc_str, isbn_k), pref_id in touched_groups.items():
        ensure_default_address_invariant(
            db, company_id, b_id, loc_str, isbn_k, preferred_id=pref_id
        )

    db.commit()

    horus_sync_res = None
    if sync_horus and touched_groups:
        horus_sync_res = _sync_isbn_groups_to_horus(
            db,
            company_id,
            list(touched_groups.keys()),
            current_user,
            horus_mode=horus_mode,
        )

    return ProductAddressUploadSummary(
        total_rows=total_rows,
        inserted=inserted,
        updated=updated,
        skipped=skipped,
        errors=errors[:30],
        horus_sync=horus_sync_res,
    )
