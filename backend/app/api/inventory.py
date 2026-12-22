import io
import os
import csv
import json
import math
import time
import secrets
import logging
import threading
from datetime import datetime
from typing import Any, Dict, Optional, List
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import func, text, desc, case, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert
import openpyxl

from app.db.session import get_db, SessionLocal
from app.core import dependencies, security
from app.core.upload_security import validate_file_size_and_extension, read_file_safely
from app.integrators.horus_sql_client import HorusSQLClient
from app.models import user as user_models
from app.models.company import Company
from app.models.seller_branch import SellerBranch
from app.models.product_address import ProductAddress
from app.models.inventory import (
    Inventory,
    InventoryItem,
    InventorySession,
    InventoryScan,
    InventoryStatus,
    SessionStatus,
    SessionType,
)
from app.schemas import inventory as inv_schemas
from app.services.horus_gavetas_service import (
    count_horus_catalog_items,
    ensure_default_address_invariant,
    fetch_horus_catalog_chunk_keyset,
    get_horus_direct_status,
    normalize_gaveta,
    normalize_isbn,
    push_gavetas_to_horus,
    resolve_branch_and_local,
)

router = APIRouter(prefix="/companies/{company_id}/inventory", tags=["inventory"])
public_router = APIRouter(prefix="/inventory/public", tags=["inventory-public"])
logger = logging.getLogger("cronuz.inventory")


def _assert_inventory_access(current_user: user_models.User, company_id: int, db: Session) -> Company:
    """Valida se o usuário tem permissão para acessar o inventário da empresa."""
    user_type = getattr(current_user.type, "value", str(current_user.type))
    if user_type != "MASTER" and current_user.company_id != company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso restrito a esta empresa.")
    
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Empresa não encontrada.")
    
    if user_type != "MASTER" and not getattr(company, "has_inventory_module", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, 
            detail="Módulo de Inventário não está ativo para esta empresa. Contate o administrador."
        )
    
    return company


def _get_inventory_by_token(access_token: str, db: Session) -> Inventory:
    """Busca o inventário pelo token público garantindo que o acesso esteja ativo."""
    inv = db.query(Inventory).filter(Inventory.access_token == access_token).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link de inventário inválido ou inexistente.")
    if not getattr(inv, "is_public_access_enabled", True):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="O acesso rápido por link a este inventário foi desativado pelo gestor.")
    return inv


# ======================================================================
# ROTAS AUTENTICADAS DO GESTOR (ROUTER)
# ======================================================================

# ----------------------------------------------------------------------
# 1. Listagem e Criação de Inventários
# ----------------------------------------------------------------------
@router.get("", response_model=List[inv_schemas.InventoryResponse])
def list_inventories(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    
    inventories = (
        db.query(Inventory)
        .filter(Inventory.company_id == company_id)
        .order_by(desc(Inventory.created_at))
        .all()
    )
    
    result = []
    for inv in inventories:
        total_scanned = (
            db.query(func.coalesce(func.sum(InventoryScan.quantity), 0))
            .filter(InventoryScan.inventory_id == inv.id)
            .scalar()
        )
        total_sessions = db.query(func.count(InventorySession.id)).filter(InventorySession.inventory_id == inv.id).scalar()
        open_sessions = (
            db.query(func.count(InventorySession.id))
            .filter(InventorySession.inventory_id == inv.id, InventorySession.status == SessionStatus.ABERTA.value)
            .scalar()
        )
        
        # Garante token se inventário for antigo
        if not inv.access_token:
            inv.access_token = secrets.token_urlsafe(32)
            db.commit()

        branch_name = None
        if getattr(inv, "branch_id", None):
            br = db.query(SellerBranch.nome).filter(SellerBranch.id == inv.branch_id).first()
            branch_name = br[0] if br else None

        inv_dict = {
            "id": inv.id,
            "company_id": inv.company_id,
            "code": inv.code,
            "name": inv.name,
            "status": inv.status,
            "description": inv.description,
            "total_expected_skus": inv.total_expected_skus,
            "total_scanned_items": int(total_scanned or 0),
            "total_sessions": int(total_sessions or 0),
            "open_sessions": int(open_sessions or 0),
            "access_token": inv.access_token,
            "is_public_access_enabled": inv.is_public_access_enabled,
            "supervisor_pin": inv.supervisor_pin or "1234",
            "require_third_count": getattr(inv, "require_third_count", False),
            "branch_id": getattr(inv, "branch_id", None),
            "cod_local_estoque": getattr(inv, "cod_local_estoque", None),
            "branch_name": branch_name,
            "created_by_user_id": inv.created_by_user_id,
            "finalized_by_user_id": inv.finalized_by_user_id,
            "finalized_at": inv.finalized_at,
            "created_at": inv.created_at,
            "updated_at": inv.updated_at,
        }
        result.append(inv_schemas.InventoryResponse(**inv_dict))
        
    return result


@router.get("/horus-direct/status")
def get_inventory_horus_direct_status(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    """Retorna se o seller tem Horus Direct ativo e as filiais/locais configurados."""
    _assert_inventory_access(current_user, company_id, db)
    return get_horus_direct_status(db, company_id)


@router.get("/search-isbn")
def search_isbn_across_inventories(
    company_id: int,
    isbn: str = Query(..., min_length=1),
    status_filter: str = Query("ALL"),
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    """
    Pesquisa rápida e indexada por ISBN em todos os inventários da empresa
    filtrados pelo status selecionado (EM_ANDAMENTO, AUDITANDO, FINALIZADO, CANCELADO ou ALL).
    Retorna em quais inventários o item foi contado, suas prateleiras e quantidades validadas
    (respeitando 1ª/2ª/3ª contagem e ignorando sessões canceladas).
    """
    _assert_inventory_access(current_user, company_id, db)

    raw_q = (isbn or "").strip()
    clean_q = normalize_isbn(raw_q)
    if not clean_q and not raw_q:
        raise HTTPException(status_code=400, detail="Informe um ISBN para pesquisar.")

    clean_status = (status_filter or "ALL").strip().upper()
    valid_statuses = {
        "ALL",
        InventoryStatus.EM_ANDAMENTO.value,
        InventoryStatus.AUDITANDO.value,
        InventoryStatus.FINALIZADO.value,
        InventoryStatus.CANCELADO.value,
    }
    if clean_status not in valid_statuses:
        clean_status = "ALL"

    inv_query = (
        db.query(Inventory, SellerBranch.nome.label("branch_name"))
        .outerjoin(SellerBranch, Inventory.branch_id == SellerBranch.id)
        .filter(Inventory.company_id == company_id)
    )
    if clean_status != "ALL":
        inv_query = inv_query.filter(Inventory.status == clean_status)

    inv_rows = inv_query.order_by(desc(Inventory.created_at)).all()
    if not inv_rows:
        return {
            "query": raw_q,
            "normalized_isbn": clean_q,
            "status_filter": clean_status,
            "searched_inventories_count": 0,
            "total_inventories_found": 0,
            "total_shelves": 0,
            "total_quantity": 0,
            "item": None,
            "inventories": [],
        }

    inv_ids = [inv.id for inv, _ in inv_rows]
    inv_meta_map: Dict[int, Dict[str, Any]] = {}
    for inv, branch_name in inv_rows:
        inv_meta_map[inv.id] = {
            "inventory_id": inv.id,
            "code": inv.code,
            "name": inv.name,
            "status": inv.status,
            "branch_name": branch_name,
            "cod_local_estoque": getattr(inv, "cod_local_estoque", None),
            "created_at": inv.created_at,
            "finalized_at": inv.finalized_at,
        }

    isbn_candidates = list({c for c in (raw_q, clean_q) if c})

    # 1. Busca exata usando o índice composto idx_inv_scan_isbn_inventory (alta performance)
    exact_sql = text("""
        SELECT
            sc.inventory_id,
            sc.isbn,
            s.location,
            SUM(CASE WHEN s.round_number = 1 THEN sc.quantity ELSE 0 END) AS c1,
            SUM(CASE WHEN s.round_number = 2 THEN sc.quantity ELSE 0 END) AS c2,
            SUM(CASE WHEN s.round_number >= 3 THEN sc.quantity ELSE 0 END) AS c3,
            MAX(CASE WHEN s.round_number >= 3 THEN 1 ELSE 0 END) AS has_c3,
            MAX(sc.scanned_at) AS last_scanned_at,
            STRING_AGG(DISTINCT COALESCE(NULLIF(TRIM(s.operator_name), ''), 'Operador'), ', ') AS operators
        FROM inv_inventory_scan sc
        JOIN inv_inventory_session s ON sc.session_id = s.id
        WHERE sc.inventory_id = ANY(:inv_ids)
          AND sc.isbn = ANY(:isbns)
          AND s.status != 'CANCELADA'
        GROUP BY sc.inventory_id, sc.isbn, s.location
    """)
    scan_rows = db.execute(exact_sql, {"inv_ids": inv_ids, "isbns": isbn_candidates}).fetchall()

    # 2. Fallback controlado por trecho do ISBN (se busca exata não encontrou e termo >= 5 chars)
    if not scan_rows and len(clean_q) >= 5:
        partial_sql = text("""
            SELECT
                sc.inventory_id,
                sc.isbn,
                s.location,
                SUM(CASE WHEN s.round_number = 1 THEN sc.quantity ELSE 0 END) AS c1,
                SUM(CASE WHEN s.round_number = 2 THEN sc.quantity ELSE 0 END) AS c2,
                SUM(CASE WHEN s.round_number >= 3 THEN sc.quantity ELSE 0 END) AS c3,
                MAX(CASE WHEN s.round_number >= 3 THEN 1 ELSE 0 END) AS has_c3,
                MAX(sc.scanned_at) AS last_scanned_at,
                STRING_AGG(DISTINCT COALESCE(NULLIF(TRIM(s.operator_name), ''), 'Operador'), ', ') AS operators
            FROM inv_inventory_scan sc
            JOIN inv_inventory_session s ON sc.session_id = s.id
            WHERE sc.inventory_id = ANY(:inv_ids)
              AND sc.isbn ILIKE :pattern
              AND s.status != 'CANCELADA'
            GROUP BY sc.inventory_id, sc.isbn, s.location
            LIMIT 200
        """)
        scan_rows = db.execute(
            partial_sql, {"inv_ids": inv_ids, "pattern": f"%{clean_q}%"}
        ).fetchall()

    # Agrupa por inventário respeitando contagem validada (3ª > 2ª > 1ª)
    grouped_by_inv: Dict[int, List[Dict[str, Any]]] = {}
    matched_isbns = set()
    matched_inv_ids = set()

    for r in scan_rows:
        inv_id_r = int(r[0])
        isbn_r = str(r[1])
        loc_r = str(r[2])
        c1, c2, c3, has_c3 = int(r[3] or 0), int(r[4] or 0), int(r[5] or 0), int(r[6] or 0)
        last_scanned = r[7]
        operators = r[8]

        val_qty = c3 if (c3 > 0 or has_c3 == 1) else (c2 if c2 > 0 else c1)
        if val_qty <= 0:
            continue

        has_div = (c2 > 0 and c1 != c2 and has_c3 == 0)
        matched_isbns.add(isbn_r)
        matched_inv_ids.add(inv_id_r)

        grouped_by_inv.setdefault(inv_id_r, []).append({
            "isbn": isbn_r,
            "location": loc_r,
            "quantity": val_qty,
            "count_1": c1,
            "count_2": c2,
            "count_3": c3,
            "has_divergence": has_div,
            "operators": operators,
            "last_scanned_at": last_scanned.isoformat() if last_scanned else None,
        })

    # Busca metadados (título, editora, categoria) na base de itens (indexado)
    item_meta = None
    item_meta_by_isbn: Dict[str, Dict[str, Any]] = {}
    lookup_inv_ids = list(matched_inv_ids) if matched_inv_ids else inv_ids
    lookup_isbns = list(matched_isbns) if matched_isbns else isbn_candidates

    meta_rows = (
        db.query(
            InventoryItem.isbn,
            InventoryItem.title,
            InventoryItem.publisher,
            InventoryItem.category,
        )
        .filter(
            InventoryItem.inventory_id.in_(lookup_inv_ids),
            InventoryItem.isbn.in_(lookup_isbns),
        )
        .limit(50)
        .all()
    )
    for m_isbn, m_title, m_pub, m_cat in meta_rows:
        if m_isbn not in item_meta_by_isbn and m_title:
            item_meta_by_isbn[m_isbn] = {
                "isbn": m_isbn,
                "title": m_title,
                "publisher": m_pub,
                "category": m_cat,
            }
    if item_meta_by_isbn:
        first_key = next(iter(item_meta_by_isbn))
        item_meta = item_meta_by_isbn[first_key]
    elif matched_isbns:
        first_isbn = sorted(matched_isbns)[0]
        item_meta = {"isbn": first_isbn, "title": f"Item {first_isbn}", "publisher": None, "category": None}

    inventories_out: List[Dict[str, Any]] = []
    grand_total_qty = 0
    grand_total_shelves = 0

    # Preserva ordenação por data de abertura (mais recente primeiro)
    for inv, _ in inv_rows:
        shelves = grouped_by_inv.get(inv.id)
        if not shelves:
            continue
        shelves.sort(key=lambda x: (-x["quantity"], x["location"]))
        inv_qty = sum(s["quantity"] for s in shelves)
        grand_total_qty += inv_qty
        grand_total_shelves += len(shelves)

        meta = inv_meta_map[inv.id]
        inventories_out.append({
            "inventory_id": meta["inventory_id"],
            "code": meta["code"],
            "name": meta["name"],
            "status": meta["status"],
            "branch_name": meta["branch_name"],
            "cod_local_estoque": meta["cod_local_estoque"],
            "created_at": meta["created_at"].isoformat() if meta["created_at"] else None,
            "finalized_at": meta["finalized_at"].isoformat() if meta["finalized_at"] else None,
            "total_quantity": inv_qty,
            "shelves_count": len(shelves),
            "has_divergence": any(s["has_divergence"] for s in shelves),
            "shelves": [
                {
                    **s,
                    "title": (item_meta_by_isbn.get(s["isbn"]) or {}).get("title"),
                }
                for s in shelves
            ],
        })

    return {
        "query": raw_q,
        "normalized_isbn": clean_q,
        "status_filter": clean_status,
        "searched_inventories_count": len(inv_rows),
        "total_inventories_found": len(inventories_out),
        "total_shelves": grand_total_shelves,
        "total_quantity": grand_total_qty,
        "matched_isbns": sorted(matched_isbns),
        "item": item_meta,
        "inventories": inventories_out,
    }


@router.post("", response_model=inv_schemas.InventoryResponse)
def create_inventory(
    company_id: int,
    payload: inv_schemas.InventoryCreate,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    
    code = payload.code
    if not code or not code.strip():
        now = datetime.now()
        count_year = (
            db.query(func.count(Inventory.id))
            .filter(Inventory.company_id == company_id)
            .scalar()
            or 0
        )
        code = f"INV-{now.year}-{str(count_year + 1).zfill(3)}"
    
    access_token = secrets.token_urlsafe(32)

    branch_name = None
    if payload.branch_id:
        br = db.query(SellerBranch).filter(
            SellerBranch.id == payload.branch_id,
            SellerBranch.company_id == company_id,
        ).first()
        if not br:
            raise HTTPException(status_code=404, detail="Filial selecionada não encontrada.")
        branch_name = br.nome

    new_inv = Inventory(
        company_id=company_id,
        code=code.strip(),
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        status=InventoryStatus.EM_ANDAMENTO.value,
        total_expected_skus=0,
        access_token=access_token,
        is_public_access_enabled=True,
        supervisor_pin=payload.supervisor_pin.strip() if payload.supervisor_pin else "1234",
        branch_id=payload.branch_id,
        cod_local_estoque=payload.cod_local_estoque.strip() if payload.cod_local_estoque else None,
        created_by_user_id=current_user.id,
    )
    db.add(new_inv)
    db.commit()
    db.refresh(new_inv)
    
    return inv_schemas.InventoryResponse(
        id=new_inv.id,
        company_id=new_inv.company_id,
        code=new_inv.code,
        name=new_inv.name,
        status=new_inv.status,
        description=new_inv.description,
        total_expected_skus=new_inv.total_expected_skus,
        total_scanned_items=0,
        total_sessions=0,
        open_sessions=0,
        access_token=new_inv.access_token,
        is_public_access_enabled=new_inv.is_public_access_enabled,
        supervisor_pin=new_inv.supervisor_pin or "1234",
        require_third_count=getattr(new_inv, "require_third_count", False),
        branch_id=new_inv.branch_id,
        cod_local_estoque=new_inv.cod_local_estoque,
        branch_name=branch_name,
        created_by_user_id=new_inv.created_by_user_id,
        finalized_by_user_id=None,
        finalized_at=None,
        created_at=new_inv.created_at,
        updated_at=new_inv.updated_at,
    )


# ----------------------------------------------------------------------
# 2. Detalhes de um Inventário Específico
# ----------------------------------------------------------------------
@router.get("/{inventory_id}", response_model=inv_schemas.InventoryResponse)
def get_inventory(
    company_id: int,
    inventory_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")
    
    # Garante token se estiver vazio
    if not inv.access_token:
        inv.access_token = secrets.token_urlsafe(32)
        db.commit()

    total_scanned = (
        db.query(func.coalesce(func.sum(InventoryScan.quantity), 0))
        .filter(InventoryScan.inventory_id == inv.id)
        .scalar()
    )
    total_sessions = db.query(func.count(InventorySession.id)).filter(InventorySession.inventory_id == inv.id).scalar()
    open_sessions = (
        db.query(func.count(InventorySession.id))
        .filter(InventorySession.inventory_id == inv.id, InventorySession.status == SessionStatus.ABERTA.value)
        .scalar()
    )

    branch_name = None
    if getattr(inv, "branch_id", None):
        br = db.query(SellerBranch.nome).filter(SellerBranch.id == inv.branch_id).first()
        branch_name = br[0] if br else None
    
    return inv_schemas.InventoryResponse(
        id=inv.id,
        company_id=inv.company_id,
        code=inv.code,
        name=inv.name,
        status=inv.status,
        description=inv.description,
        total_expected_skus=inv.total_expected_skus,
        total_scanned_items=int(total_scanned or 0),
        total_sessions=int(total_sessions or 0),
        open_sessions=int(open_sessions or 0),
        access_token=inv.access_token,
        is_public_access_enabled=inv.is_public_access_enabled,
        supervisor_pin=inv.supervisor_pin or "1234",
        require_third_count=getattr(inv, "require_third_count", False),
        branch_id=getattr(inv, "branch_id", None),
        cod_local_estoque=getattr(inv, "cod_local_estoque", None),
        branch_name=branch_name,
        created_by_user_id=inv.created_by_user_id,
        finalized_by_user_id=inv.finalized_by_user_id,
        finalized_at=inv.finalized_at,
        created_at=inv.created_at,
        updated_at=inv.updated_at,
    )


# ----------------------------------------------------------------------
# 2.5. Carga Segura em Lotes via Horus Direct (Suporta 200k-500k+ itens)
# ----------------------------------------------------------------------
_HORUS_INV_IMPORT_LOCK = threading.Lock()


def _horus_import_state_path(inventory_id: int) -> str:
    return f"/tmp/cronuz_inv_horus_import_{int(inventory_id)}.json"


def _load_horus_import_state(inventory_id: int) -> Dict[str, Any]:
    path = _horus_import_state_path(inventory_id)
    state: Dict[str, Any] = {}
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fp:
                state = json.load(fp) or {}
        except Exception:
            state = {}

    if not state:
        return {
            "inventory_id": inventory_id,
            "status": "idle",
            "phase": "idle",
            "cancel_requested": False,
            "total_items": 0,
            "processed_items": 0,
            "with_gaveta_count": 0,
            "total_expected_skus": 0,
            "current_batch": 0,
            "total_batches": 0,
            "batch_size": 5000,
            "percent": 0,
            "completed_safely": False,
            "message": "",
            "error_detail": None,
        }

    # Proteção contra worker órfão/interrompido (sem heartbeat há > 120s)
    if state.get("status") == "running":
        hb = float(state.get("heartbeat_ts") or 0)
        if hb > 0 and (time.time() - hb > 120):
            state["status"] = "error"
            state["phase"] = "error"
            state["completed_safely"] = False
            state["error_detail"] = (
                "O processo de carga em segundo plano foi interrompido inesperadamente. "
                "Clique em iniciar novamente para retomar com segurança."
            )
            state["message"] = "Carga interrompida antes do fechamento seguro."
            _save_horus_import_state(inventory_id, state)

    return state


def _save_horus_import_state(inventory_id: int, state: Dict[str, Any]) -> None:
    state["heartbeat_ts"] = time.time()
    state["updated_at"] = datetime.now().isoformat()
    path = _horus_import_state_path(inventory_id)
    tmp_path = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fp:
            json.dump(state, fp, ensure_ascii=False)
        os.replace(tmp_path, path)
    except Exception as exc:
        logger.warning(f"[InventoryHorusImport] Falha ao gravar progresso inv={inventory_id}: {exc}")
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass


def _run_horus_inventory_import_worker(
    company_id: int,
    inventory_id: int,
    branch_id: int,
    branch_name: str,
    cod_emp: int,
    cod_fil: int,
    cod_loc: int,
    total_items: int,
    only_with_stock: bool,
    batch_size: int = 5000,
) -> None:
    """
    Worker em background para carga segura em lotes (keyset pagination COD_ITEM > last_id).
    Suporta bases de 200k-500k+ produtos sem estourar memória RAM nem timeout HTTP.
    """
    db = SessionLocal()
    conn = None
    clean_local_str = str(cod_loc)
    total_batches = max(1, math.ceil(total_items / batch_size)) if total_items > 0 else 1

    state = _load_horus_import_state(inventory_id)
    state.update({
        "status": "running",
        "phase": "importing",
        "total_items": total_items,
        "total_batches": total_batches,
        "batch_size": batch_size,
        "message": (
            f"Iniciando importação segura em {total_batches} lote(s) "
            f"({total_items:,} itens estimados)...".replace(",", ".")
        ),
    })
    _save_horus_import_state(inventory_id, state)

    try:
        # Carrega endereços já existentes no Cronuz (padrão primeiro) para enriquecer itens sem gaveta
        cronuz_addr_rows = (
            db.query(ProductAddress.isbn, ProductAddress.address)
            .filter(
                ProductAddress.company_id == company_id,
                ProductAddress.branch_id == branch_id,
                func.coalesce(ProductAddress.cod_local_estoque, "") == clean_local_str,
            )
            .order_by(ProductAddress.is_default.desc(), ProductAddress.quantity.desc(), ProductAddress.id.asc())
            .all()
        )
        cronuz_default_by_isbn: Dict[str, str] = {}
        for c_isbn, c_addr in cronuz_addr_rows:
            norm_i = normalize_isbn(c_isbn)
            if norm_i and norm_i not in cronuz_default_by_isbn and c_addr:
                cronuz_default_by_isbn[norm_i] = c_addr

        client = HorusSQLClient(db, company_id)
        conn = client.create_dedicated_connection(autocommit=True, timeout=180)

        last_cod_item = 0
        current_batch = 0
        total_processed_raw = 0
        with_gaveta_count = 0

        while True:
            # Verifica se o usuário solicitou cancelamento entre lotes
            latest_state = _load_horus_import_state(inventory_id)
            if latest_state.get("cancel_requested"):
                inv_obj = db.query(Inventory).filter(Inventory.id == inventory_id).first()
                if inv_obj:
                    cnt_now = (
                        db.query(func.count(InventoryItem.id))
                        .filter(InventoryItem.inventory_id == inventory_id)
                        .scalar()
                        or 0
                    )
                    inv_obj.total_expected_skus = int(cnt_now)
                    db.commit()
                    state["total_expected_skus"] = int(cnt_now)
                state.update({
                    "status": "cancelled",
                    "phase": "cancelled",
                    "completed_safely": False,
                    "finished_at": datetime.now().isoformat(),
                    "message": (
                        f"Carga interrompida com segurança no lote {current_batch} de {total_batches}. "
                        f"{state.get('total_expected_skus', 0):,} SKU(s) já salvos na base.".replace(",", ".")
                    ),
                })
                _save_horus_import_state(inventory_id, state)
                return

            # Busca 1 lote seguro com até 3 retentativas automáticas em caso de oscilação de rede
            parsed_chunk: List[Dict[str, Any]] = []
            raw_count = 0
            new_last_cod = last_cod_item
            last_exc: Optional[Exception] = None

            for attempt in range(1, 4):
                try:
                    parsed_chunk, raw_count, new_last_cod = fetch_horus_catalog_chunk_keyset(
                        conn=conn,
                        cod_emp=cod_emp,
                        cod_fil=cod_fil,
                        cod_loc=cod_loc,
                        only_with_stock=only_with_stock,
                        last_cod_item=last_cod_item,
                        batch_size=batch_size,
                    )
                    last_exc = None
                    break
                except Exception as exc:
                    last_exc = exc
                    logger.warning(
                        f"[InventoryHorusImport] Tentativa {attempt}/3 falhou no lote {current_batch + 1} "
                        f"(inv={inventory_id}, last_cod={last_cod_item}): {exc}"
                    )
                    try:
                        if conn is not None:
                            conn.close()
                    except Exception:
                        pass
                    time.sleep(attempt * 1.5)
                    conn = client.create_dedicated_connection(autocommit=True, timeout=180)

            if last_exc is not None:
                raise last_exc

            if raw_count == 0:
                break

            current_batch += 1
            last_cod_item = new_last_cod
            total_processed_raw += raw_count

            # Deduplica ISBN dentro do próprio lote antes do UPSERT PostgreSQL
            dedup_batch: Dict[str, Dict[str, Any]] = {}
            for item in parsed_chunk:
                isbn = item["isbn"]
                loc_val = item["default_location"] or cronuz_default_by_isbn.get(isbn)
                if loc_val and isbn not in dedup_batch:
                    with_gaveta_count += 1
                dedup_batch[isbn] = {
                    "inventory_id": inventory_id,
                    "company_id": company_id,
                    "isbn": isbn,
                    "horus_cod_item": item["horus_cod_item"],
                    "title": item["title"],
                    "publisher": item["publisher"],
                    "category": item["category"],
                    "default_location": loc_val[:100] if loc_val else None,
                    "is_unregistered": False,
                }

            batch_records = list(dedup_batch.values())
            if batch_records:
                for idx in range(0, len(batch_records), 2000):
                    sub = batch_records[idx:idx + 2000]
                    stmt = pg_insert(InventoryItem).values(sub)
                    stmt = stmt.on_conflict_do_update(
                        constraint="uq_inv_item_inventory_isbn",
                        set_={
                            "horus_cod_item": stmt.excluded.horus_cod_item,
                            "title": stmt.excluded.title,
                            "publisher": stmt.excluded.publisher,
                            "category": stmt.excluded.category,
                            "default_location": func.coalesce(
                                stmt.excluded.default_location,
                                InventoryItem.default_location,
                            ),
                            "is_unregistered": False,
                        },
                    )
                    db.execute(stmt)
                db.commit()

            # Atualiza progresso em tempo real (mantém teto de 98% até o fechamento/reconciliação final)
            eff_total = max(total_items, total_processed_raw, 1)
            eff_batches = max(total_batches, current_batch)
            pct = min(98.0, round((total_processed_raw / eff_total) * 100.0, 1))
            state.update({
                "status": "running",
                "phase": "importing",
                "total_items": eff_total,
                "processed_items": total_processed_raw,
                "with_gaveta_count": with_gaveta_count,
                "current_batch": current_batch,
                "total_batches": eff_batches,
                "percent": pct,
                "message": (
                    f"Carregando lote {current_batch} de {eff_batches} · "
                    f"{total_processed_raw:,} de {eff_total:,} produtos...".replace(",", ".")
                ),
            })
            _save_horus_import_state(inventory_id, state)

            if raw_count < batch_size:
                break

        # Fase final: reconciliação segura e confirmação de fechamento
        state.update({
            "phase": "finalizing",
            "percent": 99.0,
            "message": "Validando totais e concluindo fechamento seguro da carga...",
        })
        _save_horus_import_state(inventory_id, state)

        inv_obj = db.query(Inventory).filter(Inventory.id == inventory_id).first()
        final_sku_count = (
            db.query(func.count(InventoryItem.id))
            .filter(InventoryItem.inventory_id == inventory_id)
            .scalar()
            or 0
        )
        if inv_obj:
            inv_obj.branch_id = branch_id
            inv_obj.cod_local_estoque = clean_local_str
            inv_obj.total_expected_skus = int(final_sku_count)
            db.commit()

        state.update({
            "status": "completed",
            "phase": "completed",
            "processed_items": total_processed_raw,
            "total_items": max(total_items, total_processed_raw),
            "with_gaveta_count": with_gaveta_count,
            "total_expected_skus": int(final_sku_count),
            "current_batch": current_batch,
            "total_batches": max(total_batches, current_batch),
            "percent": 100.0,
            "completed_safely": True,
            "finished_at": datetime.now().isoformat(),
            "error_detail": None,
            "message": (
                f"Carga concluída com 100% de segurança! {int(final_sku_count):,} produto(s) "
                f"validados na base ({with_gaveta_count:,} com gaveta) — Filial '{branch_name}' (Local {cod_loc})."
                .replace(",", ".")
            ),
        })
        _save_horus_import_state(inventory_id, state)
        logger.info(
            f"[InventoryHorusImport] Concluído com segurança inv={inventory_id}: "
            f"skus={final_sku_count}, processed={total_processed_raw}, batches={current_batch}"
        )
    except Exception as exc:
        logger.exception(f"[InventoryHorusImport] Erro na carga em lotes inv={inventory_id}: {exc}")
        try:
            db.rollback()
            # Reconcilia quantos itens já foram persistidos antes da falha
            partial_count = (
                db.query(func.count(InventoryItem.id))
                .filter(InventoryItem.inventory_id == inventory_id)
                .scalar()
                or 0
            )
            inv_obj = db.query(Inventory).filter(Inventory.id == inventory_id).first()
            if inv_obj:
                inv_obj.total_expected_skus = int(partial_count)
                db.commit()
            state["total_expected_skus"] = int(partial_count)
        except Exception:
            pass
        state.update({
            "status": "error",
            "phase": "error",
            "completed_safely": False,
            "finished_at": datetime.now().isoformat(),
            "error_detail": str(exc),
            "message": f"Falha na carga no lote {state.get('current_batch', 0)}: {str(exc)}",
        })
        _save_horus_import_state(inventory_id, state)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        try:
            db.close()
        except Exception:
            pass


@router.get("/{inventory_id}/import-horus-direct/status")
def get_horus_inventory_import_status(
    company_id: int,
    inventory_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    """Retorna o progresso em tempo real da carga segura em lotes do catálogo."""
    _assert_inventory_access(current_user, company_id, db)
    return _load_horus_import_state(inventory_id)


@router.post("/{inventory_id}/import-horus-direct/cancel")
def cancel_horus_inventory_import(
    company_id: int,
    inventory_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    """Solicita interrupção segura entre lotes da carga em andamento."""
    _assert_inventory_access(current_user, company_id, db)
    state = _load_horus_import_state(inventory_id)
    if state.get("status") == "running":
        state["cancel_requested"] = True
        state["message"] = "Solicitando interrupção segura após concluir o lote atual..."
        _save_horus_import_state(inventory_id, state)
    return {"message": "Cancelamento solicitado.", "progress": state}


@router.post("/{inventory_id}/import-horus-direct")
def import_inventory_catalog_from_horus_direct(
    company_id: int,
    inventory_id: int,
    payload: inv_schemas.InventoryHorusImportRequest,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    """
    Inicia a carga segura em lotes (5.000 itens/lote em segundo plano) do catálogo do Horus Direct:
      - ISBN, Título, Editora, Categoria e Gavetas
      - Retorna imediatamente com o total estimado para barra de carregamento (0% -> 100%)
      - Fechamento seguro garantido com validação de totais ao concluir.
    """
    _assert_inventory_access(current_user, company_id, db)

    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")

    if inv.status != InventoryStatus.EM_ANDAMENTO.value:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=f"Operação bloqueada. O inventário não está em andamento (Status atual: '{inv.status}').",
        )

    with _HORUS_INV_IMPORT_LOCK:
        existing_state = _load_horus_import_state(inventory_id)
        if existing_state.get("status") == "running":
            return {
                "started": False,
                "already_running": True,
                "message": "Já existe uma carga em andamento para este inventário.",
                "progress": existing_state,
            }

        # Valida filial/local e obtém a contagem exata no Horus antes de iniciar o worker
        total_items, branch, cod_emp, cod_fil, cod_loc = count_horus_catalog_items(
            db=db,
            company_id=company_id,
            branch_id=payload.branch_id,
            cod_local_estoque=payload.cod_local_estoque,
            only_with_stock=payload.only_with_stock,
        )

        # Vincula imediatamente filial e local no inventário
        inv.branch_id = branch.id
        inv.cod_local_estoque = str(cod_loc)
        db.commit()

        batch_size = 5000
        total_batches = max(1, math.ceil(total_items / batch_size)) if total_items > 0 else 1

        init_state: Dict[str, Any] = {
            "inventory_id": inventory_id,
            "company_id": company_id,
            "branch_id": branch.id,
            "branch_name": branch.nome,
            "cod_local_estoque": str(cod_loc),
            "only_with_stock": bool(payload.only_with_stock),
            "status": "running",
            "phase": "counting",
            "cancel_requested": False,
            "total_items": total_items,
            "processed_items": 0,
            "with_gaveta_count": 0,
            "total_expected_skus": int(inv.total_expected_skus or 0),
            "current_batch": 0,
            "total_batches": total_batches,
            "batch_size": batch_size,
            "percent": 1.0 if total_items > 0 else 0.0,
            "completed_safely": False,
            "started_at": datetime.now().isoformat(),
            "finished_at": None,
            "error_detail": None,
            "message": (
                f"Preparando carga segura de {total_items:,} produto(s) em {total_batches} lote(s)..."
                .replace(",", ".")
            ),
        }
        _save_horus_import_state(inventory_id, init_state)

        worker = threading.Thread(
            target=_run_horus_inventory_import_worker,
            args=(
                company_id,
                inventory_id,
                branch.id,
                branch.nome,
                cod_emp,
                cod_fil,
                cod_loc,
                total_items,
                bool(payload.only_with_stock),
                batch_size,
            ),
            daemon=True,
        )
        worker.start()

    return {
        "started": True,
        "already_running": False,
        "message": (
            f"Carga segura iniciada ({total_items:,} produtos em {total_batches} lote(s)). "
            "Acompanhe o progresso na barra de carregamento."
            .replace(",", ".")
        ),
        "progress": init_state,
    }


# ----------------------------------------------------------------------
# 2.6. Sincronização Segura em Lotes: Endereçamento Cronuz + Gavetas Horus
# ----------------------------------------------------------------------
_HORUS_SYNC_ADDR_LOCK = threading.Lock()


def _sync_addresses_state_path(inventory_id: int) -> str:
    return f"/tmp/cronuz_inv_sync_addresses_{int(inventory_id)}.json"


def _save_sync_addresses_state(inventory_id: int, state: Dict[str, Any]) -> None:
    state["heartbeat_ts"] = time.time()
    state["updated_at"] = datetime.now().isoformat()
    path = _sync_addresses_state_path(inventory_id)
    tmp_path = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fp:
            json.dump(state, fp, ensure_ascii=False)
        os.replace(tmp_path, path)
    except Exception as exc:
        logger.warning(f"[InventorySyncAddr] Falha ao gravar progresso inv={inventory_id}: {exc}")
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass


def _load_sync_addresses_state(inventory_id: int) -> Dict[str, Any]:
    path = _sync_addresses_state_path(inventory_id)
    state: Dict[str, Any] = {}
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fp:
                state = json.load(fp) or {}
        except Exception:
            state = {}

    if not state:
        return {
            "inventory_id": inventory_id,
            "status": "idle",
            "phase": "idle",
            "percent": 0.0,
            "completed_safely": False,
            "total_skus_counted": 0,
            "processed_skus": 0,
            "total_shelf_entries": 0,
            "cronuz_inserted": 0,
            "cronuz_updated": 0,
            "cronuz_synced_from_horus": 0,
            "horus_mode": "replace",
            "horus_sync": {
                "attempted": False,
                "mode": "replace",
                "updated": 0,
                "inserted": 0,
                "not_found": 0,
                "cronuz_synced_from_horus": 0,
                "not_found_sample": [],
                "errors": [],
            },
            "message": "",
            "error_detail": None,
        }

    # Watchdog contra worker órfão/interrompido (sem heartbeat há > 120s)
    if state.get("status") == "running":
        hb = float(state.get("heartbeat_ts") or 0)
        if hb > 0 and (time.time() - hb > 120):
            state["status"] = "error"
            state["phase"] = "error"
            state["completed_safely"] = False
            state["error_detail"] = (
                "A atualização em segundo plano foi interrompida antes do fechamento seguro. "
                "Clique em Confirmar Atualização novamente para concluir."
            )
            state["message"] = "Atualização interrompida antes da conclusão."
            _save_sync_addresses_state(inventory_id, state)

    return state


def _run_inventory_sync_addresses_worker(
    company_id: int,
    inventory_id: int,
    inv_code: str,
    branch_id: int,
    branch_name: str,
    clean_local_str: Optional[str],
    sync_cronuz: bool,
    sync_horus: bool,
    cronuz_mode: str,
    horus_mode: str,
    user_id: Optional[int],
    op_user: str,
) -> None:
    """
    Worker assíncrono em lotes para atualizar Endereçamento Cronuz + Gavetas no Horus Direct.
    Imune a timeout HTTP ('Failed to fetch'), com barra de progresso em tempo real (0% -> 100%)
    e confirmação explícita de fechamento seguro (completed_safely=True).
    """
    db = SessionLocal()
    state = _load_sync_addresses_state(inventory_id)
    state.update({
        "status": "running",
        "phase": "preparing",
        "percent": 4.0,
        "completed_safely": False,
        "error_detail": None,
        "message": "Apurando prateleiras e saldos validados do inventário...",
    })
    _save_sync_addresses_state(inventory_id, state)

    try:
        # 1. Apura contagens por (prateleira, isbn) respeitando rodadas 1/2/3 e ignorando CANCELADAS
        query_loc_scans = text("""
            SELECT
                s.location,
                sc.isbn,
                SUM(CASE WHEN s.round_number = 1 THEN sc.quantity ELSE 0 END) AS c1,
                SUM(CASE WHEN s.round_number = 2 THEN sc.quantity ELSE 0 END) AS c2,
                SUM(CASE WHEN s.round_number >= 3 THEN sc.quantity ELSE 0 END) AS c3,
                MAX(CASE WHEN s.round_number >= 3 THEN 1 ELSE 0 END) AS has_c3,
                MAX(it.title) AS item_title,
                MAX(it.horus_cod_item) AS item_horus_cod
            FROM inv_inventory_scan sc
            JOIN inv_inventory_session s ON sc.session_id = s.id
            LEFT JOIN inv_inventory_item it ON (it.inventory_id = sc.inventory_id AND it.isbn = sc.isbn)
            WHERE sc.inventory_id = :inv_id
              AND s.status != 'CANCELADA'
            GROUP BY s.location, sc.isbn
        """)
        rows = db.execute(query_loc_scans, {"inv_id": inventory_id}).fetchall()

        by_isbn: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            loc_raw, isbn_raw, c1, c2, c3, has_c3, item_title, item_horus_cod = (
                r[0], r[1], int(r[2] or 0), int(r[3] or 0), int(r[4] or 0), int(r[5] or 0), r[6], r[7]
            )
            val_qty = c3 if (c3 > 0 or has_c3 == 1) else (c2 if c2 > 0 else c1)
            if val_qty <= 0:
                continue
            clean_isbn = normalize_isbn(isbn_raw)
            clean_loc = normalize_gaveta(loc_raw)
            if not clean_isbn or not clean_loc:
                continue

            entry = by_isbn.setdefault(clean_isbn, {
                "isbn": clean_isbn,
                "title": (item_title or "").strip()[:255] or None,
                "horus_cod_item": (str(item_horus_cod).strip() if item_horus_cod else None),
                "shelves": {},
            })
            entry["shelves"][clean_loc] = entry["shelves"].get(clean_loc, 0) + val_qty
            if item_title and not entry["title"]:
                entry["title"] = item_title.strip()[:255]
            if item_horus_cod and not entry["horus_cod_item"]:
                entry["horus_cod_item"] = str(item_horus_cod).strip()

        if not by_isbn:
            state.update({
                "status": "error",
                "phase": "error",
                "completed_safely": False,
                "finished_at": datetime.now().isoformat(),
                "error_detail": "Nenhum item com quantidade validada > 0 foi encontrado neste inventário para sincronização.",
                "message": "Nenhum item contado encontrado para atualizar.",
            })
            _save_sync_addresses_state(inventory_id, state)
            return

        payload_for_horus: List[Dict[str, Any]] = []
        total_shelf_entries = 0
        for isbn_k, info in by_isbn.items():
            sorted_shelves = sorted(info["shelves"].items(), key=lambda kv: (-kv[1], kv[0]))
            info["sorted_shelves"] = sorted_shelves
            info["default_shelf"] = sorted_shelves[0][0]
            total_shelf_entries += len(sorted_shelves)
            payload_for_horus.append({
                "isbn": isbn_k,
                "horus_cod_item": info["horus_cod_item"],
                "addresses": [sh for sh, _ in sorted_shelves],
            })

        total_skus = len(by_isbn)
        state.update({
            "percent": 8.0,
            "total_skus_counted": total_skus,
            "total_shelf_entries": total_shelf_entries,
            "message": (
                f"{total_skus:,} SKU(s) apurados ({total_shelf_entries:,} posições físicas). "
                "Iniciando gravação em lotes...".replace(",", ".")
            ),
        })
        _save_sync_addresses_state(inventory_id, state)

        horus_result = {
            "attempted": False,
            "mode": horus_mode,
            "updated": 0,
            "inserted": 0,
            "not_found": 0,
            "cronuz_synced_from_horus": 0,
            "not_found_sample": [],
            "errors": [],
        }
        synced_isbns_set = set()
        resolved_cod_map: Dict[str, str] = {}
        prior_horus_map: Dict[str, List[str]] = {}

        # 2. Push em lotes para o Horus Direct (se solicitado)
        if sync_horus:
            def _on_horus_progress(prog: Dict[str, Any]) -> None:
                stage = prog.get("stage", "writing_horus")
                proc = int(prog.get("processed") or 0)
                tot = max(1, int(prog.get("total") or 1))
                ratio = min(1.0, proc / tot)
                if stage == "resolving":
                    pct = round(8.0 + ratio * 14.0, 1)
                    msg = f"Localizando itens no Horus ({proc:,} de {tot:,})...".replace(",", ".")
                elif stage == "reading_horus":
                    pct = round(22.0 + ratio * 10.0, 1)
                    msg = f"Lendo gavetas atuais no Horus ({proc:,} de {tot:,})...".replace(",", ".")
                else:
                    pct = round(32.0 + ratio * 40.0, 1)
                    msg = (
                        f"Gravando gavetas no Horus ({proc:,} de {tot:,} itens · "
                        f"{prog.get('updated', 0):,} atualizados, {prog.get('inserted', 0):,} criados)...".replace(",", ".")
                    )
                state.update({
                    "status": "running",
                    "phase": "syncing_horus",
                    "percent": min(72.0, pct),
                    "processed_skus": proc,
                    "horus_sync": {
                        "attempted": True,
                        "mode": horus_mode,
                        "updated": int(prog.get("updated") or 0),
                        "inserted": int(prog.get("inserted") or 0),
                        "not_found": int(prog.get("not_found") or 0),
                        "cronuz_synced_from_horus": 0,
                        "not_found_sample": [],
                        "errors": [],
                    },
                    "message": msg,
                })
                _save_sync_addresses_state(inventory_id, state)

            raw_horus = push_gavetas_to_horus(
                db=db,
                company_id=company_id,
                branch_id=branch_id,
                cod_local_estoque=clean_local_str,
                items=payload_for_horus,
                operator_user=op_user,
                horus_mode=horus_mode,
                on_progress=_on_horus_progress,
            )
            synced_isbns_set = set(raw_horus.get("synced_isbns", []))
            resolved_cod_map = raw_horus.get("cod_item_by_isbn", {})
            prior_horus_map = raw_horus.get("prior_horus_gavetas_by_isbn", {})
            horus_result = {
                "attempted": True,
                "mode": horus_mode,
                "updated": raw_horus["updated"],
                "inserted": raw_horus["inserted"],
                "not_found": raw_horus["not_found"],
                "cronuz_synced_from_horus": 0,
                "not_found_sample": raw_horus["not_found_sample"],
                "errors": raw_horus["errors"],
            }
            state.update({
                "phase": "syncing_cronuz",
                "percent": 73.0,
                "horus_sync": horus_result,
                "message": "Gavetas gravadas no Horus! Atualizando estrutura de endereçamento no Cronuz...",
            })
            _save_sync_addresses_state(inventory_id, state)

        # 3. Atualiza Endereçamento no Cronuz em lotes com progresso em tempo real
        cronuz_inserted = 0
        cronuz_updated = 0
        cronuz_synced_from_horus = 0
        now = datetime.utcnow()

        should_update_cronuz = bool(sync_cronuz or sync_horus)
        if should_update_cronuz:
            counted_isbns = list(by_isbn.keys())
            local_match = clean_local_str or ""
            effective_cronuz_mode = (
                "append"
                if (sync_horus and horus_mode == "append")
                else (cronuz_mode if sync_cronuz else "replace_counted")
            )
            cronuz_pct_start = 73.0 if sync_horus else 10.0
            cronuz_pct_span = 97.0 - cronuz_pct_start

            if effective_cronuz_mode == "replace_counted":
                chunk_size = 1000
                total_chunks = max(1, math.ceil(len(counted_isbns) / chunk_size))
                for c_idx, idx in enumerate(range(0, len(counted_isbns), chunk_size), start=1):
                    chunk_isbns = counted_isbns[idx:idx + chunk_size]
                    (
                        db.query(ProductAddress)
                        .filter(
                            ProductAddress.company_id == company_id,
                            ProductAddress.branch_id == branch_id,
                            func.coalesce(ProductAddress.cod_local_estoque, "") == local_match,
                            ProductAddress.isbn.in_(chunk_isbns),
                        )
                        .delete(synchronize_session=False)
                    )
                    new_rows = []
                    for isbn_k in chunk_isbns:
                        info = by_isbn[isbn_k]
                        cod_resolved = resolved_cod_map.get(isbn_k) or info["horus_cod_item"]
                        synced_ts = now if (isbn_k in synced_isbns_set) else None
                        for shelf_name, qty in info["sorted_shelves"]:
                            is_def = (shelf_name == info["default_shelf"])
                            new_rows.append(
                                ProductAddress(
                                    company_id=company_id,
                                    branch_id=branch_id,
                                    cod_local_estoque=clean_local_str,
                                    isbn=isbn_k[:32],
                                    horus_cod_item=cod_resolved,
                                    title=info["title"],
                                    address=shelf_name[:100],
                                    quantity=int(qty),
                                    is_default=is_def,
                                    horus_synced_at=synced_ts,
                                    notes=f"Inventário {inv_code}",
                                    created_by_user_id=user_id,
                                    created_at=now,
                                    updated_at=now,
                                )
                            )
                    if new_rows:
                        db.bulk_save_objects(new_rows)
                    db.commit()
                    cronuz_inserted += len(new_rows)
                    done_skus = min(total_skus, idx + len(chunk_isbns))
                    pct = round(cronuz_pct_start + (done_skus / max(1, total_skus)) * cronuz_pct_span, 1)
                    state.update({
                        "phase": "syncing_cronuz",
                        "percent": min(97.0, pct),
                        "processed_skus": done_skus,
                        "cronuz_inserted": cronuz_inserted,
                        "cronuz_updated": cronuz_updated,
                        "message": (
                            f"Atualizando Cronuz (lote {c_idx} de {total_chunks} · "
                            f"{done_skus:,} de {total_skus:,} SKUs)...".replace(",", ".")
                        ),
                    })
                    _save_sync_addresses_state(inventory_id, state)
            else:
                # Modo append em lotes de 500 ISBNs com commit e progresso por lote
                chunk_size = 500
                total_chunks = max(1, math.ceil(len(counted_isbns) / chunk_size))
                for c_idx, idx in enumerate(range(0, len(counted_isbns), chunk_size), start=1):
                    chunk_isbns = counted_isbns[idx:idx + chunk_size]
                    ex_rows = (
                        db.query(ProductAddress)
                        .filter(
                            ProductAddress.company_id == company_id,
                            ProductAddress.branch_id == branch_id,
                            func.coalesce(ProductAddress.cod_local_estoque, "") == local_match,
                            ProductAddress.isbn.in_(chunk_isbns),
                        )
                        .all()
                    )
                    existing_by_isbn: Dict[str, List[ProductAddress]] = {}
                    existing_map: Dict[tuple, ProductAddress] = {}
                    for ex in ex_rows:
                        existing_map[(ex.isbn, ex.address)] = ex
                        existing_by_isbn.setdefault(ex.isbn, []).append(ex)

                    for isbn_k in chunk_isbns:
                        info = by_isbn[isbn_k]
                        cod_resolved = resolved_cod_map.get(isbn_k) or info["horus_cod_item"]
                        synced_ts = now if (isbn_k in synced_isbns_set) else None
                        isbn_key32 = isbn_k[:32]
                        counted_shelf_names = set()
                        siblings = existing_by_isbn.setdefault(isbn_key32, [])
                        chosen_default: Optional[ProductAddress] = None

                        for shelf_name, qty in info["sorted_shelves"]:
                            clean_sh = shelf_name[:100]
                            counted_shelf_names.add(clean_sh)
                            is_def = (shelf_name == info["default_shelf"])
                            key = (isbn_key32, clean_sh)
                            ex = existing_map.get(key)
                            if ex:
                                ex.quantity = int(qty)
                                if info["title"] and not ex.title:
                                    ex.title = info["title"]
                                if cod_resolved:
                                    ex.horus_cod_item = cod_resolved
                                if synced_ts:
                                    ex.horus_synced_at = synced_ts
                                ex.notes = f"Inventário {inv_code}"
                                ex.updated_at = now
                                if is_def:
                                    chosen_default = ex
                                cronuz_updated += 1
                            else:
                                rec = ProductAddress(
                                    company_id=company_id,
                                    branch_id=branch_id,
                                    cod_local_estoque=clean_local_str,
                                    isbn=isbn_key32,
                                    horus_cod_item=cod_resolved,
                                    title=info["title"],
                                    address=clean_sh,
                                    quantity=int(qty),
                                    is_default=is_def,
                                    horus_synced_at=synced_ts,
                                    notes=f"Inventário {inv_code}",
                                    created_by_user_id=user_id,
                                    created_at=now,
                                    updated_at=now,
                                )
                                db.add(rec)
                                existing_map[key] = rec
                                siblings.append(rec)
                                if is_def:
                                    chosen_default = rec
                                cronuz_inserted += 1

                        # Incorpora automaticamente no Cronuz quaisquer gavetas anteriores do Horus
                        for prior_gav in prior_horus_map.get(isbn_k, []):
                            clean_pg = prior_gav[:100]
                            if not clean_pg or clean_pg in counted_shelf_names:
                                continue
                            key_pg = (isbn_key32, clean_pg)
                            ex_pg = existing_map.get(key_pg)
                            if ex_pg:
                                if synced_ts:
                                    ex_pg.horus_synced_at = synced_ts
                                if cod_resolved and not ex_pg.horus_cod_item:
                                    ex_pg.horus_cod_item = cod_resolved
                            else:
                                rec_pg = ProductAddress(
                                    company_id=company_id,
                                    branch_id=branch_id,
                                    cod_local_estoque=clean_local_str,
                                    isbn=isbn_key32,
                                    horus_cod_item=cod_resolved,
                                    title=info["title"],
                                    address=clean_pg,
                                    quantity=0,
                                    is_default=False,
                                    horus_synced_at=synced_ts,
                                    notes=f"Horus + Inventário {inv_code}",
                                    created_by_user_id=user_id,
                                    created_at=now,
                                    updated_at=now,
                                )
                                db.add(rec_pg)
                                existing_map[key_pg] = rec_pg
                                siblings.append(rec_pg)
                                cronuz_synced_from_horus += 1
                                cronuz_inserted += 1

                        # Garante invariante is_default em memória sem SELECT extra por ISBN
                        if siblings:
                            if chosen_default is None:
                                chosen_default = next((s for s in siblings if s.is_default), siblings[0])
                            for s in siblings:
                                s.is_default = (s is chosen_default)

                    db.commit()
                    done_skus = min(total_skus, idx + len(chunk_isbns))
                    pct = round(cronuz_pct_start + (done_skus / max(1, total_skus)) * cronuz_pct_span, 1)
                    state.update({
                        "phase": "syncing_cronuz",
                        "percent": min(97.0, pct),
                        "processed_skus": done_skus,
                        "cronuz_inserted": cronuz_inserted,
                        "cronuz_updated": cronuz_updated,
                        "cronuz_synced_from_horus": cronuz_synced_from_horus,
                        "message": (
                            f"Atualizando Cronuz (lote {c_idx} de {total_chunks} · "
                            f"{done_skus:,} de {total_skus:,} SKUs)...".replace(",", ".")
                        ),
                    })
                    _save_sync_addresses_state(inventory_id, state)

            # Fase final: vincula filial/local ao inventário e confirma fechamento seguro
            state.update({
                "phase": "finalizing",
                "percent": 99.0,
                "message": "Confirmando fechamento seguro da atualização...",
            })
            _save_sync_addresses_state(inventory_id, state)

            inv_obj = db.query(Inventory).filter(Inventory.id == inventory_id).first()
            if inv_obj:
                inv_obj.branch_id = branch_id
                if clean_local_str:
                    inv_obj.cod_local_estoque = clean_local_str
                db.commit()

        horus_result["cronuz_synced_from_horus"] = cronuz_synced_from_horus
        parts = []
        if should_update_cronuz:
            cronuz_msg = f"Cronuz: {cronuz_inserted} inserido(s), {cronuz_updated} atualizado(s)"
            if cronuz_synced_from_horus > 0:
                cronuz_msg += f" ({cronuz_synced_from_horus} gaveta(s) anterior(es) do Horus incorporada(s))"
            parts.append(cronuz_msg)
        if sync_horus:
            mode_lbl = "Concatenar" if horus_mode == "append" else "Substituir"
            parts.append(
                f"Horus Direct ({mode_lbl}): {horus_result['updated']} atualizado(s), "
                f"{horus_result['inserted']} criado(s), {horus_result['not_found']} não encontrado(s)"
            )

        state.update({
            "status": "completed",
            "phase": "completed",
            "percent": 100.0,
            "completed_safely": True,
            "finished_at": datetime.now().isoformat(),
            "processed_skus": total_skus,
            "total_skus_counted": total_skus,
            "total_shelf_entries": total_shelf_entries,
            "cronuz_inserted": cronuz_inserted,
            "cronuz_updated": cronuz_updated,
            "cronuz_synced_from_horus": cronuz_synced_from_horus,
            "horus_mode": horus_mode,
            "horus_sync": horus_result,
            "error_detail": None,
            "message": "Atualização 100% concluída com segurança! " + " | ".join(parts),
        })
        _save_sync_addresses_state(inventory_id, state)
        logger.info(
            f"[InventorySyncAddr] Concluído com segurança inv={inventory_id} branch={branch_name} "
            f"skus={total_skus} cronuz_ins={cronuz_inserted} cronuz_upd={cronuz_updated} "
            f"horus_upd={horus_result['updated']} horus_ins={horus_result['inserted']}"
        )
    except HTTPException as exc:
        logger.warning(f"[InventorySyncAddr] Erro HTTP controlado inv={inventory_id}: {exc.detail}")
        state.update({
            "status": "error",
            "phase": "error",
            "completed_safely": False,
            "finished_at": datetime.now().isoformat(),
            "error_detail": str(exc.detail),
            "message": f"Falha na atualização: {exc.detail}",
        })
        _save_sync_addresses_state(inventory_id, state)
    except Exception as exc:
        logger.exception(f"[InventorySyncAddr] Falha inesperada inv={inventory_id}: {exc}")
        state.update({
            "status": "error",
            "phase": "error",
            "completed_safely": False,
            "finished_at": datetime.now().isoformat(),
            "error_detail": str(exc),
            "message": f"Falha durante a atualização em lotes: {str(exc)}",
        })
        _save_sync_addresses_state(inventory_id, state)
    finally:
        db.close()


@router.get("/{inventory_id}/sync-addresses-progress")
def get_inventory_sync_addresses_progress(
    company_id: int,
    inventory_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    """Retorna o andamento em tempo real (0% -> 100%) da atualização de Endereçamento & Gavetas Horus."""
    _assert_inventory_access(current_user, company_id, db)
    return _load_sync_addresses_state(inventory_id)


@router.post("/{inventory_id}/sync-addresses")
def sync_inventory_shelves_to_addresses_and_horus(
    company_id: int,
    inventory_id: int,
    payload: inv_schemas.InventorySyncAddressesRequest,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    """
    Inicia a atualização segura em lotes (background) de Endereçamento Cronuz + Gavetas Horus Direct.
    Retorna imediatamente para evitar timeout HTTP ('Failed to fetch') e permite acompanhamento
    em tempo real via GET /{inventory_id}/sync-addresses-progress até confirmação 100% segura.
    """
    _assert_inventory_access(current_user, company_id, db)

    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")

    if inv.status not in (InventoryStatus.FINALIZADO.value, InventoryStatus.AUDITANDO.value):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Para atualizar o Endereçamento e subir as gavetas ao Horus, o inventário precisa estar em "
                f"Auditando ou Finalizado (Status atual: '{inv.status}')."
            ),
        )

    if not payload.sync_cronuz and not payload.sync_horus:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Marque ao menos um destino (Endereçamento Cronuz e/ou Gavetas no Horus Direct).",
        )

    branch, cod_emp, cod_fil, cod_loc = resolve_branch_and_local(
        db,
        company_id,
        payload.branch_id,
        payload.cod_local_estoque,
        require_local=bool(payload.sync_horus),
    )
    clean_local_str = str(cod_loc) if cod_loc is not None else (
        payload.cod_local_estoque.strip() if payload.cod_local_estoque else None
    )

    clean_horus_mode = (payload.horus_mode or "replace").strip().lower()
    if clean_horus_mode not in ("replace", "append"):
        clean_horus_mode = "replace"

    with _HORUS_SYNC_ADDR_LOCK:
        cur_state = _load_sync_addresses_state(inventory_id)
        if cur_state.get("status") == "running":
            return {
                "async": True,
                "already_running": True,
                "message": "Uma atualização já está em andamento para este inventário. Acompanhe na barra de progresso.",
                "progress": cur_state,
            }

        init_state = {
            "inventory_id": inventory_id,
            "status": "running",
            "phase": "preparing",
            "percent": 2.0,
            "completed_safely": False,
            "total_skus_counted": 0,
            "processed_skus": 0,
            "total_shelf_entries": 0,
            "branch_name": branch.nome,
            "cod_local_estoque": clean_local_str,
            "sync_cronuz": bool(payload.sync_cronuz),
            "sync_horus": bool(payload.sync_horus),
            "cronuz_mode": payload.cronuz_mode,
            "horus_mode": clean_horus_mode,
            "cronuz_inserted": 0,
            "cronuz_updated": 0,
            "cronuz_synced_from_horus": 0,
            "horus_sync": {
                "attempted": bool(payload.sync_horus),
                "mode": clean_horus_mode,
                "updated": 0,
                "inserted": 0,
                "not_found": 0,
                "cronuz_synced_from_horus": 0,
                "not_found_sample": [],
                "errors": [],
            },
            "started_at": datetime.now().isoformat(),
            "finished_at": None,
            "error_detail": None,
            "message": "Iniciando atualização segura em segundo plano...",
        }
        _save_sync_addresses_state(inventory_id, init_state)

    op_user = (getattr(current_user, "name", None) or "CRONUZ").split()[0].upper()[:20]
    worker = threading.Thread(
        target=_run_inventory_sync_addresses_worker,
        kwargs={
            "company_id": company_id,
            "inventory_id": inventory_id,
            "inv_code": inv.code,
            "branch_id": branch.id,
            "branch_name": branch.nome,
            "clean_local_str": clean_local_str,
            "sync_cronuz": bool(payload.sync_cronuz),
            "sync_horus": bool(payload.sync_horus),
            "cronuz_mode": payload.cronuz_mode,
            "horus_mode": clean_horus_mode,
            "user_id": current_user.id,
            "op_user": op_user,
        },
        daemon=True,
    )
    worker.start()

    return {
        "async": True,
        "already_running": False,
        "message": "Atualização iniciada com segurança em segundo plano. Acompanhe na barra de progresso.",
        "progress": init_state,
    }


@router.post("/{inventory_id}/regenerate-token")
def regenerate_inventory_token(
    company_id: int,
    inventory_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")
    
    inv.access_token = secrets.token_urlsafe(32)
    db.commit()
    db.refresh(inv)
    return {"access_token": inv.access_token}


# ----------------------------------------------------------------------
# 3. Carga da Base com Validação Estrita de Duplicidade
# ----------------------------------------------------------------------
@router.post("/{inventory_id}/upload-sheet")
async def upload_inventory_sheet(
    company_id: int,
    inventory_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")
    
    if inv.status != InventoryStatus.EM_ANDAMENTO.value:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=f"Operação bloqueada. O inventário não está em andamento (Status atual: '{inv.status}')."
        )
    
    validate_file_size_and_extension(file, category="sheet")
    filename = file.filename.lower()
    content = await read_file_safely(file, max_size_bytes=10 * 1024 * 1024)
    
    raw_rows = []
    
    if filename.endswith(".xlsx"):
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
        sheet = wb.active
        headers = [str(cell.value).strip().lower() if cell.value is not None else "" for cell in sheet[1]]
        
        isbn_idx = next((i for i, h in enumerate(headers) if h in ["isbn", "ean", "codigo", "codigo de barras"]), None)
        title_idx = next((i for i, h in enumerate(headers) if h in ["titulo", "título", "nome", "descricao", "descrição"]), None)
        publisher_idx = next((i for i, h in enumerate(headers) if h in ["editora", "marca", "fabricante"]), None)
        category_idx = next((i for i, h in enumerate(headers) if h in ["categoria", "secao", "seção"]), None)
        location_idx = next((i for i, h in enumerate(headers) if h in ["endereco", "endereço", "local", "localizacao", "localização", "prateleira"]), None)
        
        if isbn_idx is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Coluna 'ISBN' ou 'Código de Barras' não encontrada na planilha.")
        
        for line_num, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
            if not row or not any(row):
                continue
            isbn_val = str(row[isbn_idx]).strip() if row[isbn_idx] is not None else ""
            if not isbn_val or isbn_val == "None":
                continue
            if isbn_val.endswith(".0"):
                isbn_val = isbn_val[:-2]
            
            title_val = str(row[title_idx]).strip() if title_idx is not None and row[title_idx] is not None else "Sem Título"
            pub_val = str(row[publisher_idx]).strip() if publisher_idx is not None and row[publisher_idx] is not None else None
            cat_val = str(row[category_idx]).strip() if category_idx is not None and row[category_idx] is not None else None
            loc_val = str(row[location_idx]).strip() if location_idx is not None and row[location_idx] is not None else None
            
            raw_rows.append({
                "line": line_num,
                "isbn": isbn_val,
                "title": title_val[:255],
                "publisher": pub_val[:255] if pub_val else None,
                "category": cat_val[:100] if cat_val else None,
                "default_location": loc_val[:100] if loc_val else None,
            })
            
    elif filename.endswith(".csv"):
        text_content = ""
        for encoding in ["utf-8-sig", "utf-8", "latin-1"]:
            try:
                text_content = content.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        
        if not text_content:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Codificação do arquivo CSV não suportada.")
            
        csv_reader = csv.reader(io.StringIO(text_content), delimiter=";" if ";" in text_content[:200] else ",")
        rows_list = list(csv_reader)
        if not rows_list:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Arquivo CSV vazio.")
            
        headers = [h.strip().lower() for h in rows_list[0]]
        isbn_idx = next((i for i, h in enumerate(headers) if h in ["isbn", "ean", "codigo", "codigo de barras"]), None)
        title_idx = next((i for i, h in enumerate(headers) if h in ["titulo", "título", "nome", "descricao", "descrição"]), None)
        publisher_idx = next((i for i, h in enumerate(headers) if h in ["editora", "marca", "fabricante"]), None)
        category_idx = next((i for i, h in enumerate(headers) if h in ["categoria", "secao", "seção"]), None)
        location_idx = next((i for i, h in enumerate(headers) if h in ["endereco", "endereço", "local", "localizacao", "localização", "prateleira"]), None)
        
        if isbn_idx is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Coluna 'ISBN' não encontrada no arquivo CSV.")
            
        for line_num, row in enumerate(rows_list[1:], start=2):
            if not row or len(row) <= isbn_idx:
                continue
            isbn_val = str(row[isbn_idx]).strip()
            if not isbn_val:
                continue
            title_val = str(row[title_idx]).strip() if title_idx is not None and len(row) > title_idx else "Sem Título"
            pub_val = str(row[publisher_idx]).strip() if publisher_idx is not None and len(row) > publisher_idx else None
            cat_val = str(row[category_idx]).strip() if category_idx is not None and len(row) > category_idx else None
            loc_val = str(row[location_idx]).strip() if location_idx is not None and len(row) > location_idx else None
            
            raw_rows.append({
                "line": line_num,
                "isbn": isbn_val,
                "title": title_val[:255],
                "publisher": pub_val[:255] if pub_val else None,
                "category": cat_val[:100] if cat_val else None,
                "default_location": loc_val[:100] if loc_val else None,
            })
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Formato de arquivo inválido. Envie um arquivo .xlsx ou .csv.")

    if not raw_rows:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Nenhum item válido encontrado no arquivo.")

    # 1. Deduplica linhas da própria planilha mantendo a 1ª ocorrência de cada ISBN
    unique_raw_rows = []
    seen_isbns = set()
    for item in raw_rows:
        isbn = item["isbn"]
        if isbn not in seen_isbns:
            seen_isbns.add(isbn)
            unique_raw_rows.append(item)

    # 2. Busca itens que já existem no banco de dados para este inventário
    existing_items = (
        db.query(InventoryItem)
        .filter(InventoryItem.inventory_id == inventory_id, InventoryItem.isbn.in_(seen_isbns))
        .all()
    )
    existing_map = {item.isbn: item for item in existing_items}

    inserted_count = 0
    updated_unregistered_count = 0
    ignored_count = 0

    for it in unique_raw_rows:
        isbn = it["isbn"]
        if isbn in existing_map:
            db_item = existing_map[isbn]
            if db_item.is_unregistered:
                # Atualiza metadados do item que havia sido bipado como avulso previamente
                db_item.title = it["title"]
                db_item.publisher = it["publisher"]
                db_item.category = it["category"]
                db_item.default_location = it["default_location"]
                db_item.is_unregistered = False
                updated_unregistered_count += 1
            else:
                # Já cadastrado oficialmente: ignora conforme solicitado pelo usuário
                ignored_count += 1
        else:
            # Novo cadastro
            db.add(InventoryItem(
                inventory_id=inventory_id,
                company_id=company_id,
                isbn=isbn,
                title=it["title"],
                publisher=it["publisher"],
                category=it["category"],
                default_location=it["default_location"],
                is_unregistered=False
            ))
            inserted_count += 1

    db.commit()

    total_skus = db.query(func.count(InventoryItem.id)).filter(InventoryItem.inventory_id == inventory_id).scalar()
    inv.total_expected_skus = total_skus or 0
    db.commit()

    msg_parts = []
    if inserted_count > 0:
        msg_parts.append(f"{inserted_count} novo(s) produto(s) cadastrado(s)")
    if updated_unregistered_count > 0:
        msg_parts.append(f"{updated_unregistered_count} item(ns) avulso(s) atualizado(s)")
    if ignored_count > 0:
        msg_parts.append(f"{ignored_count} produto(s) já cadastrado(s) ignorado(s)")
    
    final_message = "; ".join(msg_parts) + "." if msg_parts else "Nenhum novo produto para cadastrar."

    return {
        "message": final_message,
        "inserted_count": inserted_count,
        "ignored_count": ignored_count,
        "updated_unregistered_count": updated_unregistered_count,
        "total_expected_skus": inv.total_expected_skus
    }


# ----------------------------------------------------------------------
# 4. Catálogo e Verificação de Prateleira (Autenticado)
# ----------------------------------------------------------------------
@router.get("/{inventory_id}/catalog-cache")
def get_catalog_cache(
    company_id: int,
    inventory_id: int,
    offset: int = Query(0, ge=0),
    limit: Optional[int] = Query(None, ge=1, le=200000),
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    query = (
        db.query(
            InventoryItem.isbn,
            InventoryItem.title,
            InventoryItem.publisher,
            InventoryItem.category,
            InventoryItem.default_location
        )
        .filter(InventoryItem.inventory_id == inventory_id)
        .order_by(InventoryItem.id)
    )
    if offset > 0:
        query = query.offset(offset)
    if limit is not None:
        query = query.limit(limit)
    items = query.all()
    return [
        {
            "isbn": it[0],
            "title": it[1],
            "publisher": it[2] or "",
            "category": it[3] or "",
            "default_location": it[4] or "",
        }
        for it in items
    ]


@router.get("/{inventory_id}/catalog-item/{isbn}")
def get_catalog_item_by_isbn(
    company_id: int,
    inventory_id: int,
    isbn: str,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    clean_isbn = isbn.strip()
    it = (
        db.query(
            InventoryItem.isbn,
            InventoryItem.title,
            InventoryItem.publisher,
            InventoryItem.category,
            InventoryItem.default_location
        )
        .filter(InventoryItem.inventory_id == inventory_id, InventoryItem.isbn == clean_isbn)
        .first()
    )
    if not it:
        return {"found": False, "item": None}
    return {
        "found": True,
        "item": {
            "isbn": it[0],
            "title": it[1],
            "publisher": it[2] or "",
            "category": it[3] or "",
            "default_location": it[4] or "",
        }
    }


@router.get("/{inventory_id}/sessions/check-location", response_model=inv_schemas.LocationCheckResponse)
def check_location(
    company_id: int,
    inventory_id: int,
    location: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    clean_loc = location.strip().upper()
    existing_session = (
        db.query(InventorySession)
        .filter(
            InventorySession.inventory_id == inventory_id,
            func.upper(InventorySession.location) == clean_loc,
            InventorySession.status != SessionStatus.CANCELADA.value
        )
        .order_by(desc(InventorySession.id))
        .first()
    )
    if not existing_session:
        return inv_schemas.LocationCheckResponse(
            location=clean_loc,
            exists=False,
            status=None,
            last_operator_name=None,
            last_operator_id=None,
            last_counted_at=None,
            total_scans_previous=0,
            session_id=None,
        )
    
    op_name = existing_session.operator_name
    if not op_name and existing_session.user_id:
        operator = db.query(user_models.User).filter(user_models.User.id == existing_session.user_id).first()
        op_name = operator.name if operator else None
    if not op_name:
        op_name = f"Operador #{existing_session.id}"
    
    return inv_schemas.LocationCheckResponse(
        location=clean_loc,
        exists=True,
        status=existing_session.status,
        last_operator_name=op_name,
        last_operator_id=existing_session.user_id,
        last_counted_at=existing_session.closed_at or existing_session.started_at,
        total_scans_previous=existing_session.total_scans,
        session_id=existing_session.id,
    )


@router.post("/{inventory_id}/sessions", response_model=inv_schemas.InventorySessionResponse)
def open_session(
    company_id: int,
    inventory_id: int,
    payload: inv_schemas.InventorySessionCreate,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")
    if inv.status != InventoryStatus.EM_ANDAMENTO.value:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=f"Contagem bloqueada. O inventário não está em andamento (Status atual: '{inv.status}')."
        )
    
    clean_loc = payload.location.strip().upper()
    if not clean_loc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Localização é obrigatória.")
    
    existing_sessions = (
        db.query(InventorySession)
        .filter(
            InventorySession.inventory_id == inventory_id,
            func.upper(InventorySession.location) == clean_loc,
            InventorySession.status != SessionStatus.CANCELADA.value
        )
        .all()
    )

    # Se o operador solicitou "continuar" contagem na prateleira existente
    if payload.mode == "continue" and existing_sessions:
        last_sess = max(existing_sessions, key=lambda s: s.id)
        last_sess.status = SessionStatus.ABERTA.value
        last_sess.closed_at = None
        if payload.operator_name:
            last_sess.operator_name = payload.operator_name
        db.commit()
        db.refresh(last_sess)
        return inv_schemas.InventorySessionResponse(
            id=last_sess.id,
            inventory_id=last_sess.inventory_id,
            company_id=last_sess.company_id,
            user_id=last_sess.user_id,
            user_name=current_user.name,
            operator_name=last_sess.operator_name,
            location=last_sess.location,
            session_type=last_sess.session_type,
            round_number=last_sess.round_number,
            status=last_sess.status,
            total_scans=last_sess.total_scans,
            started_at=last_sess.started_at,
            closed_at=last_sess.closed_at,
        )

    session_type = SessionType.CONTAGEM.value
    round_number = 1
    if existing_sessions:
        session_type = SessionType.RECONTAGEM_AUDITORIA.value
        max_round = max(s.round_number for s in existing_sessions)
        round_number = max_round + 1
    
    new_session = InventorySession(
        inventory_id=inventory_id,
        company_id=company_id,
        user_id=current_user.id,
        operator_name=payload.operator_name or current_user.name,
        location=clean_loc,
        session_type=session_type,
        round_number=round_number,
        status=SessionStatus.ABERTA.value,
        total_scans=0,
    )
    db.add(new_session)
    db.commit()
    db.refresh(new_session)
    
    return inv_schemas.InventorySessionResponse(
        id=new_session.id,
        inventory_id=new_session.inventory_id,
        company_id=new_session.company_id,
        user_id=new_session.user_id,
        user_name=current_user.name,
        operator_name=new_session.operator_name,
        location=new_session.location,
        session_type=new_session.session_type,
        round_number=new_session.round_number,
        status=new_session.status,
        total_scans=new_session.total_scans,
        started_at=new_session.started_at,
        closed_at=new_session.closed_at,
    )


@router.post("/{inventory_id}/sessions/{session_id}/scans/batch", response_model=inv_schemas.InventoryScanBatchResponse)
def sync_scans_batch(
    company_id: int,
    inventory_id: int,
    session_id: int,
    payload: inv_schemas.InventoryScanBatchRequest,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")
    if inv.status != InventoryStatus.EM_ANDAMENTO.value:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=f"Gravação de bips bloqueada. O inventário não está em andamento (Status atual: '{inv.status}')."
        )
    
    sess = db.query(InventorySession).filter(InventorySession.id == session_id, InventorySession.inventory_id == inventory_id).first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sessão não encontrada.")
    if sess.status == SessionStatus.CONCLUIDA.value:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Esta sessão já foi concluída.")
    
    if not payload.scans:
        return inv_schemas.InventoryScanBatchResponse(synced_count=0, ignored_duplicate_count=0, session_total_scans=sess.total_scans)
    
    client_uuids = [s.client_uuid for s in payload.scans]
    existing_uuids = set(
        x[0] for x in db.query(InventoryScan.client_uuid)
        .filter(InventoryScan.session_id == session_id, InventoryScan.client_uuid.in_(client_uuids))
        .all()
    )
    
    synced_count = 0
    ignored_count = 0
    
    for item in payload.scans:
        if item.client_uuid in existing_uuids:
            ignored_count += 1
            continue
        isbn_clean = item.isbn.strip()
        if not isbn_clean:
            continue
        
        item_expected = db.query(InventoryItem).filter(InventoryItem.inventory_id == inventory_id, InventoryItem.isbn == isbn_clean).first()
        clean_title = (item.title.strip() if item.title and item.title.strip() else f"Item Avulso ({isbn_clean})")
        clean_publisher = (item.publisher.strip() if item.publisher and item.publisher.strip() else None)

        if not item_expected:
            db.add(InventoryItem(
                inventory_id=inventory_id,
                company_id=company_id,
                isbn=isbn_clean,
                title=clean_title,
                publisher=clean_publisher,
                default_location=sess.location,
                is_unregistered=True
            ))
            db.flush()
        elif item_expected.is_unregistered:
            if item.title and item.title.strip() and (item_expected.title.startswith("Item Avulso") or not item_expected.title):
                item_expected.title = item.title.strip()
            if item.publisher and item.publisher.strip() and not item_expected.publisher:
                item_expected.publisher = item.publisher.strip()
        
        new_scan = InventoryScan(
            session_id=session_id,
            inventory_id=inventory_id,
            company_id=company_id,
            user_id=current_user.id,
            operator_name=item.operator_name or current_user.name,
            isbn=isbn_clean,
            location=sess.location,
            quantity=item.quantity if item.quantity > 0 else 1,
            client_uuid=item.client_uuid,
            scanned_at=item.scanned_at,
        )
        db.add(new_scan)
        existing_uuids.add(item.client_uuid)
        synced_count += 1
    
    db.commit()
    new_total = db.query(func.coalesce(func.sum(InventoryScan.quantity), 0)).filter(InventoryScan.session_id == session_id).scalar()
    sess.total_scans = int(new_total or 0)
    db.commit()
    
    return inv_schemas.InventoryScanBatchResponse(
        synced_count=synced_count,
        ignored_duplicate_count=ignored_count,
        session_total_scans=sess.total_scans
    )


@router.put("/{inventory_id}/sessions/{session_id}/close", response_model=inv_schemas.InventorySessionResponse)
def close_session(
    company_id: int,
    inventory_id: int,
    session_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    sess = db.query(InventorySession).filter(InventorySession.id == session_id, InventorySession.inventory_id == inventory_id).first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sessão não encontrada.")
    
    sess.status = SessionStatus.CONCLUIDA.value
    sess.closed_at = func.now()
    total_scans = db.query(func.coalesce(func.sum(InventoryScan.quantity), 0)).filter(InventoryScan.session_id == session_id).scalar()
    sess.total_scans = int(total_scans or 0)
    db.commit()
    db.refresh(sess)
    
    return inv_schemas.InventorySessionResponse(
        id=sess.id,
        inventory_id=sess.inventory_id,
        company_id=sess.company_id,
        user_id=sess.user_id,
        user_name=current_user.name,
        operator_name=sess.operator_name,
        location=sess.location,
        session_type=sess.session_type,
        round_number=sess.round_number,
        status=sess.status,
        total_scans=sess.total_scans,
        started_at=sess.started_at,
        closed_at=sess.closed_at,
    )


@router.put("/{inventory_id}/finalize", response_model=inv_schemas.InventoryResponse)
def finalize_inventory(
    company_id: int,
    inventory_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")
    if inv.status == InventoryStatus.FINALIZADO.value:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Este inventário já se encontra finalizado.")
    
    if getattr(inv, "require_third_count", False):
        query_pending_c3 = text("""
            SELECT s.location
            FROM inv_inventory_scan sc
            JOIN inv_inventory_session s ON sc.session_id = s.id
            WHERE sc.inventory_id = :inv_id AND s.status != 'CANCELADA'
            GROUP BY s.location, sc.isbn
            HAVING SUM(CASE WHEN s.round_number = 1 THEN sc.quantity ELSE 0 END) != SUM(CASE WHEN s.round_number = 2 THEN sc.quantity ELSE 0 END)
               AND SUM(CASE WHEN s.round_number = 2 THEN sc.quantity ELSE 0 END) > 0
               AND COUNT(CASE WHEN s.round_number >= 3 THEN 1 END) = 0
        """)
        pending_rows = db.execute(query_pending_c3, {"inv_id": inventory_id}).fetchall()
        if pending_rows:
            pending_locs = sorted(list(set(r[0] for r in pending_rows)))
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Não é possível finalizar o inventário. Existem 3ªs contagens (desempate) pendentes nas prateleiras: {', '.join(pending_locs)}"
            )

    open_sessions = (
        db.query(InventorySession)
        .filter(InventorySession.inventory_id == inventory_id, InventorySession.status == SessionStatus.ABERTA.value)
        .all()
    )
    for s in open_sessions:
        s.status = SessionStatus.CONCLUIDA.value
        s.closed_at = func.now()
    
    inv.status = InventoryStatus.FINALIZADO.value
    inv.finalized_by_user_id = current_user.id
    inv.finalized_at = func.now()
    db.commit()
    db.refresh(inv)
    
    total_scanned = db.query(func.coalesce(func.sum(InventoryScan.quantity), 0)).filter(InventoryScan.inventory_id == inv.id).scalar()
    total_sessions = db.query(func.count(InventorySession.id)).filter(InventorySession.inventory_id == inv.id).scalar()
    
    return inv_schemas.InventoryResponse(
        id=inv.id,
        company_id=inv.company_id,
        code=inv.code,
        name=inv.name,
        status=inv.status,
        description=inv.description,
        total_expected_skus=inv.total_expected_skus,
        total_scanned_items=int(total_scanned or 0),
        total_sessions=int(total_sessions or 0),
        open_sessions=0,
        access_token=inv.access_token,
        is_public_access_enabled=inv.is_public_access_enabled,
        supervisor_pin=inv.supervisor_pin or "1234",
        require_third_count=getattr(inv, "require_third_count", False),
        created_by_user_id=inv.created_by_user_id,
        finalized_by_user_id=inv.finalized_by_user_id,
        finalized_at=inv.finalized_at,
        created_at=inv.created_at,
        updated_at=inv.updated_at,
    )


@router.put("/{inventory_id}/toggle-third-count", response_model=inv_schemas.InventoryResponse)
def toggle_third_count(
    company_id: int,
    inventory_id: int,
    payload: inv_schemas.ToggleThirdCountRequest,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")
    inv.require_third_count = payload.require_third_count
    db.commit()
    db.refresh(inv)
    return get_inventory(company_id=company_id, inventory_id=inventory_id, db=db, current_user=current_user)


@router.put("/{inventory_id}/supervisor-pin", response_model=inv_schemas.InventoryResponse)
def update_supervisor_pin(
    company_id: int,
    inventory_id: int,
    payload: inv_schemas.SupervisorPinUpdateRequest,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")
    
    new_pin = payload.supervisor_pin.strip()
    if not new_pin:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A senha do supervisor não pode ser vazia.")
    
    inv.supervisor_pin = new_pin
    db.commit()
    db.refresh(inv)
    return get_inventory(company_id=company_id, inventory_id=inventory_id, db=db, current_user=current_user)


@router.put("/{inventory_id}/status")
def update_inventory_status(
    company_id: int,
    inventory_id: int,
    payload: inv_schemas.InventoryStatusUpdateRequest,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")
    
    # 1. Verificação OBRIGATÓRIA da senha do usuário seller logado
    if not payload.password or not security.verify_password(payload.password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Senha de usuário incorreta. Operação de alteração de status cancelada."
        )
    
    new_status = payload.status.strip().upper()
    valid_statuses = [s.value for s in InventoryStatus]
    if new_status not in valid_statuses:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Status '{payload.status}' é inválido. Escolha entre: {', '.join(valid_statuses)}."
        )
    
    inv.status = new_status
    
    # 2. Se for alterado para FINALIZADO ou CANCELADO, encerra automaticamente sessões em aberto
    if new_status in [InventoryStatus.FINALIZADO.value, InventoryStatus.CANCELADO.value]:
        open_sessions = (
            db.query(InventorySession)
            .filter(InventorySession.inventory_id == inventory_id, InventorySession.status == SessionStatus.ABERTA.value)
            .all()
        )
        for s in open_sessions:
            s.status = SessionStatus.CONCLUIDA.value if new_status == InventoryStatus.FINALIZADO.value else SessionStatus.CANCELADA.value
            s.closed_at = func.now()
            
        if new_status == InventoryStatus.FINALIZADO.value:
            inv.finalized_by_user_id = current_user.id
            inv.finalized_at = func.now()
            
    db.commit()
    db.refresh(inv)
    
    total_scanned = db.query(func.coalesce(func.sum(InventoryScan.quantity), 0)).filter(InventoryScan.inventory_id == inv.id).scalar()
    total_sessions = db.query(func.count(InventorySession.id)).filter(InventorySession.inventory_id == inv.id).scalar()
    open_count = db.query(func.count(InventorySession.id)).filter(InventorySession.inventory_id == inv.id, InventorySession.status == SessionStatus.ABERTA.value).scalar()
    
    return inv_schemas.InventoryResponse(
        id=inv.id,
        company_id=inv.company_id,
        code=inv.code,
        name=inv.name,
        status=inv.status,
        description=inv.description,
        total_expected_skus=inv.total_expected_skus,
        total_scanned_items=int(total_scanned or 0),
        total_sessions=int(total_sessions or 0),
        open_sessions=int(open_count or 0),
        access_token=inv.access_token,
        is_public_access_enabled=inv.is_public_access_enabled,
        supervisor_pin=inv.supervisor_pin,
        require_third_count=getattr(inv, "require_third_count", False),
        created_by_user_id=inv.created_by_user_id,
        finalized_by_user_id=inv.finalized_by_user_id,
        finalized_at=inv.finalized_at,
        created_at=inv.created_at,
        updated_at=inv.updated_at,
    )


@router.get("/{inventory_id}/sessions-list")
def list_inventory_sessions(
    company_id: int,
    inventory_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    sessions = (
        db.query(
            InventorySession.id,
            InventorySession.location,
            InventorySession.session_type,
            InventorySession.round_number,
            InventorySession.status,
            InventorySession.total_scans,
            InventorySession.started_at,
            InventorySession.closed_at,
            InventorySession.operator_name,
            user_models.User.name.label("user_name")
        )
        .outerjoin(user_models.User, InventorySession.user_id == user_models.User.id)
        .filter(InventorySession.inventory_id == inventory_id)
        .order_by(InventorySession.location, InventorySession.round_number)
        .all()
    )
    
    return [
        {
            "id": s.id,
            "location": s.location,
            "session_type": s.session_type,
            "round_number": s.round_number,
            "status": s.status,
            "total_scans": s.total_scans,
            "started_at": s.started_at,
            "closed_at": s.closed_at,
            "operator_name": s.operator_name or s.user_name or f"Operador #{s.id}",
        }
        for s in sessions
    ]


@router.put("/{inventory_id}/rename-location")
def rename_inventory_location(
    company_id: int,
    inventory_id: int,
    payload: inv_schemas.RenameLocationRequest,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")

    old_loc = (payload.old_location or "").strip().upper()
    new_loc = (payload.new_location or "").strip().upper()
    if not new_loc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="O novo nome da prateleira não pode ser vazio.")
    if old_loc == new_loc and not payload.session_id:
        return {"message": f"O nome da prateleira já é '{new_loc}'."}

    scope = (payload.scope or "all").strip().lower()

    if scope == "session" and payload.session_id:
        sess = (
            db.query(InventorySession)
            .filter(InventorySession.id == payload.session_id, InventorySession.inventory_id == inventory_id)
            .first()
        )
        if not sess:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sessão de prateleira não encontrada.")
        prev_name = sess.location
        sess.location = new_loc
        db.query(InventoryScan).filter(
            InventoryScan.inventory_id == inventory_id,
            InventoryScan.session_id == sess.id
        ).update({InventoryScan.location: new_loc}, synchronize_session=False)
        db.commit()
        return {"message": f"Prateleira da sessão #{sess.id} alterada de '{prev_name}' para '{new_loc}' com sucesso!"}

    if scope == "isbn" and payload.isbn:
        clean_isbn = payload.isbn.strip()
        src_sessions = (
            db.query(InventorySession)
            .filter(
                InventorySession.inventory_id == inventory_id,
                func.upper(InventorySession.location) == old_loc,
                InventorySession.status != SessionStatus.CANCELADA.value
            )
            .all()
        )
        if not src_sessions:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Prateleira '{old_loc}' não encontrada.")

        moved_scans = 0
        affected_sessions = set()
        for src_sess in src_sessions:
            scans_to_move = (
                db.query(InventoryScan)
                .filter(
                    InventoryScan.inventory_id == inventory_id,
                    InventoryScan.session_id == src_sess.id,
                    InventoryScan.isbn == clean_isbn
                )
                .all()
            )
            if not scans_to_move:
                continue

            target_sess = (
                db.query(InventorySession)
                .filter(
                    InventorySession.inventory_id == inventory_id,
                    func.upper(InventorySession.location) == new_loc,
                    InventorySession.round_number == src_sess.round_number,
                    InventorySession.status != SessionStatus.CANCELADA.value
                )
                .order_by(InventorySession.id.desc())
                .first()
            )
            if not target_sess:
                target_sess = InventorySession(
                    inventory_id=inventory_id,
                    company_id=company_id,
                    user_id=src_sess.user_id or current_user.id,
                    operator_name=src_sess.operator_name or current_user.name or "Gestor",
                    location=new_loc,
                    session_type=src_sess.session_type,
                    round_number=src_sess.round_number,
                    status=src_sess.status,
                    total_scans=0,
                    started_at=src_sess.started_at,
                    closed_at=src_sess.closed_at
                )
                db.add(target_sess)
                db.flush()

            for sc in scans_to_move:
                sc.session_id = target_sess.id
                sc.location = new_loc
                moved_scans += 1

            affected_sessions.add(src_sess.id)
            affected_sessions.add(target_sess.id)

        db.flush()
        for sid in affected_sessions:
            s_obj = db.query(InventorySession).filter(InventorySession.id == sid).first()
            if s_obj:
                tot = db.query(func.coalesce(func.sum(InventoryScan.quantity), 0)).filter(InventoryScan.session_id == sid).scalar()
                s_obj.total_scans = int(tot or 0)

        db.commit()
        return {
            "message": f"O produto {clean_isbn} foi movido da prateleira '{old_loc}' para '{new_loc}' com sucesso!"
        }

    # Escopo padrão ('all'): Renomeia a prateleira inteira em todas as sessões e bipagens do inventário
    target_sessions = (
        db.query(InventorySession)
        .filter(
            InventorySession.inventory_id == inventory_id,
            func.upper(InventorySession.location) == old_loc
        )
        .all()
    )
    if not target_sessions:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Prateleira '{old_loc}' não encontrada neste inventário.")

    session_ids = [s.id for s in target_sessions]
    for s in target_sessions:
        s.location = new_loc

    db.query(InventoryScan).filter(
        InventoryScan.inventory_id == inventory_id,
        or_(
            InventoryScan.session_id.in_(session_ids),
            func.upper(InventoryScan.location) == old_loc
        )
    ).update({InventoryScan.location: new_loc}, synchronize_session=False)

    db.commit()
    return {
        "message": f"Prateleira '{old_loc}' renomeada para '{new_loc}' em {len(session_ids)} sessão(ões) com sucesso!"
    }


@router.get("/{inventory_id}/discrepancies", response_model=List[inv_schemas.DiscrepancyItemResponse])
def get_discrepancies(
    company_id: int,
    inventory_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    query = text("""
        SELECT 
            s.location,
            s.round_number,
            sc.isbn,
            SUM(sc.quantity) as qty,
            STRING_AGG(DISTINCT COALESCE(NULLIF(s.operator_name, ''), NULLIF(sc.operator_name, ''), u.name), ', ') as operator_names,
            MAX(it.title) as item_title,
            MAX(it.publisher) as item_publisher,
            MAX(it.category) as item_category,
            MAX(it.default_location) as item_default_location
        FROM inv_inventory_scan sc
        JOIN inv_inventory_session s ON sc.session_id = s.id
        LEFT JOIN usr_user u ON s.user_id = u.id
        LEFT JOIN inv_inventory_item it ON (it.inventory_id = sc.inventory_id AND it.isbn = sc.isbn)
        WHERE sc.inventory_id = :inv_id AND s.status != 'CANCELADA'
        GROUP BY s.location, s.round_number, sc.isbn
    """)
    rows = db.execute(query, {"inv_id": inventory_id}).fetchall()
    
    counts_map = {}
    operators_map = {}
    items_meta = {}
    for r in rows:
        loc, round_num, isbn, qty = r[0], r[1], r[2], int(r[3] or 0)
        op_names_str = r[4] if len(r) > 4 and r[4] else None
        if isbn not in items_meta and r[5]:
            items_meta[isbn] = (r[5], r[6], r[7], r[8])
        key = (loc, isbn)
        if key not in counts_map:
            counts_map[key] = {1: 0, 2: 0}
        counts_map[key][round_num] = counts_map[key].get(round_num, 0) + qty
        
        if op_names_str:
            if key not in operators_map:
                operators_map[key] = set()
            for name in op_names_str.split(','):
                clean_name = name.strip()
                if clean_name:
                    operators_map[key].add(clean_name)
        
    results = []
    for (loc, isbn), rounds in counts_map.items():
        c1 = rounds.get(1, 0)
        c2 = rounds.get(2, 0)
        c3 = sum(qty for r_num, qty in rounds.items() if r_num >= 3)
        meta = items_meta.get(isbn)
        
        has_initial_div = (c2 > 0 and c1 != c2)
        
        if c3 > 0 or any(r_num >= 3 for r_num in rounds.keys()):
            val_qty = c3
            has_div = False
            diff = c3 - c2 if c2 > 0 else c3 - c1
        else:
            val_qty = c2 if c2 > 0 else c1
            diff = c1 - c2 if c2 > 0 else 0
            has_div = has_initial_div
            
        op_set = operators_map.get((loc, isbn), set())
        op_label = ", ".join(sorted(list(op_set))) if op_set else None
        
        results.append(inv_schemas.DiscrepancyItemResponse(
            isbn=isbn,
            title=meta[0] if meta and meta[0] else f"Item {isbn}",
            publisher=meta[1] if meta else None,
            category=meta[2] if meta else None,
            default_location=meta[3] if meta else None,
            location=loc,
            count_1_qty=c1,
            count_2_qty=c2,
            count_3_qty=c3,
            difference=diff,
            has_divergence=has_div,
            validated_qty=val_qty,
            operator_name=op_label
        ))
        
    return sorted(results, key=lambda x: (x.location, x.isbn))


@router.get("/{inventory_id}/sku-summary", response_model=List[inv_schemas.SkuSummaryResponse])
def get_sku_summary(
    company_id: int,
    inventory_id: int,
    include_uncounted: bool = False,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    
    query_loc_scans = text("""
        SELECT 
            s.location,
            sc.isbn,
            SUM(CASE WHEN s.round_number = 1 THEN sc.quantity ELSE 0 END) as c1,
            SUM(CASE WHEN s.round_number = 2 THEN sc.quantity ELSE 0 END) as c2,
            SUM(CASE WHEN s.round_number >= 3 THEN sc.quantity ELSE 0 END) as c3,
            MAX(CASE WHEN s.round_number >= 3 THEN 1 ELSE 0 END) as has_c3,
            MAX(it.title) as item_title,
            MAX(it.publisher) as item_publisher,
            MAX(it.category) as item_category,
            MAX(it.default_location) as item_default_location
        FROM inv_inventory_scan sc
        JOIN inv_inventory_session s ON sc.session_id = s.id
        LEFT JOIN inv_inventory_item it ON (it.inventory_id = sc.inventory_id AND it.isbn = sc.isbn)
        WHERE sc.inventory_id = :inv_id AND s.status != 'CANCELADA'
        GROUP BY s.location, sc.isbn
    """)
    loc_rows = db.execute(query_loc_scans, {"inv_id": inventory_id}).fetchall()
    
    isbn_locs = {}
    isbn_c1 = {}
    isbn_c2 = {}
    isbn_c3 = {}
    isbn_validated = {}
    isbn_has_div = {}
    items_map = {}
    
    for r in loc_rows:
        loc, isbn, c1, c2, c3, has_c3 = r[0], r[1], int(r[2] or 0), int(r[3] or 0), int(r[4] or 0), int(r[5] or 0)
        if isbn not in items_map and r[6]:
            items_map[isbn] = (r[6], r[7], r[8], r[9])
        val_loc = c3 if (c3 > 0 or has_c3 == 1) else (c2 if c2 > 0 else c1)
        loc_div = (c2 > 0 and c1 != c2 and has_c3 == 0)
        
        if isbn not in isbn_locs:
            isbn_locs[isbn] = []
            isbn_c1[isbn] = 0
            isbn_c2[isbn] = 0
            isbn_c3[isbn] = 0
            isbn_validated[isbn] = 0
            isbn_has_div[isbn] = False
            
        isbn_locs[isbn].append(loc)
        isbn_c1[isbn] += c1
        isbn_c2[isbn] += c2
        isbn_c3[isbn] += c3
        isbn_validated[isbn] += val_loc
        if loc_div:
            isbn_has_div[isbn] = True

    if include_uncounted:
        all_rows = db.execute(
            text("SELECT isbn, title, publisher, category, default_location FROM inv_inventory_item WHERE inventory_id = :inv_id"),
            {"inv_id": inventory_id}
        ).fetchall()
        for row in all_rows:
            items_map[row[0]] = (row[1], row[2], row[3], row[4])
        all_isbns = set(items_map.keys()).union(set(isbn_validated.keys()))
    else:
        all_isbns = set(isbn_validated.keys())
    
    results = []
    for isbn in all_isbns:
        it = items_map.get(isbn)
        c1 = isbn_c1.get(isbn, 0)
        c2 = isbn_c2.get(isbn, 0)
        c3 = isbn_c3.get(isbn, 0)
        val_qty = isbn_validated.get(isbn, 0)
        locs = sorted(list(set(isbn_locs.get(isbn, []))))
        
        results.append(inv_schemas.SkuSummaryResponse(
            isbn=isbn,
            title=it[0] if it and it[0] else f"Item {isbn}",
            publisher=it[1] if it else None,
            category=it[2] if it else None,
            default_location=it[3] if it else None,
            locations_list=locs,
            total_count_1=c1,
            total_count_2=c2,
            total_count_3=c3,
            total_validated_qty=val_qty,
            has_divergence=isbn_has_div.get(isbn, False)
        ))
        
    return sorted(results, key=lambda x: x.title)


@router.post("/{inventory_id}/audit-adjust")
def adjust_audit_quantity(
    company_id: int,
    inventory_id: int,
    payload: inv_schemas.AuditAdjustmentRequest,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")
    
    expected_pin = inv.supervisor_pin or "1234"
    if payload.pin.strip() != expected_pin:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Senha do Supervisor incorreta.")
    
    loc_clean = payload.location.strip().upper()
    clean_isbn = payload.isbn.strip()
    
    sess_query = db.query(InventorySession).filter(
        InventorySession.inventory_id == inventory_id,
        InventorySession.location == loc_clean,
        InventorySession.status != SessionStatus.CANCELADA.value
    )
    if payload.round_number:
        target_sessions = sess_query.filter(InventorySession.round_number == payload.round_number).all()
    else:
        target_sessions = sess_query.all()
        
    if not target_sessions:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Nenhuma sessão ativa encontrada para a prateleira '{loc_clean}'.")
    
    target_session_ids = [s.id for s in target_sessions]
    
    db.query(InventoryScan).filter(
        InventoryScan.inventory_id == inventory_id,
        InventoryScan.session_id.in_(target_session_ids),
        InventoryScan.isbn == clean_isbn
    ).delete(synchronize_session=False)
    
    if payload.new_quantity > 0:
        latest_sess = max(target_sessions, key=lambda s: s.id)
        import uuid
        client_uuid = str(uuid.uuid4())
        scan = InventoryScan(
            client_uuid=client_uuid,
            inventory_id=inventory_id,
            session_id=latest_sess.id,
            company_id=company_id,
            user_id=current_user.id,
            operator_name=current_user.name or "Supervisor",
            isbn=clean_isbn,
            location=loc_clean,
            quantity=payload.new_quantity,
            scanned_at=datetime.utcnow()
        )
        db.add(scan)
        
    db.commit()
    
    for s in target_sessions:
        new_sess_total = db.query(func.coalesce(func.sum(InventoryScan.quantity), 0)).filter(InventoryScan.session_id == s.id).scalar()
        s.total_scans = int(new_sess_total or 0)
    
    new_inv_total = (
        db.query(func.coalesce(func.sum(InventoryScan.quantity), 0))
        .join(InventorySession, InventoryScan.session_id == InventorySession.id)
        .filter(
            InventoryScan.inventory_id == inventory_id,
            InventorySession.status != SessionStatus.CANCELADA.value
        )
        .scalar()
    )
    inv.total_scanned_items = int(new_inv_total or 0)
    db.commit()
    
    return {
        "message": f"Quantidade do ISBN {clean_isbn} na prateleira {loc_clean} ajustada para {payload.new_quantity} un!",
        "new_session_total": target_sessions[-1].total_scans,
        "new_inventory_total": inv.total_scanned_items
    }


@router.put("/{inventory_id}/items/{isbn}")
def update_inventory_item_meta(
    company_id: int,
    inventory_id: int,
    isbn: str,
    payload: inv_schemas.InventoryItemUpdateRequest,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    clean_isbn = isbn.strip()
    item = db.query(InventoryItem).filter(InventoryItem.inventory_id == inventory_id, InventoryItem.isbn == clean_isbn).first()
    if not item:
        item = InventoryItem(
            inventory_id=inventory_id,
            company_id=company_id,
            isbn=clean_isbn,
            title=payload.title.strip() if payload.title else f"Produto {clean_isbn}",
            publisher=payload.publisher.strip() if payload.publisher else None,
            category=payload.category.strip() if payload.category else None,
            is_unregistered=True
        )
        db.add(item)
    else:
        if payload.title is not None and payload.title.strip():
            item.title = payload.title.strip()
        if payload.publisher is not None:
            item.publisher = payload.publisher.strip()
        if payload.category is not None:
            item.category = payload.category.strip()

    # Atualiza também os bips já gravados para que a listagem reflita o novo título e marca imediatamente
    db.query(InventoryScan).filter(
        InventoryScan.inventory_id == inventory_id,
        InventoryScan.isbn == clean_isbn
    ).update({
        InventoryScan.title: item.title,
        InventoryScan.publisher: item.publisher
    }, synchronize_session=False)
        
    db.commit()
    return {"message": f"Dados do produto {clean_isbn} atualizados com sucesso!", "title": item.title, "publisher": item.publisher}


def _verify_supervisor_pin_or_password(inv: Inventory, current_user: user_models.User, pin_or_password: str):
    token = (pin_or_password or "").strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Senha ou PIN de confirmação é obrigatório.")
    
    expected_pin = inv.supervisor_pin or "1234"
    if token == expected_pin:
        return True
        
    if current_user and getattr(current_user, "hashed_password", None) and security.verify_password(token, current_user.hashed_password):
        return True
        
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Senha do usuário logado ou PIN do Supervisor incorreto.")


# Cancelar Abertura de Prateleira (Soft Cancel com Senha/PIN)
@router.put("/{inventory_id}/sessions/{session_id}/cancel")
@router.delete("/{inventory_id}/sessions/{session_id}")
def cancel_inventory_session(
    company_id: int,
    inventory_id: int,
    session_id: int,
    payload: Optional[inv_schemas.SessionCancelRequest] = None,
    pin: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Inventário não encontrado.")
    
    auth_token = (payload.pin_or_password if payload else pin) or ""
    _verify_supervisor_pin_or_password(inv, current_user, auth_token)
    
    sess = db.query(InventorySession).filter(InventorySession.id == session_id, InventorySession.inventory_id == inventory_id).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Sessão não encontrada.")
    
    loc = sess.location
    sess.status = SessionStatus.CANCELADA.value
    sess.closed_at = func.now()
    db.commit()
    
    new_total = (
        db.query(func.coalesce(func.sum(InventoryScan.quantity), 0))
        .join(InventorySession, InventoryScan.session_id == InventorySession.id)
        .filter(
            InventoryScan.inventory_id == inventory_id,
            InventorySession.status != SessionStatus.CANCELADA.value
        )
        .scalar()
    )
    inv.total_scanned_items = int(new_total or 0)
    db.commit()

    return {"message": f"Abertura da prateleira '{loc}' foi marcada como CANCELADA. O histórico foi preservado para auditoria."}


# Restaurar / Reativar Abertura de Prateleira Cancelada
@router.put("/{inventory_id}/sessions/{session_id}/restore")
def restore_inventory_session(
    company_id: int,
    inventory_id: int,
    session_id: int,
    payload: Optional[inv_schemas.SessionCancelRequest] = None,
    pin: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Inventário não encontrado.")

    if payload and payload.pin_or_password:
        _verify_supervisor_pin_or_password(inv, current_user, payload.pin_or_password)
    elif pin:
        _verify_supervisor_pin_or_password(inv, current_user, pin)

    sess = db.query(InventorySession).filter(InventorySession.id == session_id, InventorySession.inventory_id == inventory_id).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Sessão não encontrada.")

    loc = sess.location
    sess.status = SessionStatus.CONCLUIDA.value
    if not sess.closed_at:
        sess.closed_at = func.now()

    sess_scans = db.query(func.coalesce(func.sum(InventoryScan.quantity), 0)).filter(InventoryScan.session_id == sess.id).scalar()
    sess.total_scans = int(sess_scans or 0)
    db.commit()

    new_total = (
        db.query(func.coalesce(func.sum(InventoryScan.quantity), 0))
        .join(InventorySession, InventoryScan.session_id == InventorySession.id)
        .filter(
            InventoryScan.inventory_id == inventory_id,
            InventorySession.status != SessionStatus.CANCELADA.value
        )
        .scalar()
    )
    inv.total_scanned_items = int(new_total or 0)
    db.commit()

    return {
        "message": f"Prateleira '{loc}' (Sessão #{sess.id}) reativada como CONCLUÍDA com {sess.total_scans} peças!"
    }


# Exportar Relatório Excel de uma Sessão / Prateleira Específica (mesmo se CANCELADA)
@router.get("/{inventory_id}/sessions/{session_id}/export-excel")
def export_session_excel(
    company_id: int,
    inventory_id: int,
    session_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    sess = db.query(InventorySession).filter(InventorySession.id == session_id, InventorySession.inventory_id == inventory_id).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Sessão não encontrada.")

    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet(title="Itens da Prateleira")
    ws.append([
        "ID Sessão",
        "Prateleira / Localização",
        "Status da Sessão",
        "Operador",
        "Rodada",
        "ISBN / Código de Barras",
        "Título",
        "Editora / Marca",
        "Quantidade Conferida"
    ])

    rows = db.execute(
        text("""
            SELECT 
                sc.isbn,
                COALESCE(MAX(it.title), 'Item Avulso') as title,
                COALESCE(MAX(it.publisher), MAX(it.category), 'N/A') as publisher,
                SUM(sc.quantity) as qty
            FROM inv_inventory_scan sc
            LEFT JOIN inv_inventory_item it ON (it.inventory_id = sc.inventory_id AND it.isbn = sc.isbn)
            WHERE sc.inventory_id = :inv_id AND sc.session_id = :sess_id
            GROUP BY sc.isbn
            ORDER BY COALESCE(MAX(it.title), 'Item Avulso')
        """),
        {"inv_id": inventory_id, "sess_id": session_id}
    ).fetchall()

    for r in rows:
        ws.append([
            sess.id,
            sess.location,
            sess.status,
            sess.operator_name or f"Operador #{sess.id}",
            sess.round_number,
            r[0],
            r[1],
            r[2],
            int(r[3] or 0)
        ])

    buffer = io.BytesIO()
    wb.save(buffer)
    file_bytes = buffer.getvalue()
    safe_loc = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (sess.location or "PRATELEIRA"))
    filename = f"Prateleira_{safe_loc}_Sessao_{sess.id}.xlsx"
    return StreamingResponse(
        io.BytesIO(file_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(file_bytes)),
            "Access-Control-Expose-Headers": "Content-Length, Content-Disposition"
        }
    )


# Cancelar Todas as Aberturas Zeradas (Soft Cancel em Lote com Senha/PIN)
@router.post("/{inventory_id}/sessions/empty/cancel")
@router.delete("/{inventory_id}/sessions/empty/clear")
def cancel_empty_sessions(
    company_id: int,
    inventory_id: int,
    payload: Optional[inv_schemas.BulkCancelEmptySessionsRequest] = None,
    pin: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Inventário não encontrado.")
        
    auth_token = (payload.pin_or_password if payload else pin) or ""
    _verify_supervisor_pin_or_password(inv, current_user, auth_token)

    empty_sessions = (
        db.query(InventorySession)
        .filter(
            InventorySession.inventory_id == inventory_id,
            InventorySession.status != SessionStatus.CANCELADA.value,
            or_(InventorySession.total_scans == 0, InventorySession.total_scans.is_(None))
        )
        .all()
    )
    canceled_count = len(empty_sessions)
    for sess in empty_sessions:
        sess.status = SessionStatus.CANCELADA.value
        sess.closed_at = func.now()
        
    db.commit()
    return {"message": f"{canceled_count} abertura(s) zerada(s) foram marcadas como CANCELADAS!", "canceled_count": canceled_count}


# Cancelar Bipagens de um SKU Específico (Cancela APENAS o item sem cancelar os demais itens da prateleira!)
@router.post("/{inventory_id}/sku/{isbn}/cancel-scans")
@router.delete("/{inventory_id}/sku/{isbn}")
def cancel_sku_scans(
    company_id: int,
    inventory_id: int,
    isbn: str,
    payload: Optional[inv_schemas.SkuCancelScansRequest] = None,
    pin: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Inventário não encontrado.")
        
    auth_token = (payload.pin_or_password if payload else pin) or ""
    _verify_supervisor_pin_or_password(inv, current_user, auth_token)
    clean_isbn = isbn.strip()
    
    # Busca apenas as sessões ativas (não canceladas) que possuem este ISBN
    active_sessions = (
        db.query(InventorySession)
        .join(InventoryScan, InventoryScan.session_id == InventorySession.id)
        .filter(
            InventoryScan.inventory_id == inventory_id,
            InventoryScan.isbn == clean_isbn,
            InventorySession.status != SessionStatus.CANCELADA.value
        )
        .distinct()
        .all()
    )
    
    canceled_items_qty = 0
    affected_locations = []
    
    for sess in active_sessions:
        scans_of_sku = (
            db.query(InventoryScan)
            .filter(
                InventoryScan.inventory_id == inventory_id,
                InventoryScan.session_id == sess.id,
                InventoryScan.isbn == clean_isbn
            )
            .all()
        )
        if not scans_of_sku:
            continue
            
        sku_qty = sum(int(sc.quantity or 0) for sc in scans_of_sku)
        canceled_items_qty += sku_qty
        affected_locations.append(sess.location)
        
        # Cria um registro de sessão CANCELADA isolado apenas para preservar o histórico deste item cancelado,
        # mantendo a sessão original da prateleira 100% ativa com os demais livros intactos!
        audit_canceled_sess = InventorySession(
            inventory_id=inventory_id,
            company_id=company_id,
            user_id=sess.user_id or current_user.id,
            operator_name=f"{sess.operator_name or 'Operador'} [Item {clean_isbn} Cancelado]",
            location=sess.location,
            session_type=sess.session_type,
            round_number=sess.round_number,
            status=SessionStatus.CANCELADA.value,
            total_scans=sku_qty,
            started_at=sess.started_at,
            closed_at=func.now()
        )
        db.add(audit_canceled_sess)
        db.flush()
        
        for sc in scans_of_sku:
            sc.session_id = audit_canceled_sess.id
            
        db.flush()
        remaining_qty = (
            db.query(func.coalesce(func.sum(InventoryScan.quantity), 0))
            .filter(InventoryScan.session_id == sess.id)
            .scalar()
        )
        sess.total_scans = int(remaining_qty or 0)
            
    new_total = (
        db.query(func.coalesce(func.sum(InventoryScan.quantity), 0))
        .join(InventorySession, InventoryScan.session_id == InventorySession.id)
        .filter(
            InventoryScan.inventory_id == inventory_id,
            InventorySession.status != SessionStatus.CANCELADA.value
        )
        .scalar()
    )
    inv.total_scanned_items = int(new_total or 0)
    db.commit()
    
    locs_str = ", ".join(sorted(list(set(affected_locations)))) if affected_locations else "nenhuma prateleira"
    return {
        "message": f"Apenas o item {clean_isbn} ({canceled_items_qty} un) foi cancelado nas prateleiras ({locs_str}). Os demais itens dessas prateleiras permanecem ativos!",
        "canceled_items_qty": canceled_items_qty
    }


# Ajustar Quantidade Geral de um SKU
@router.put("/{inventory_id}/sku/{isbn}/adjust-quantity")
def adjust_sku_quantity(
    company_id: int,
    inventory_id: int,
    isbn: str,
    payload: inv_schemas.SkuQuantityAdjustRequest,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Inventário não encontrado.")
    
    if payload.pin:
        expected_pin = inv.supervisor_pin or "1234"
        if payload.pin.strip() != expected_pin:
            raise HTTPException(status_code=401, detail="Senha do Supervisor incorreta.")
            
    if payload.new_quantity < 0:
        raise HTTPException(status_code=400, detail="Quantidade não pode ser negativa.")
        
    clean_isbn = isbn.strip()
    loc = (payload.location or "").strip().upper()
    if not loc:
        first_scan = db.query(InventoryScan).filter(InventoryScan.inventory_id == inventory_id, InventoryScan.isbn == clean_isbn).first()
        if first_scan:
            loc = first_scan.location
        else:
            loc = "AJUSTE-GESTAO"
            
    sess = db.query(InventorySession).filter(InventorySession.inventory_id == inventory_id, InventorySession.location == loc).order_by(InventorySession.id.desc()).first()
    if not sess:
        sess = InventorySession(
            inventory_id=inventory_id,
            company_id=company_id,
            user_id=current_user.id,
            operator_name=current_user.name or "Gestor",
            location=loc,
            session_type="CONTAGEM",
            round_number=1,
            status="FECHADA",
            started_at=func.now(),
            closed_at=func.now()
        )
        db.add(sess)
        db.flush()
        
    return _apply_session_item_update(inv, sess.id, clean_isbn, inv.supervisor_pin or "1234", payload.new_quantity, db)



@router.get("/{inventory_id}/export-excel")
def export_inventory_excel(
    company_id: int,
    inventory_id: int,
    include_uncounted: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventário não encontrado.")
    
    wb = openpyxl.Workbook(write_only=True)
    
    # Aba 1 (PRINCIPAL): Saldos Validados (Título, ISBN, Marca, Quantidade Validada)
    ws_val = wb.create_sheet(title="Saldos Validados (Unificado)")
    ws_val.append([
        "Título",
        "ISBN",
        "Marca / Editora",
        "Quantidade Validada Total"
    ])
    
    # Query de contagens por localização e rodada já trazendo metadados do item
    query_loc_scans = text("""
        SELECT 
            s.location,
            sc.isbn,
            SUM(CASE WHEN s.round_number = 1 THEN sc.quantity ELSE 0 END) as c1,
            SUM(CASE WHEN s.round_number = 2 THEN sc.quantity ELSE 0 END) as c2,
            SUM(CASE WHEN s.round_number >= 3 THEN sc.quantity ELSE 0 END) as c3,
            MAX(CASE WHEN s.round_number >= 3 THEN 1 ELSE 0 END) as has_c3,
            MAX(it.title) as item_title,
            MAX(it.publisher) as item_publisher,
            MAX(it.category) as item_category,
            MAX(it.default_location) as item_default_location,
            BOOL_OR(COALESCE(it.is_unregistered, FALSE)) as is_unreg
        FROM inv_inventory_scan sc
        JOIN inv_inventory_session s ON sc.session_id = s.id
        LEFT JOIN inv_inventory_item it ON (it.inventory_id = sc.inventory_id AND it.isbn = sc.isbn)
        WHERE sc.inventory_id = :inv_id AND s.status != 'CANCELADA'
        GROUP BY s.location, sc.isbn
    """)
    loc_rows = db.execute(query_loc_scans, {"inv_id": inventory_id}).fetchall()
    
    # Calcula saldo validado e somatórios por ISBN (3ª Contagem se houver, senão 2ª se houver, senão 1ª)
    isbn_validated_totals = {}
    scan_rows = {}
    scanned_items_meta = {}
    for r in loc_rows:
        isbn, c1, c2, c3, has_c3 = r[1], int(r[2] or 0), int(r[3] or 0), int(r[4] or 0), int(r[5] or 0)
        val_loc = c3 if (c3 > 0 or has_c3 == 1) else (c2 if c2 > 0 else c1)
        isbn_validated_totals[isbn] = isbn_validated_totals.get(isbn, 0) + val_loc
        
        prev_c1, prev_c2, prev_c3, prev_tot = scan_rows.get(isbn, (0, 0, 0, 0))
        scan_rows[isbn] = (prev_c1 + c1, prev_c2 + c2, prev_c3 + c3, prev_tot + c1 + c2 + c3)
        
        if isbn not in scanned_items_meta:
            scanned_items_meta[isbn] = (
                isbn,
                r[6] or f"Item {isbn}",
                r[7] or "",
                r[8] or "",
                r[9] or "",
                bool(r[10])
            )

    if include_uncounted:
        all_items_rows = db.execute(
            text("""
                SELECT isbn, title, publisher, category, default_location, is_unregistered
                FROM inv_inventory_item
                WHERE inventory_id = :inv_id
                ORDER BY title
            """),
            {"inv_id": inventory_id}
        ).fetchall()
    else:
        all_items_rows = sorted(scanned_items_meta.values(), key=lambda x: (x[1] or "").upper())
    
    for it in all_items_rows:
        it_isbn, it_title, it_pub, it_cat = it[0], it[1], it[2], it[3]
        val_qty = isbn_validated_totals.get(it_isbn, 0)
        marca = it_pub or it_cat or "N/A"
        ws_val.append([
            it_title,
            it_isbn,
            marca,
            val_qty
        ])

    # Aba 2: Detalhamento de Itens por Prateleira x SKU
    ws_shelf = wb.create_sheet(title="Itens por Prateleira")
    ws_shelf.append([
        "Prateleira / Localização",
        "Operador(es)",
        "ISBN / Código de Barras",
        "Título",
        "Editora / Marca",
        "Qtd 1ª Contagem",
        "Qtd 2ª Contagem",
        "Qtd 3ª Contagem (Desempate)",
        "Saldo Validado na Prateleira",
        "Situação"
    ])

    query_shelf_detail = text("""
        SELECT 
            s.location,
            STRING_AGG(DISTINCT COALESCE(NULLIF(s.operator_name, ''), NULLIF(sc.operator_name, ''), u.name), ', ') as operators,
            sc.isbn,
            COALESCE(it.title, 'Item não cadastrado') as title,
            COALESCE(it.publisher, it.category, 'N/A') as publisher,
            SUM(CASE WHEN s.round_number = 1 THEN sc.quantity ELSE 0 END) as c1,
            SUM(CASE WHEN s.round_number = 2 THEN sc.quantity ELSE 0 END) as c2,
            SUM(CASE WHEN s.round_number >= 3 THEN sc.quantity ELSE 0 END) as c3,
            MAX(CASE WHEN s.round_number >= 3 THEN 1 ELSE 0 END) as has_c3
        FROM inv_inventory_scan sc
        JOIN inv_inventory_session s ON sc.session_id = s.id
        LEFT JOIN usr_user u ON s.user_id = u.id
        LEFT JOIN inv_inventory_item it ON (sc.inventory_id = it.inventory_id AND sc.isbn = it.isbn)
        WHERE sc.inventory_id = :inv_id AND s.status != 'CANCELADA'
        GROUP BY s.location, sc.isbn, COALESCE(it.title, 'Item não cadastrado'), COALESCE(it.publisher, it.category, 'N/A')
        ORDER BY s.location, sc.isbn
    """)
    shelf_rows = db.execute(query_shelf_detail, {"inv_id": inventory_id}).fetchall()

    for r in shelf_rows:
        loc, ops, isbn, title, publisher, c1, c2, c3, has_c3 = r[0], r[1] or "Operador", r[2], r[3], r[4], int(r[5] or 0), int(r[6] or 0), int(r[7] or 0), int(r[8] or 0)
        val_loc = c3 if (c3 > 0 or has_c3 == 1) else (c2 if c2 > 0 else c1)
        if c3 > 0 or has_c3 == 1:
            situacao = f"3ª Contagem / Desempate (1ª: {c1}, 2ª: {c2} -> 3ª: {c3})"
        elif c2 > 0:
            if c1 == c2:
                situacao = "Recontado (Saldos Coincidentes)"
            else:
                situacao = f"Divergência Corrigida (1ª: {c1} -> 2ª: {c2})"
        else:
            situacao = "1ª Contagem Validada"

        ws_shelf.append([
            loc,
            ops,
            isbn,
            title,
            publisher,
            c1,
            c2,
            c3,
            val_loc,
            situacao
        ])
        
    # Aba 3: Consolidado Geral
    ws1 = wb.create_sheet(title="Consolidado Geral")
    ws1.append([
        "ISBN / Código de Barras",
        "Título",
        "Editora / Marca",
        "Categoria",
        "Endereço Padrão",
        "Qtd 1ª Contagem",
        "Qtd 2ª Contagem",
        "Qtd 3ª Contagem (Desempate)",
        "Total Geral Apurado",
        "Saldo Validado Final",
        "Status Cadastral"
    ])
    
    for it in all_items_rows:
        it_isbn, it_title, it_pub, it_cat, it_loc, it_unreg = it[0], it[1], it[2], it[3], it[4], it[5]
        c1, c2, c3, total = scan_rows.get(it_isbn, (0, 0, 0, 0))
        val_qty = isbn_validated_totals.get(it_isbn, 0)
        status_cad = "Item Novo (Fora da Base)" if it_unreg else "Cadastrado"
        ws1.append([
            it_isbn, it_title, it_pub or "", it_cat or "", it_loc or "",
            c1, c2, c3, total, val_qty, status_cad
        ])
        
    # Aba 4: Resumo de Sessões por Prateleira
    ws2 = wb.create_sheet(title="Resumo de Sessões")
    ws2.append([
        "ID Sessão", "Prateleira / Localização", "Tipo de Contagem", "Rodada", "Status",
        "Operador", "Início", "Término", "Total Peças Bipadas"
    ])
    
    sessions = (
        db.query(
            InventorySession.id,
            InventorySession.location,
            InventorySession.session_type,
            InventorySession.round_number,
            InventorySession.status,
            InventorySession.operator_name,
            user_models.User.name.label("user_name"),
            InventorySession.started_at,
            InventorySession.closed_at,
            InventorySession.total_scans
        )
        .outerjoin(user_models.User, InventorySession.user_id == user_models.User.id)
        .filter(InventorySession.inventory_id == inventory_id)
        .order_by(InventorySession.location, InventorySession.round_number)
        .all()
    )
    
    for s in sessions:
        op = s.operator_name or s.user_name or f"Operador #{s.id}"
        ws2.append([
            s.id, s.location, s.session_type, s.round_number, s.status, op,
            s.started_at.strftime("%d/%m/%Y %H:%M:%S") if s.started_at else "",
            s.closed_at.strftime("%d/%m/%Y %H:%M:%S") if s.closed_at else "",
            s.total_scans
        ])
        
    # Aba 5: Itens Fora da Base
    ws3 = wb.create_sheet(title="Itens Fora da Base")
    ws3.append(["ISBN / Código", "Título", "Marca / Editora", "Localização Bipada", "Qtd Validada"])
    
    unreg_items = db.query(InventoryItem).filter(InventoryItem.inventory_id == inventory_id, InventoryItem.is_unregistered == True).all()
    for un in unreg_items:
        val_qty = isbn_validated_totals.get(un.isbn, 0)
        ws3.append([un.isbn, un.title, un.publisher or "", un.default_location or "", val_qty])
        
    buffer = io.BytesIO()
    wb.save(buffer)
    file_bytes = buffer.getvalue()
    buffer.seek(0)
    filename = f"Relatorio_Inventario_{inv.code}_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
    return StreamingResponse(
        io.BytesIO(file_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(file_bytes)),
            "Access-Control-Expose-Headers": "Content-Length, Content-Disposition"
        }
    )


# ======================================================================
# ROTAS PÚBLICAS / LINK DIRETO DO OPERADOR (SEM LOGIN)
# ======================================================================

@public_router.get("/{access_token}", response_model=inv_schemas.PublicInventoryInfo)
def get_public_inventory_info(access_token: str, db: Session = Depends(get_db)):
    inv = _get_inventory_by_token(access_token, db)
    company = db.query(Company).filter(Company.id == inv.company_id).first()
    return inv_schemas.PublicInventoryInfo(
        id=inv.id,
        company_id=inv.company_id,
        company_name=company.name if company else "Empresa",
        code=inv.code,
        name=inv.name,
        description=inv.description,
        status=inv.status,
        total_expected_skus=inv.total_expected_skus,
    )


@public_router.get("/{access_token}/catalog-cache")
def get_public_catalog_cache(
    access_token: str,
    offset: int = Query(0, ge=0),
    limit: Optional[int] = Query(None, ge=1, le=200000),
    db: Session = Depends(get_db)
):
    inv = _get_inventory_by_token(access_token, db)
    query = (
        db.query(
            InventoryItem.isbn,
            InventoryItem.title,
            InventoryItem.publisher,
            InventoryItem.category,
            InventoryItem.default_location
        )
        .filter(InventoryItem.inventory_id == inv.id)
        .order_by(InventoryItem.id)
    )
    if offset > 0:
        query = query.offset(offset)
    if limit is not None:
        query = query.limit(limit)
    items = query.all()
    return [
        {
            "isbn": it[0],
            "title": it[1],
            "publisher": it[2] or "",
            "category": it[3] or "",
            "default_location": it[4] or "",
        }
        for it in items
    ]


@public_router.get("/{access_token}/catalog-item/{isbn}")
def get_public_catalog_item_by_isbn(access_token: str, isbn: str, db: Session = Depends(get_db)):
    inv = _get_inventory_by_token(access_token, db)
    clean_isbn = isbn.strip()
    it = (
        db.query(
            InventoryItem.isbn,
            InventoryItem.title,
            InventoryItem.publisher,
            InventoryItem.category,
            InventoryItem.default_location
        )
        .filter(InventoryItem.inventory_id == inv.id, InventoryItem.isbn == clean_isbn)
        .first()
    )
    if not it:
        return {"found": False, "item": None}
    return {
        "found": True,
        "item": {
            "isbn": it[0],
            "title": it[1],
            "publisher": it[2] or "",
            "category": it[3] or "",
            "default_location": it[4] or "",
        }
    }


@public_router.get("/{access_token}/check-location", response_model=inv_schemas.LocationCheckResponse)
def check_public_location(access_token: str, location: str = Query(..., min_length=1), db: Session = Depends(get_db)):
    inv = _get_inventory_by_token(access_token, db)
    clean_loc = location.strip().upper()
    existing_session = (
        db.query(InventorySession)
        .filter(
            InventorySession.inventory_id == inv.id,
            func.upper(InventorySession.location) == clean_loc,
            InventorySession.status != SessionStatus.CANCELADA.value
        )
        .order_by(desc(InventorySession.id))
        .first()
    )
    if not existing_session:
        return inv_schemas.LocationCheckResponse(
            location=clean_loc,
            exists=False,
            status=None,
            last_operator_name=None,
            last_operator_id=None,
            last_counted_at=None,
            total_scans_previous=0,
            session_id=None,
        )
    
    op_name = existing_session.operator_name
    if not op_name and existing_session.user_id:
        user = db.query(user_models.User).filter(user_models.User.id == existing_session.user_id).first()
        if user:
            op_name = user.name
    if not op_name:
        op_name = f"Operador #{existing_session.id}"
        
    return inv_schemas.LocationCheckResponse(
        location=clean_loc,
        exists=True,
        status=existing_session.status,
        last_operator_name=op_name,
        last_operator_id=existing_session.user_id,
        last_counted_at=existing_session.closed_at or existing_session.started_at,
        total_scans_previous=existing_session.total_scans,
        session_id=existing_session.id,
    )


@public_router.post("/{access_token}/sessions", response_model=inv_schemas.InventorySessionResponse)
def open_public_session(access_token: str, payload: inv_schemas.PublicSessionCreate, db: Session = Depends(get_db)):
    inv = _get_inventory_by_token(access_token, db)
    if inv.status != InventoryStatus.EM_ANDAMENTO.value:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=f"Contagem bloqueada. O inventário não está em andamento (Status atual: '{inv.status}')."
        )
    clean_loc = payload.location.strip().upper()
    clean_op = payload.operator_name.strip()
    if not clean_loc:
        raise HTTPException(status_code=400, detail="Localização é obrigatória.")
    if not clean_op:
        raise HTTPException(status_code=400, detail="Nome do operador é obrigatório.")

    existing_sessions = (
        db.query(InventorySession)
        .filter(
            InventorySession.inventory_id == inv.id,
            func.upper(InventorySession.location) == clean_loc,
            InventorySession.status != SessionStatus.CANCELADA.value
        )
        .all()
    )

    if payload.mode == "continue" and existing_sessions:
        last_sess = max(existing_sessions, key=lambda s: s.id)
        last_sess.status = SessionStatus.ABERTA.value
        last_sess.closed_at = None
        if clean_op:
            last_sess.operator_name = clean_op
        db.commit()
        db.refresh(last_sess)
        return inv_schemas.InventorySessionResponse(
            id=last_sess.id,
            inventory_id=last_sess.inventory_id,
            company_id=last_sess.company_id,
            user_id=None,
            user_name=clean_op,
            operator_name=last_sess.operator_name,
            location=last_sess.location,
            session_type=last_sess.session_type,
            round_number=last_sess.round_number,
            status=last_sess.status,
            total_scans=last_sess.total_scans,
            started_at=last_sess.started_at,
            closed_at=last_sess.closed_at,
        )

    session_type = SessionType.CONTAGEM.value
    round_number = 1
    if existing_sessions:
        session_type = SessionType.RECONTAGEM_AUDITORIA.value
        max_round = max(s.round_number for s in existing_sessions)
        round_number = max_round + 1

    new_session = InventorySession(
        inventory_id=inv.id,
        company_id=inv.company_id,
        user_id=None,
        operator_name=clean_op,
        location=clean_loc,
        session_type=session_type,
        round_number=round_number,
        status=SessionStatus.ABERTA.value,
        total_scans=0,
    )
    db.add(new_session)
    db.commit()
    db.refresh(new_session)

    return inv_schemas.InventorySessionResponse(
        id=new_session.id,
        inventory_id=new_session.inventory_id,
        company_id=new_session.company_id,
        user_id=None,
        user_name=clean_op,
        operator_name=clean_op,
        location=new_session.location,
        session_type=new_session.session_type,
        round_number=new_session.round_number,
        status=new_session.status,
        total_scans=new_session.total_scans,
        started_at=new_session.started_at,
        closed_at=new_session.closed_at,
    )


@public_router.post("/{access_token}/sessions/{session_id}/scans/batch", response_model=inv_schemas.InventoryScanBatchResponse)
def sync_public_scans_batch(access_token: str, session_id: int, payload: inv_schemas.InventoryScanBatchRequest, db: Session = Depends(get_db)):
    inv = _get_inventory_by_token(access_token, db)
    if inv.status != InventoryStatus.EM_ANDAMENTO.value:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=f"Gravação de bips bloqueada. O inventário não está em andamento (Status atual: '{inv.status}')."
        )
    sess = db.query(InventorySession).filter(InventorySession.id == session_id, InventorySession.inventory_id == inv.id).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Sessão não encontrada.")
    if sess.status == SessionStatus.CONCLUIDA.value:
        raise HTTPException(status_code=409, detail="Esta sessão já foi concluída e não aceita mais leituras.")
    
    if not payload.scans:
        return inv_schemas.InventoryScanBatchResponse(synced_count=0, ignored_duplicate_count=0, session_total_scans=sess.total_scans)

    client_uuids = [s.client_uuid for s in payload.scans]
    existing_uuids = set(
        x[0] for x in db.query(InventoryScan.client_uuid)
        .filter(InventoryScan.session_id == session_id, InventoryScan.client_uuid.in_(client_uuids))
        .all()
    )

    synced_count = 0
    ignored_count = 0
    for item in payload.scans:
        if item.client_uuid in existing_uuids:
            ignored_count += 1
            continue
        isbn_clean = item.isbn.strip()
        if not isbn_clean:
            continue
        
        item_expected = db.query(InventoryItem).filter(InventoryItem.inventory_id == inv.id, InventoryItem.isbn == isbn_clean).first()
        clean_title = (item.title.strip() if item.title and item.title.strip() else f"Item Avulso ({isbn_clean})")
        clean_publisher = (item.publisher.strip() if item.publisher and item.publisher.strip() else None)

        if not item_expected:
            db.add(InventoryItem(
                inventory_id=inv.id,
                company_id=inv.company_id,
                isbn=isbn_clean,
                title=clean_title,
                publisher=clean_publisher,
                default_location=sess.location,
                is_unregistered=True
            ))
            db.flush()
        elif item_expected.is_unregistered:
            if item.title and item.title.strip() and (item_expected.title.startswith("Item Avulso") or not item_expected.title):
                item_expected.title = item.title.strip()
            if item.publisher and item.publisher.strip() and not item_expected.publisher:
                item_expected.publisher = item.publisher.strip()

        db.add(InventoryScan(
            session_id=session_id,
            inventory_id=inv.id,
            company_id=inv.company_id,
            user_id=None,
            operator_name=item.operator_name or sess.operator_name,
            isbn=isbn_clean,
            location=sess.location,
            quantity=item.quantity if item.quantity > 0 else 1,
            client_uuid=item.client_uuid,
            scanned_at=item.scanned_at,
        ))
        existing_uuids.add(item.client_uuid)
        synced_count += 1

    db.commit()
    new_total = db.query(func.coalesce(func.sum(InventoryScan.quantity), 0)).filter(InventoryScan.session_id == session_id).scalar()
    sess.total_scans = int(new_total or 0)
    db.commit()

    return inv_schemas.InventoryScanBatchResponse(
        synced_count=synced_count,
        ignored_duplicate_count=ignored_count,
        session_total_scans=sess.total_scans
    )


@public_router.put("/{access_token}/sessions/{session_id}/close", response_model=inv_schemas.InventorySessionResponse)
def close_public_session(access_token: str, session_id: int, db: Session = Depends(get_db)):
    inv = _get_inventory_by_token(access_token, db)
    sess = db.query(InventorySession).filter(InventorySession.id == session_id, InventorySession.inventory_id == inv.id).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Sessão não encontrada.")
    sess.status = SessionStatus.CONCLUIDA.value
    sess.closed_at = func.now()
    total_scans = db.query(func.coalesce(func.sum(InventoryScan.quantity), 0)).filter(InventoryScan.session_id == session_id).scalar()
    sess.total_scans = int(total_scans or 0)
    db.commit()
    db.refresh(sess)

    return inv_schemas.InventorySessionResponse(
        id=sess.id,
        inventory_id=sess.inventory_id,
        company_id=sess.company_id,
        user_id=None,
        user_name=sess.operator_name,
        operator_name=sess.operator_name,
        location=sess.location,
        session_type=sess.session_type,
        round_number=sess.round_number,
        status=sess.status,
        total_scans=sess.total_scans,
        started_at=sess.started_at,
        closed_at=sess.closed_at,
    )


# ----------------------------------------------------------------------
# 13. Endpoints de Manutenção & Senha de Supervisor (PIN)
# ----------------------------------------------------------------------

# Validação de PIN (Autenticado)
@router.post("/{inventory_id}/verify-pin", response_model=inv_schemas.PinVerifyResponse)
def verify_inventory_pin(
    company_id: int,
    inventory_id: int,
    payload: inv_schemas.PinVerifyRequest,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Inventário não encontrado.")
    
    expected_pin = inv.supervisor_pin or "1234"
    if payload.pin.strip() != expected_pin:
        raise HTTPException(status_code=401, detail="Senha do Supervisor incorreta.")
    
    return inv_schemas.PinVerifyResponse(success=True, message="Senha do Supervisor autorizada!")


# Validação de PIN (Público via Token)
@public_router.post("/{access_token}/verify-pin", response_model=inv_schemas.PinVerifyResponse)
def verify_public_inventory_pin(
    access_token: str,
    payload: inv_schemas.PinVerifyRequest,
    db: Session = Depends(get_db)
):
    inv = _get_inventory_by_token(access_token, db)
    expected_pin = inv.supervisor_pin or "1234"
    if payload.pin.strip() != expected_pin:
        raise HTTPException(status_code=401, detail="Senha do Supervisor incorreta.")
    
    return inv_schemas.PinVerifyResponse(success=True, message="Senha do Supervisor autorizada!")


# Listar Itens Agregados por Sessão (Autenticado)
@router.get("/{inventory_id}/sessions/{session_id}/items", response_model=List[inv_schemas.SessionItemSummary])
def get_session_items_summary(
    company_id: int,
    inventory_id: int,
    session_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    return _fetch_session_items_summary_db(inventory_id, session_id, db)


# Listar Itens Agregados por Sessão (Público)
@public_router.get("/{access_token}/sessions/{session_id}/items", response_model=List[inv_schemas.SessionItemSummary])
def get_public_session_items_summary(
    access_token: str,
    session_id: int,
    db: Session = Depends(get_db),
):
    inv = _get_inventory_by_token(access_token, db)
    return _fetch_session_items_summary_db(inv.id, session_id, db)


def _fetch_session_items_summary_db(inventory_id: int, session_id: int, db: Session) -> List[inv_schemas.SessionItemSummary]:
    sess = db.query(InventorySession).filter(InventorySession.id == session_id).first()
    if not sess:
        return []

    # Buscar todas as bipagens da mesma localização nesta inventário (engloba 1ª contagem + recontagem/auditoria)
    scans_query = text("""
        SELECT 
            sc.isbn,
            SUM(CASE WHEN s.round_number = 1 THEN sc.quantity ELSE 0 END) as c1,
            SUM(CASE WHEN s.round_number = 2 THEN sc.quantity ELSE 0 END) as c2,
            SUM(CASE WHEN s.round_number >= 3 THEN sc.quantity ELSE 0 END) as c3,
            MAX(CASE WHEN s.round_number >= 3 THEN 1 ELSE 0 END) as has_c3,
            SUM(sc.quantity) as total_scanned,
            MAX(sc.scanned_at) as last_scanned
        FROM inv_inventory_scan sc
        JOIN inv_inventory_session s ON sc.session_id = s.id
        WHERE sc.inventory_id = :inv_id AND s.location = :loc AND s.status != 'CANCELADA'
        GROUP BY sc.isbn
    """)
    rows = db.execute(scans_query, {"inv_id": inventory_id, "loc": sess.location}).fetchall()

    if not rows:
        return []

    isbns = [r[0] for r in rows]
    catalog_items = (
        db.query(InventoryItem)
        .filter(InventoryItem.inventory_id == inventory_id, InventoryItem.isbn.in_(isbns))
        .all()
    )
    cat_map = {ci.isbn: ci for ci in catalog_items}

    result = []
    for r in rows:
        isbn = r[0]
        c1 = int(r[1] or 0)
        c2 = int(r[2] or 0)
        c3 = int(r[3] or 0)
        has_c3 = int(r[4] or 0)
        total_scanned = int(r[5] or 0)
        last_scanned = r[6]
        
        ci = cat_map.get(isbn)
        title = ci.title if ci else f"Item ({isbn})"
        publisher = ci.publisher if ci else None
        category = ci.category if ci else None
        
        if c3 > 0 or has_c3 == 1:
            val_qty = c3
            has_div = False
        else:
            val_qty = c2 if c2 > 0 else c1
            has_div = (c2 > 0 and c1 != c2)
        
        result.append(inv_schemas.SessionItemSummary(
            isbn=isbn,
            title=title,
            publisher=publisher,
            category=category,
            total_quantity=val_qty,
            count_1_qty=c1,
            count_2_qty=c2,
            count_3_qty=c3,
            has_divergence=has_div,
            last_scanned_at=last_scanned
        ))

    result.sort(key=lambda x: x.last_scanned_at or datetime.min, reverse=True)
    return result


# Atualizar Quantidade de um Item na Sessão (com PIN do Supervisor)
@router.put("/{inventory_id}/sessions/{session_id}/items/{isbn}")
def update_session_item_quantity(
    company_id: int,
    inventory_id: int,
    session_id: int,
    isbn: str,
    payload: inv_schemas.SessionItemUpdateRequest,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Inventário não encontrado.")
    return _apply_session_item_update(inv, session_id, isbn, payload.pin, payload.new_quantity, db)


@public_router.put("/{access_token}/sessions/{session_id}/items/{isbn}")
def update_public_session_item_quantity(
    access_token: str,
    session_id: int,
    isbn: str,
    payload: inv_schemas.SessionItemUpdateRequest,
    db: Session = Depends(get_db),
):
    inv = _get_inventory_by_token(access_token, db)
    return _apply_session_item_update(inv, session_id, isbn, payload.pin, payload.new_quantity, db)


def _apply_session_item_update(inv: Inventory, session_id: int, isbn: str, pin: str, new_qty: int, db: Session):
    expected_pin = inv.supervisor_pin or "1234"
    if pin.strip() != expected_pin:
        raise HTTPException(status_code=401, detail="Senha do Supervisor incorreta.")
    
    if new_qty < 0:
        raise HTTPException(status_code=400, detail="Quantidade não pode ser negativa.")

    sess = db.query(InventorySession).filter(InventorySession.id == session_id, InventorySession.inventory_id == inv.id).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Sessão não encontrada.")

    clean_isbn = isbn.strip()

    # Buscar todas as sessões ativas da mesma localização neste inventário
    active_sessions = (
        db.query(InventorySession)
        .filter(
            InventorySession.inventory_id == inv.id,
            InventorySession.location == sess.location,
            InventorySession.status != SessionStatus.CANCELADA.value
        )
        .all()
    )
    active_session_ids = [s.id for s in active_sessions]

    # Remove bips existentes deste ISBN em TODAS as sessões ativas desta localização
    db.query(InventoryScan).filter(
        InventoryScan.inventory_id == inv.id,
        InventoryScan.session_id.in_(active_session_ids),
        InventoryScan.isbn == clean_isbn
    ).delete(synchronize_session=False)

    # Se a nova quantidade for maior que zero, cria um registro consolidado na sessão atual
    if new_qty > 0:
        import uuid
        db.add(InventoryScan(
            inventory_id=inv.id,
            company_id=inv.company_id,
            session_id=session_id,
            operator_name=sess.operator_name or "Supervisor",
            isbn=clean_isbn,
            location=sess.location,
            quantity=new_qty,
            client_uuid=f"maint-{uuid.uuid4()}",
            scanned_at=func.now()
        ))

    db.commit()

    # Recalcula total de bipagens de todas as sessões afetadas
    for s in active_sessions:
        new_total = db.query(func.coalesce(func.sum(InventoryScan.quantity), 0)).filter(InventoryScan.session_id == s.id).scalar()
        s.total_scans = int(new_total or 0)

    # Recalcula total de itens do inventário
    new_inv_total = (
        db.query(func.coalesce(func.sum(InventoryScan.quantity), 0))
        .join(InventorySession, InventoryScan.session_id == InventorySession.id)
        .filter(
            InventoryScan.inventory_id == inv.id,
            InventorySession.status != SessionStatus.CANCELADA.value
        )
        .scalar()
    )
    inv.total_scanned_items = int(new_inv_total or 0)

    db.commit()

    return {"message": "Manutenção realizada com sucesso!", "new_total_scans": sess.total_scans}


# Excluir Item da Sessão (com PIN do Supervisor)
@router.delete("/{inventory_id}/sessions/{session_id}/items/{isbn}")
def delete_session_item(
    company_id: int,
    inventory_id: int,
    session_id: int,
    isbn: str,
    pin: str,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Inventário não encontrado.")
    return _apply_session_item_update(inv, session_id, isbn, pin, 0, db)


@public_router.delete("/{access_token}/sessions/{session_id}/items/{isbn}")
def delete_public_session_item(
    access_token: str,
    session_id: int,
    isbn: str,
    pin: str,
    db: Session = Depends(get_db),
):
    inv = _get_inventory_by_token(access_token, db)
    return _apply_session_item_update(inv, session_id, isbn, pin, 0, db)


# Desfazer Último Bip da Sessão
@router.delete("/{inventory_id}/sessions/{session_id}/scans/last")
def undo_last_scan(
    company_id: int,
    inventory_id: int,
    session_id: int,
    db: Session = Depends(get_db),
    current_user: user_models.User = Depends(dependencies.get_current_user),
):
    _assert_inventory_access(current_user, company_id, db)
    inv = db.query(Inventory).filter(Inventory.id == inventory_id, Inventory.company_id == company_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Inventário não encontrado.")
    return _apply_undo_last_scan(inv, session_id, db)


@public_router.delete("/{access_token}/sessions/{session_id}/scans/last")
def undo_public_last_scan(
    access_token: str,
    session_id: int,
    db: Session = Depends(get_db),
):
    inv = _get_inventory_by_token(access_token, db)
    return _apply_undo_last_scan(inv, session_id, db)


def _apply_undo_last_scan(inv: Inventory, session_id: int, db: Session):
    last_scan = (
        db.query(InventoryScan)
        .filter(InventoryScan.inventory_id == inv.id, InventoryScan.session_id == session_id)
        .order_by(InventoryScan.id.desc())
        .first()
    )
    if not last_scan:
        raise HTTPException(status_code=404, detail="Nenhum bip encontrado nesta sessão para desfazer.")

    removed_isbn = last_scan.isbn
    removed_qty = last_scan.quantity
    db.delete(last_scan)
    db.commit()

    sess = db.query(InventorySession).filter(InventorySession.id == session_id).first()
    if sess:
        new_total = db.query(func.coalesce(func.sum(InventoryScan.quantity), 0)).filter(InventoryScan.session_id == session_id).scalar()
        sess.total_scans = int(new_total or 0)
        db.commit()

    return {
        "message": f"Último bip do ISBN {removed_isbn} ({removed_qty} un) foi desfeito!",
        "removed_isbn": removed_isbn,
        "removed_quantity": removed_qty,
        "session_total_scans": sess.total_scans if sess else 0
    }
