import asyncio
import csv
import io
import json
import math
import re
import time
import unicodedata
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.models.bookinfo_campaign import (
    BookinfoCampaign,
    BookinfoCampaignItem,
    BookinfoCampaignOrderLink,
)
from app.models.company_settings import CompanySettings
from app.models.customer import Customer
from app.models.order import Order, OrderItem
from app.models.user import User, UserRole
from app.api.bookinfo_hub import (
    get_bookinfo_client,
    _BOOKINFO_ORDERS_SCAN_CACHE,
    _BOOKINFO_ORDERS_SCAN_TTL_SECONDS,
    _prune_bookinfo_scan_cache,
    _parse_bookinfo_dt,
)

router = APIRouter(prefix="/bookinfo/campaigns", tags=["bookinfo-campaigns"])

# Limite rígido mandatório para planilhas (AGENTS.md Regra 1: máximo 10 MB)
MAX_SPREADSHEET_BYTES = 10 * 1024 * 1024
ALLOWED_EXTENSIONS = {".xlsx", ".csv"}

# Diretório raiz de uploads isolado por seller (uploads/<company_id>/sheets/)
_REPO_ROOT = Path(__file__).resolve().parents[3]
_UPLOADS_ROOT = _REPO_ROOT / "uploads"


def _require_seller_or_master(current_user: User) -> int:
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
    if not current_user.company_id:
        raise HTTPException(status_code=400, detail="Empresa do usuário não identificada.")
    return int(current_user.company_id)


def _is_campaigns_module_enabled(db: Session, company_id: int) -> bool:
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    return bool(settings and getattr(settings, "bookinfo_campaigns_enabled", False))


def _require_campaigns_module(db: Session, company_id: int) -> None:
    if not _is_campaigns_module_enabled(db, company_id):
        raise HTTPException(
            status_code=403,
            detail="O módulo 'Campanhas Bookinfo (Planilhas Consolidadas)' não está ativo para esta empresa. Ative-o em Configurações > Bookinfo.",
        )


def _normalize_header(raw: Any) -> str:
    if raw is None:
        return ""
    s = str(raw).strip()
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-zA-Z0-9]+", "_", s.lower()).strip("_")
    return s


def _clean_numeric_code(raw: Any, pad_cnpj: bool = False) -> str:
    """
    Extrai apenas dígitos de CNPJ ou ISBN, lidando com precisão contra
    floats do Excel (ex: 9788535914849.0), notação científica (9.78853E+12)
    e zeros à esquerda suprimidos em CNPJs numéricos.
    """
    if raw is None:
        return ""
    if isinstance(raw, bool):
        return ""
    if isinstance(raw, int):
        digits = str(abs(raw))
    elif isinstance(raw, float):
        if math.isnan(raw) or math.isinf(raw):
            return ""
        digits = f"{abs(raw):.0f}"
    else:
        s = str(raw).strip()
        if not s:
            return ""
        # Trata strings em notação científica ou decimal exata vinda de CSV/Excel
        if re.fullmatch(r"\d+(?:[.,]\d+)?[eE][+-]?\d+", s) or re.fullmatch(r"\d+\.0+", s):
            try:
                d = Decimal(s.replace(",", "."))
                digits = f"{abs(d):.0f}"
            except (InvalidOperation, ValueError):
                digits = "".join(ch for ch in s if ch.isdigit())
        else:
            digits = "".join(ch for ch in s if ch.isdigit())

    if pad_cnpj and digits and len(digits) in (12, 13):
        digits = digits.zfill(14)
    return digits


def _parse_int_qty(raw: Any) -> int:
    if raw is None or isinstance(raw, bool):
        return 0
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        if math.isnan(raw) or math.isinf(raw):
            return 0
        return int(round(raw))
    s = str(raw).strip()
    if not s:
        return 0
    # Ex: "1.200", "10,00", "5"
    s_clean = s.replace(" ", "")
    if "," in s_clean and "." in s_clean:
        # Formato pt-BR 1.200,00
        s_clean = s_clean.replace(".", "").replace(",", ".")
    elif "," in s_clean:
        s_clean = s_clean.replace(",", ".")
    try:
        val = float(s_clean)
        if math.isnan(val) or math.isinf(val):
            return 0
        return int(round(val))
    except ValueError:
        return 0


def _detect_columns(header_row: List[Any]) -> Optional[Dict[str, int]]:
    """
    Mapeia dinamicamente os índices das colunas CNPJ, ISBN, Quantidade (obrigatórias)
    e Título / Nome do Cliente (opcionais).
    """
    norm_cols = [_normalize_header(c) for c in header_row]
    col_map: Dict[str, int] = {}

    cnpj_exact = {"cnpj", "cnpj_comprador", "cnpj_cliente", "cpf_cnpj", "cnpj_cpf", "documento", "doc_cliente", "cnpj_destinatario", "cnpj_livraria"}
    isbn_exact = {"isbn", "isbn13", "isbn_13", "ean", "ean13", "ean_13", "ean_isbn", "codigo_barras", "cod_barras", "barras", "gtin", "cod_isbn"}
    qty_exact = {"quantidade", "qtd", "qtde", "qty", "qtd_pedida", "quantidade_pedida", "unidades", "exemplares", "quant", "qtd_solicitada", "pedido_qtd"}
    title_exact = {"titulo", "nome", "nome_item", "item", "produto", "descricao", "livro", "obra", "nome_produto", "titulo_item", "titulo_livro", "desc_item"}
    cust_exact = {"cliente", "razao_social", "nome_cliente", "comprador", "nome_comprador", "livraria", "empresa", "fantasia", "nome_fantasia"}

    for idx, col in enumerate(norm_cols):
        if not col:
            continue
        if "cnpj" not in col_map and (col in cnpj_exact or "cnpj" in col):
            col_map["cnpj"] = idx
        elif "isbn" not in col_map and (col in isbn_exact or "isbn" in col or col.startswith("ean")):
            col_map["isbn"] = idx
        elif "qty" not in col_map and (col in qty_exact or col.startswith("qtd") or col.startswith("quant")):
            col_map["qty"] = idx
        elif "customer_name" not in col_map and (col in cust_exact or "razao" in col or "comprador" in col or "livraria" in col):
            col_map["customer_name"] = idx
        elif "title" not in col_map and (col in title_exact or "titulo" in col or "livro" in col or "produto" in col or "descricao" in col):
            col_map["title"] = idx

    if "cnpj" in col_map and "isbn" in col_map and "qty" in col_map:
        return col_map
    return None


def _iter_spreadsheet_rows(content: bytes, ext: str):
    if ext == ".xlsx":
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            ws = wb.active
            if ws is None:
                return
            for row in ws.iter_rows(values_only=True):
                yield list(row)
        finally:
            wb.close()
    elif ext == ".csv":
        text_content = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                text_content = content.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text_content is None:
            raise HTTPException(status_code=400, detail="Não foi possível decodificar o arquivo CSV.")
        sample = text_content[:4096]
        delimiter = ";"
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=";,\t")
            delimiter = dialect.delimiter
        except Exception:
            if sample.count(";") >= sample.count(","):
                delimiter = ";"
            else:
                delimiter = ","
        reader = csv.reader(io.StringIO(text_content), delimiter=delimiter)
        for row in reader:
            yield list(row)


def parse_campaign_spreadsheet(content: bytes, filename: str) -> Dict[str, Any]:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Formato inválido. Envie uma planilha Excel (.xlsx) ou CSV (.csv).",
        )

    col_map: Optional[Dict[str, int]] = None
    header_found_at = -1
    buffered_prefix: List[List[Any]] = []
    aggregated: Dict[Tuple[str, str], Dict[str, Any]] = {}
    valid_rows = 0
    skipped_rows = 0

    try:
        row_iter = _iter_spreadsheet_rows(content, ext)
        for row_idx, row in enumerate(row_iter):
            if col_map is None:
                if row_idx < 10:
                    detected = _detect_columns(row)
                    if detected:
                        col_map = detected
                        header_found_at = row_idx
                        continue
                    buffered_prefix.append(row)
                    continue
                else:
                    break

            # Pula linhas totalmente vazias
            if not row or all(cell is None or str(cell).strip() == "" for cell in row):
                continue

            def _get(key: str) -> Any:
                idx = col_map.get(key)  # type: ignore[union-attr]
                if idx is None or idx >= len(row):
                    return None
                return row[idx]

            cnpj = _clean_numeric_code(_get("cnpj"), pad_cnpj=True)
            isbn = _clean_numeric_code(_get("isbn"), pad_cnpj=False)
            qty = _parse_int_qty(_get("qty"))

            if not cnpj or len(cnpj) < 11 or not isbn or len(isbn) < 8 or qty <= 0:
                skipped_rows += 1
                continue

            title_raw = _get("title")
            title = str(title_raw).strip()[:255] if title_raw is not None and str(title_raw).strip() else None
            cust_raw = _get("customer_name")
            cust_name = str(cust_raw).strip()[:255] if cust_raw is not None and str(cust_raw).strip() else None

            key = (cnpj, isbn)
            if key not in aggregated:
                aggregated[key] = {
                    "cnpj": cnpj,
                    "isbn13": isbn,
                    "expected_qty": qty,
                    "source_rows": 1,
                    "title": title,
                    "customer_name": cust_name,
                }
            else:
                aggregated[key]["expected_qty"] += qty
                aggregated[key]["source_rows"] += 1
                if not aggregated[key]["title"] and title:
                    aggregated[key]["title"] = title
                if not aggregated[key]["customer_name"] and cust_name:
                    aggregated[key]["customer_name"] = cust_name

            valid_rows += 1
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Erro ao ler a planilha: {str(e)}")

    if col_map is None:
        raise HTTPException(
            status_code=400,
            detail=(
                "Não foi possível identificar as colunas obrigatórias na planilha. "
                "Certifique-se de incluir cabeçalhos para CNPJ, ISBN e Quantidade (ex: CNPJ | ISBN | Quantidade | Título)."
            ),
        )

    if not aggregated:
        raise HTTPException(
            status_code=400,
            detail="Nenhuma linha válida (com CNPJ, ISBN e Quantidade > 0) foi encontrada na planilha.",
        )

    cnpjs = {k[0] for k in aggregated.keys()}
    total_units = sum(v["expected_qty"] for v in aggregated.values())

    return {
        "items": list(aggregated.values()),
        "total_rows": valid_rows,
        "skipped_rows": skipped_rows,
        "total_cnpjs": len(cnpjs),
        "total_items": len(aggregated),
        "total_units": total_units,
        "header_row_index": header_found_at + 1,
    }


def _recompute_campaign_cnpj_progress(db: Session, campaign_id: int, cnpj: str) -> None:
    """
    Recalcula reconciled_qty e status de todos os BookinfoCampaignItem de um (campaign_id, cnpj)
    somando os links ativos em BookinfoCampaignOrderLink. Garante 100% de idempotência.
    """
    links = (
        db.query(BookinfoCampaignOrderLink)
        .filter(
            BookinfoCampaignOrderLink.campaign_id == campaign_id,
            BookinfoCampaignOrderLink.cnpj == cnpj,
        )
        .all()
    )
    reconciled_by_isbn: Dict[str, int] = {}
    for lnk in links:
        try:
            payload = json.loads(lnk.items_json or "{}")
        except Exception:
            payload = {}
        if isinstance(payload, dict):
            for isbn_key, qty_val in payload.items():
                try:
                    reconciled_by_isbn[str(isbn_key)] = reconciled_by_isbn.get(str(isbn_key), 0) + int(qty_val or 0)
                except (ValueError, TypeError):
                    continue

    items = (
        db.query(BookinfoCampaignItem)
        .filter(
            BookinfoCampaignItem.campaign_id == campaign_id,
            BookinfoCampaignItem.cnpj == cnpj,
        )
        .all()
    )
    for item in items:
        rec_qty = reconciled_by_isbn.get(item.isbn13, 0)
        item.reconciled_qty = rec_qty
        if rec_qty >= item.expected_qty and item.expected_qty > 0:
            item.status = "CONCILIADO"
        elif rec_qty > 0:
            item.status = "PARCIAL"
        else:
            item.status = "PENDENTE"


def _serialize_campaign_summary(
    camp: BookinfoCampaign,
    stats: Dict[str, Any],
) -> Dict[str, Any]:
    total_units = int(stats.get("total_units") or camp.total_units or 0)
    reconciled_units = int(stats.get("reconciled_units") or 0)
    capped_reconciled_units = int(stats.get("capped_reconciled_units") or 0)
    total_items = int(stats.get("total_items") or camp.total_items or 0)
    reconciled_items = int(stats.get("reconciled_items") or 0)
    total_cnpjs = int(stats.get("total_cnpjs") or camp.total_cnpjs or 0)
    reconciled_cnpjs = int(stats.get("reconciled_cnpjs") or 0)
    progress_pct = round((capped_reconciled_units / total_units) * 100, 1) if total_units > 0 else 0.0

    return {
        "id": camp.id,
        "name": camp.name,
        "filename": camp.filename,
        "status": camp.status,
        "notes": camp.notes,
        "total_rows": camp.total_rows,
        "total_cnpjs": total_cnpjs,
        "reconciled_cnpjs": reconciled_cnpjs,
        "pending_cnpjs": max(0, total_cnpjs - reconciled_cnpjs),
        "total_items": total_items,
        "reconciled_items": reconciled_items,
        "total_units": total_units,
        "reconciled_units": reconciled_units,
        "pending_units": max(0, total_units - capped_reconciled_units),
        "progress_pct": progress_pct,
        "linked_orders_count": int(stats.get("linked_orders_count") or 0),
        "created_at": camp.created_at.isoformat() if camp.created_at else None,
        "updated_at": camp.updated_at.isoformat() if camp.updated_at else None,
        "finished_at": camp.finished_at.isoformat() if camp.finished_at else None,
    }


# ─── Endpoints de Gestão de Campanhas ────────────────────────────────────────

@router.get("")
def list_campaigns(
    status: Optional[str] = Query("ALL", description="ALL | EM_ANDAMENTO | FINALIZADA"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    company_id = _require_seller_or_master(current_user)
    _require_campaigns_module(db, company_id)
    q = db.query(BookinfoCampaign).filter(BookinfoCampaign.company_id == company_id)
    status_norm = (status or "ALL").strip().upper()
    if status_norm in ("EM_ANDAMENTO", "FINALIZADA"):
        q = q.filter(BookinfoCampaign.status == status_norm)

    campaigns = q.order_by(BookinfoCampaign.created_at.desc()).all()
    if not campaigns:
        return {"campaigns": [], "active_count": 0, "finished_count": 0}

    camp_ids = [c.id for c in campaigns]

    # Agrega métricas de itens por campanha em 1 query leve
    item_rows = (
        db.query(
            BookinfoCampaignItem.campaign_id,
            BookinfoCampaignItem.cnpj,
            BookinfoCampaignItem.expected_qty,
            BookinfoCampaignItem.reconciled_qty,
            BookinfoCampaignItem.status,
        )
        .filter(BookinfoCampaignItem.campaign_id.in_(camp_ids))
        .all()
    )

    stats_by_camp: Dict[int, Dict[str, Any]] = {}
    cnpj_status_map: Dict[int, Dict[str, List[bool]]] = {}
    for cid, cnpj, exp_q, rec_q, st in item_rows:
        s = stats_by_camp.setdefault(
            cid,
            {
                "total_items": 0,
                "reconciled_items": 0,
                "total_units": 0,
                "reconciled_units": 0,
                "capped_reconciled_units": 0,
                "linked_orders_count": 0,
            },
        )
        exp_i = int(exp_q or 0)
        rec_i = int(rec_q or 0)
        s["total_items"] += 1
        s["total_units"] += exp_i
        s["reconciled_units"] += rec_i
        s["capped_reconciled_units"] += min(exp_i, rec_i)
        is_done = st == "CONCILIADO" or (exp_i > 0 and rec_i >= exp_i)
        if is_done:
            s["reconciled_items"] += 1
        cnpj_status_map.setdefault(cid, {}).setdefault(cnpj, []).append(is_done)

    for cid, cnpj_map in cnpj_status_map.items():
        s = stats_by_camp[cid]
        s["total_cnpjs"] = len(cnpj_map)
        s["reconciled_cnpjs"] = sum(1 for flags in cnpj_map.values() if flags and all(flags))

    link_counts = (
        db.query(
            BookinfoCampaignOrderLink.campaign_id,
            func.count(BookinfoCampaignOrderLink.id),
        )
        .filter(BookinfoCampaignOrderLink.campaign_id.in_(camp_ids))
        .group_by(BookinfoCampaignOrderLink.campaign_id)
        .all()
    )
    for cid, cnt in link_counts:
        stats_by_camp.setdefault(cid, {})["linked_orders_count"] = int(cnt or 0)

    # Contadores globais (Em Andamento vs Finalizadas)
    status_counts = dict(
        db.query(BookinfoCampaign.status, func.count(BookinfoCampaign.id))
        .filter(BookinfoCampaign.company_id == company_id)
        .group_by(BookinfoCampaign.status)
        .all()
    )

    return {
        "campaigns": [_serialize_campaign_summary(c, stats_by_camp.get(c.id, {})) for c in campaigns],
        "active_count": int(status_counts.get("EM_ANDAMENTO", 0)),
        "finished_count": int(status_counts.get("FINALIZADA", 0)),
    }


@router.get("/active-cnpjs")
def get_active_campaign_cnpjs(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Endpoint ultra-leve para a listagem /bookinfo/orders marcar quais CNPJs possuem
    uma ou mais campanhas EM_ANDAMENTO aguardando confronto.
    """
    company_id = _require_seller_or_master(current_user)
    if not _is_campaigns_module_enabled(db, company_id):
        return {
            "module_enabled": False,
            "active_campaigns_count": 0,
            "cnpjs": {},
        }
    rows = (
        db.query(
            BookinfoCampaign.id,
            BookinfoCampaign.name,
            BookinfoCampaignItem.cnpj,
            func.count(BookinfoCampaignItem.id).label("total_items"),
            func.sum(BookinfoCampaignItem.expected_qty).label("total_units"),
            func.sum(BookinfoCampaignItem.reconciled_qty).label("reconciled_units"),
        )
        .join(BookinfoCampaignItem, BookinfoCampaignItem.campaign_id == BookinfoCampaign.id)
        .filter(
            BookinfoCampaign.company_id == company_id,
            BookinfoCampaign.status == "EM_ANDAMENTO",
        )
        .group_by(BookinfoCampaign.id, BookinfoCampaign.name, BookinfoCampaignItem.cnpj)
        .all()
    )

    cnpjs_map: Dict[str, List[Dict[str, Any]]] = {}
    for cid, cname, cnpj, t_items, t_units, r_units in rows:
        t_u = int(t_units or 0)
        r_u = int(r_units or 0)
        cnpjs_map.setdefault(cnpj, []).append(
            {
                "campaign_id": cid,
                "campaign_name": cname,
                "total_items": int(t_items or 0),
                "total_units": t_u,
                "reconciled_units": r_u,
                "pending_units": max(0, t_u - r_u),
            }
        )

    return {
        "module_enabled": True,
        "active_campaigns_count": len({r[0] for r in rows}),
        "cnpjs": cnpjs_map,
    }


@router.post("/upload")
async def upload_campaign_spreadsheet(
    file: UploadFile = File(...),
    name: str = Form(...),
    notes: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Recebe uma planilha consolidada (.xlsx ou .csv, máximo 10 MB), consolida linhas repetidas
    por (CNPJ, ISBN) somando as quantidades e cria a campanha em status EM_ANDAMENTO.
    """
    company_id = _require_seller_or_master(current_user)
    _require_campaigns_module(db, company_id)

    clean_name = (name or "").strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Informe um nome para a campanha.")

    orig_filename = file.filename or "planilha.xlsx"
    ext = Path(orig_filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Formato não suportado. Envie arquivos .xlsx ou .csv.",
        )

    # Leitura em chunks com trava rígida de 10 MB (AGENTS.md Regra 1)
    chunks: List[bytes] = []
    total_bytes = 0
    chunk_size = 256 * 1024
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > MAX_SPREADSHEET_BYTES:
            raise HTTPException(
                status_code=413,
                detail="O arquivo excede o limite máximo permitido de 10 MB para planilhas.",
            )
        chunks.append(chunk)

    content = b"".join(chunks)
    if not content:
        raise HTTPException(status_code=400, detail="O arquivo enviado está vazio.")

    parsed = parse_campaign_spreadsheet(content, orig_filename)

    # Salva cópia organizada na subpasta isolada do seller: uploads/<company_id>/sheets/
    rel_file_path: Optional[str] = None
    try:
        seller_sheets_dir = _UPLOADS_ROOT / str(company_id) / "sheets"
        seller_sheets_dir.mkdir(parents=True, exist_ok=True)
        safe_base = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(orig_filename).name)[:100]
        stored_name = f"campaign_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}_{safe_base}"
        target_path = seller_sheets_dir / stored_name
        target_path.write_bytes(content)
        rel_file_path = f"uploads/{company_id}/sheets/{stored_name}"
    except Exception:
        rel_file_path = None

    campaign = BookinfoCampaign(
        company_id=company_id,
        name=clean_name[:200],
        filename=orig_filename[:255],
        file_path=rel_file_path,
        status="EM_ANDAMENTO",
        notes=(notes or "").strip() or None,
        total_rows=parsed["total_rows"],
        total_cnpjs=parsed["total_cnpjs"],
        total_items=parsed["total_items"],
        total_units=parsed["total_units"],
        created_by_user_id=current_user.id,
    )
    db.add(campaign)
    db.flush()

    db_items = [
        BookinfoCampaignItem(
            campaign_id=campaign.id,
            company_id=company_id,
            cnpj=row["cnpj"],
            customer_name=row["customer_name"],
            isbn13=row["isbn13"],
            title=row["title"],
            expected_qty=row["expected_qty"],
            reconciled_qty=0,
            source_rows=row["source_rows"],
            status="PENDENTE",
        )
        for row in parsed["items"]
    ]
    db.bulk_save_objects(db_items)
    db.commit()
    db.refresh(campaign)

    return {
        "message": f"Campanha '{campaign.name}' criada em andamento com {parsed['total_cnpjs']} CNPJ(s) e {parsed['total_items']} ISBN(s) consolidados.",
        "campaign": _serialize_campaign_summary(
            campaign,
            {
                "total_cnpjs": parsed["total_cnpjs"],
                "reconciled_cnpjs": 0,
                "total_items": parsed["total_items"],
                "reconciled_items": 0,
                "total_units": parsed["total_units"],
                "reconciled_units": 0,
                "capped_reconciled_units": 0,
                "linked_orders_count": 0,
            },
        ),
        "skipped_rows": parsed["skipped_rows"],
    }


@router.get("/{campaign_id}")
def get_campaign_detail(
    campaign_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    company_id = _require_seller_or_master(current_user)
    _require_campaigns_module(db, company_id)
    campaign = (
        db.query(BookinfoCampaign)
        .filter(
            BookinfoCampaign.id == campaign_id,
            BookinfoCampaign.company_id == company_id,
        )
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="Campanha não encontrada.")

    items = (
        db.query(BookinfoCampaignItem)
        .filter(BookinfoCampaignItem.campaign_id == campaign.id)
        .order_by(BookinfoCampaignItem.cnpj.asc(), BookinfoCampaignItem.isbn13.asc())
        .all()
    )
    links = (
        db.query(BookinfoCampaignOrderLink)
        .filter(BookinfoCampaignOrderLink.campaign_id == campaign.id)
        .order_by(BookinfoCampaignOrderLink.reconciled_at.desc())
        .all()
    )

    cnpjs = list({i.cnpj for i in items})
    customers_map: Dict[str, str] = {}
    if cnpjs:
        db_customers = (
            db.query(Customer.document, Customer.name)
            .filter(Customer.company_id == company_id, Customer.document.in_(cnpjs))
            .all()
        )
        customers_map = {str(doc): str(nm) for doc, nm in db_customers if doc}

    links_by_cnpj: Dict[str, List[Dict[str, Any]]] = {}
    for lnk in links:
        links_by_cnpj.setdefault(lnk.cnpj, []).append(
            {
                "id": lnk.id,
                "order_external_id": lnk.order_external_id,
                "order_id": lnk.order_id,
                "pedido_cliente": lnk.pedido_cliente,
                "matched_isbns": lnk.matched_isbns,
                "matched_units": lnk.matched_units,
                "reconciled_at": lnk.reconciled_at.isoformat() if lnk.reconciled_at else None,
            }
        )

    groups_map: Dict[str, Dict[str, Any]] = {}
    total_units = 0
    reconciled_units = 0
    capped_reconciled_units = 0
    reconciled_items = 0

    for it in items:
        exp_q = int(it.expected_qty or 0)
        rec_q = int(it.reconciled_qty or 0)
        total_units += exp_q
        reconciled_units += rec_q
        capped_reconciled_units += min(exp_q, rec_q)
        is_done = it.status == "CONCILIADO" or (exp_q > 0 and rec_q >= exp_q)
        if is_done:
            reconciled_items += 1

        grp = groups_map.setdefault(
            it.cnpj,
            {
                "cnpj": it.cnpj,
                "customer_name": customers_map.get(it.cnpj) or it.customer_name or "Cliente não cadastrado no ERP",
                "has_erp_customer": it.cnpj in customers_map,
                "total_items": 0,
                "reconciled_items": 0,
                "total_units": 0,
                "reconciled_units": 0,
                "pending_units": 0,
                "reconciled_orders": links_by_cnpj.get(it.cnpj, []),
                "items": [],
            },
        )
        grp["total_items"] += 1
        if is_done:
            grp["reconciled_items"] += 1
        grp["total_units"] += exp_q
        grp["reconciled_units"] += rec_q
        grp["pending_units"] += max(0, exp_q - rec_q)
        grp["items"].append(
            {
                "id": it.id,
                "isbn13": it.isbn13,
                "title": it.title,
                "expected_qty": exp_q,
                "reconciled_qty": rec_q,
                "pending_qty": max(0, exp_q - rec_q),
                "source_rows": it.source_rows,
                "status": "CONCILIADO" if is_done else ("PARCIAL" if rec_q > 0 else "PENDENTE"),
            }
        )

    cnpj_groups = list(groups_map.values())
    reconciled_cnpjs = 0
    for grp in cnpj_groups:
        if grp["total_items"] > 0 and grp["reconciled_items"] >= grp["total_items"]:
            grp["status"] = "CONCILIADO"
            reconciled_cnpjs += 1
        elif grp["reconciled_units"] > 0:
            grp["status"] = "PARCIAL"
        else:
            grp["status"] = "PENDENTE"

    # Ordena: pendentes/parciais primeiro, depois conciliados
    status_rank = {"PENDENTE": 0, "PARCIAL": 1, "CONCILIADO": 2}
    cnpj_groups.sort(key=lambda g: (status_rank.get(g["status"], 9), g["customer_name"].lower()))

    summary = _serialize_campaign_summary(
        campaign,
        {
            "total_cnpjs": len(cnpj_groups),
            "reconciled_cnpjs": reconciled_cnpjs,
            "total_items": len(items),
            "reconciled_items": reconciled_items,
            "total_units": total_units,
            "reconciled_units": reconciled_units,
            "capped_reconciled_units": capped_reconciled_units,
            "linked_orders_count": len(links),
        },
    )

    return {
        "campaign": summary,
        "cnpjs": cnpj_groups,
    }


class CampaignStatusUpdate(BaseModel):
    status: str  # EM_ANDAMENTO | FINALIZADA


@router.patch("/{campaign_id}/status")
def update_campaign_status(
    campaign_id: int,
    body: CampaignStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    company_id = _require_seller_or_master(current_user)
    _require_campaigns_module(db, company_id)
    new_status = (body.status or "").strip().upper()
    if new_status not in ("EM_ANDAMENTO", "FINALIZADA"):
        raise HTTPException(status_code=400, detail="Status inválido. Use EM_ANDAMENTO ou FINALIZADA.")

    campaign = (
        db.query(BookinfoCampaign)
        .filter(BookinfoCampaign.id == campaign_id, BookinfoCampaign.company_id == company_id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="Campanha não encontrada.")

    campaign.status = new_status
    campaign.finished_at = datetime.utcnow() if new_status == "FINALIZADA" else None
    db.commit()
    db.refresh(campaign)

    return {
        "id": campaign.id,
        "status": campaign.status,
        "finished_at": campaign.finished_at.isoformat() if campaign.finished_at else None,
        "message": (
            f"Campanha '{campaign.name}' finalizada. Pedidos deste CNPJ agora seguem sem confronto com esta planilha."
            if new_status == "FINALIZADA"
            else f"Campanha '{campaign.name}' reaberta em andamento."
        ),
    }


@router.delete("/{campaign_id}")
def delete_campaign(
    campaign_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    company_id = _require_seller_or_master(current_user)
    _require_campaigns_module(db, company_id)
    campaign = (
        db.query(BookinfoCampaign)
        .filter(BookinfoCampaign.id == campaign_id, BookinfoCampaign.company_id == company_id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="Campanha não encontrada.")

    camp_name = campaign.name
    # Remove arquivo salvo em uploads/<company_id>/sheets se existir
    if campaign.file_path:
        try:
            full_p = _REPO_ROOT / campaign.file_path
            if full_p.is_file() and _UPLOADS_ROOT in full_p.parents:
                full_p.unlink(missing_ok=True)
        except Exception:
            pass

    db.delete(campaign)
    db.commit()
    return {"message": f"Campanha '{camp_name}' removida com sucesso."}


# ─── Confronto Automático na Tela de Pedido Bookinfo ─────────────────────────

async def _find_other_pending_bookinfo_orders(
    db: Session,
    company_id: int,
    cnpj_clean: str,
    current_order_id: str,
    active_campaign_ids: List[int],
) -> List[Dict[str, Any]]:
    """
    Identifica TODOS os outros pedidos pendentes para o mesmo CNPJ, combinando:
    1) Base local PostgreSQL (ord_order origin='bookinfo' não faturados/cancelados);
    2) Fila ativa na API Bookinfo (AGUARDANDO_PROCESSAMENTO e RECEBIDO), aproveitando
       o cache curto de 45s de bookinfo_hub.py para velocidade e segurança.
    """
    found: Dict[str, Dict[str, Any]] = {}

    # 1. Pedidos já espelhados localmente no Cronuz B2B para este CNPJ
    local_rows = (
        db.query(Order)
        .join(Customer, Customer.id == Order.customer_id)
        .filter(
            Order.company_id == company_id,
            Order.origin == "bookinfo",
            Customer.document == cnpj_clean,
            Order.external_id.isnot(None),
        )
        .all()
    )
    closed_local_statuses = {"CANCELLED", "CANCELADO", "CONCLUIDO", "FATURADO", "INVOICED", "RECUSADO"}
    for lo in local_rows:
        ext_id = str(lo.external_id or "")
        if not ext_id or ext_id == str(current_order_id):
            continue
        st_upper = str(lo.status or "").upper()
        if st_upper in closed_local_statuses or bool(lo.bookinfo_nfe_sent):
            continue
        found[ext_id] = {
            "order_id": ext_id,
            "pedido_cliente": lo.customer_order_ref or lo.partner_reference,
            "status": lo.status,
            "horus_pedido_venda": lo.horus_pedido_venda,
            "data_criacao": lo.created_at.strftime("%d/%m/%Y %H:%M") if lo.created_at else None,
            "sort_ts": lo.created_at.timestamp() if lo.created_at else 0.0,
            "valor_total": float(lo.total or 0),
            "total_itens": len(lo.items or []),
            "source": "local",
        }

    # 2. Fila ativa na API Bookinfo (AGUARDANDO_PROCESSAMENTO e RECEBIDO) — com timeout seguro de 6s
    try:
        async def _scan_status(bk_status: str) -> List[Dict[str, Any]]:
            now_ts = time.monotonic()
            _prune_bookinfo_scan_cache(now_ts)
            cache_key = (company_id, bk_status)
            cached = _BOOKINFO_ORDERS_SCAN_CACHE.get(cache_key)
            if cached and (now_ts - float(cached.get("ts") or 0)) <= _BOOKINFO_ORDERS_SCAN_TTL_SECONDS:
                return cached.get("itens") or []

            async with get_bookinfo_client(company_id, db) as client:
                r0 = await client.get("/pedido", params={"pagina": 0, "tamanho": 100, "status": bk_status})
                if r0.status_code != 200:
                    return []
                d0 = r0.json()
                items_all = list(d0.get("itens") or [])
                total_avail = int(d0.get("total") or d0.get("totalElementos") or len(items_all))
                # Limita a 5 páginas (500 pedidos por status pendente) para manter latência ultra-baixa
                pages_needed = min(5, max(1, math.ceil(total_avail / 100))) if total_avail > 0 else 1
                if pages_needed > 1:
                    extra_res = await asyncio.gather(
                        *[
                            client.get("/pedido", params={"pagina": pg, "tamanho": 100, "status": bk_status})
                            for pg in range(1, pages_needed)
                        ],
                        return_exceptions=True,
                    )
                    seen = {str(o.get("id") or "") for o in items_all}
                    for resp_pg in extra_res:
                        if not isinstance(resp_pg, Exception) and resp_pg.status_code == 200:
                            for o in (resp_pg.json().get("itens") or []):
                                oid = str(o.get("id") or "")
                                if oid and oid not in seen:
                                    seen.add(oid)
                                    items_all.append(o)

                _BOOKINFO_ORDERS_SCAN_CACHE[cache_key] = {
                    "ts": time.monotonic(),
                    "itens": items_all,
                    "api_total_available": total_avail,
                    "api_truncated": total_avail > 500,
                }
                _prune_bookinfo_scan_cache(time.monotonic())
                return items_all

        api_lists = await asyncio.wait_for(
            asyncio.gather(
                _scan_status("AGUARDANDO_PROCESSAMENTO"),
                _scan_status("RECEBIDO"),
                return_exceptions=True,
            ),
            timeout=6.0,
        )
        for lst in api_lists:
            if not isinstance(lst, list):
                continue
            for o in lst:
                o_cnpj = _clean_numeric_code(o.get("cnpjComprador"), pad_cnpj=True)
                o_id = str(o.get("id") or "")
                if not o_id or o_id == str(current_order_id) or o_cnpj != cnpj_clean:
                    continue
                existing = found.get(o_id)
                found[o_id] = {
                    "order_id": o_id,
                    "pedido_cliente": o.get("pedidoCliente") or (existing["pedido_cliente"] if existing else None),
                    "status": o.get("status") or (existing["status"] if existing else "AGUARDANDO_PROCESSAMENTO"),
                    "horus_pedido_venda": existing["horus_pedido_venda"] if existing else o.get("numeroPedidoERP"),
                    "data_criacao": o.get("dataCriacao") or (existing["data_criacao"] if existing else None),
                    "sort_ts": _parse_bookinfo_dt(o.get("dataCriacao")) or (existing["sort_ts"] if existing else 0.0),
                    "valor_total": float(o.get("valorTotal") or (existing["valor_total"] if existing else 0)),
                    "total_itens": len(o.get("itens") or []) or (existing["total_itens"] if existing else 0),
                    "source": "bookinfo_api",
                }
    except Exception:
        # Fallback silencioso para base local caso API Bookinfo oscile
        pass

    # Verifica quais desses outros pedidos já foram conciliados em alguma campanha ativa
    other_ids = list(found.keys())
    reconciled_map: Dict[str, List[int]] = {}
    if other_ids and active_campaign_ids:
        lnk_rows = (
            db.query(BookinfoCampaignOrderLink.order_external_id, BookinfoCampaignOrderLink.campaign_id)
            .filter(
                BookinfoCampaignOrderLink.campaign_id.in_(active_campaign_ids),
                BookinfoCampaignOrderLink.order_external_id.in_(other_ids),
            )
            .all()
        )
        for ext_id, cid in lnk_rows:
            reconciled_map.setdefault(str(ext_id), []).append(int(cid))

    result = []
    for ext_id, info in found.items():
        rec_cids = reconciled_map.get(ext_id, [])
        result.append(
            {
                "order_id": info["order_id"],
                "pedido_cliente": info["pedido_cliente"],
                "status": info["status"],
                "horus_pedido_venda": info["horus_pedido_venda"],
                "data_criacao": info["data_criacao"],
                "valor_total": info["valor_total"],
                "total_itens": info["total_itens"],
                "reconciled_campaign_ids": rec_cids,
                "is_reconciled": len(rec_cids) > 0,
                "_sort_ts": info["sort_ts"],
            }
        )

    # Mais antigos primeiro para seguir a fila cronológica de conferência
    result.sort(key=lambda r: (r["is_reconciled"], r["_sort_ts"]))
    for r in result:
        r.pop("_sort_ts", None)
    return result


async def _load_order_items_and_cnpj(
    db: Session,
    company_id: int,
    order_id: str,
    cnpj_hint: Optional[str] = None,
) -> Tuple[str, Optional[Order], Optional[str], Dict[str, Dict[str, Any]]]:
    """
    Retorna (cnpj_clean, local_order, pedido_cliente, order_items_by_isbn).
    Prioriza os itens locais (ord_order_item) quando o pedido já foi recebido localmente,
    garantindo que edições manuais/adições via 'Alterar Pedido Origem' reflitam ao vivo.
    """
    local_order = (
        db.query(Order)
        .filter(
            Order.company_id == company_id,
            Order.origin == "bookinfo",
            Order.external_id == str(order_id),
        )
        .first()
    )

    cnpj_clean = _clean_numeric_code(cnpj_hint, pad_cnpj=True)
    if not cnpj_clean and local_order and local_order.customer:
        cnpj_clean = _clean_numeric_code(local_order.customer.document, pad_cnpj=True)

    pedido_cliente = local_order.customer_order_ref if local_order else None
    order_items_by_isbn: Dict[str, Dict[str, Any]] = {}

    if local_order and local_order.items:
        for it in local_order.items:
            isbn = _clean_numeric_code(it.ean_isbn or it.sku, pad_cnpj=False)
            if not isbn:
                continue
            qty_req = int(it.quantity_requested if it.quantity_requested is not None else (it.quantity or 0))
            is_rejected = str(it.partner_situation or "").lower() == "item_rejeitado"
            entry = order_items_by_isbn.get(isbn)
            if not entry:
                order_items_by_isbn[isbn] = {
                    "isbn13": isbn,
                    "title": it.name,
                    "order_qty": 0 if is_rejected else qty_req,
                    "raw_order_qty": qty_req,
                    "partner_situation": it.partner_situation,
                    "available_qty": int(it.available_qty or 0),
                    "order_item_id": it.id,
                    "is_manual_added": bool(getattr(it, "is_manual_added", False)),
                }
            else:
                entry["order_qty"] += 0 if is_rejected else qty_req
                entry["raw_order_qty"] += qty_req
        return cnpj_clean, local_order, pedido_cliente, order_items_by_isbn

    # Caso ainda não recebido localmente (ou sem cnpj_hint): consulta detalhes direto na API Bookinfo
    try:
        async with get_bookinfo_client(company_id, db) as client:
            resp = await client.get(f"/pedido/{order_id}")
            if resp.status_code == 200:
                bk = resp.json()
                if not cnpj_clean:
                    cnpj_clean = _clean_numeric_code(bk.get("cnpjComprador"), pad_cnpj=True)
                if not pedido_cliente:
                    pedido_cliente = bk.get("pedidoCliente")
                for it in (bk.get("itens") or []):
                    isbn = _clean_numeric_code(it.get("isbn") or it.get("ean"), pad_cnpj=False)
                    if not isbn:
                        continue
                    qty_req = _parse_int_qty(it.get("quantidade"))
                    entry = order_items_by_isbn.get(isbn)
                    if not entry:
                        order_items_by_isbn[isbn] = {
                            "isbn13": isbn,
                            "title": it.get("titulo") or it.get("descricao"),
                            "order_qty": qty_req,
                            "raw_order_qty": qty_req,
                            "partner_situation": it.get("situacao"),
                            "available_qty": None,
                            "order_item_id": None,
                            "is_manual_added": False,
                        }
                    else:
                        entry["order_qty"] += qty_req
                        entry["raw_order_qty"] += qty_req
    except Exception:
        pass

    return cnpj_clean, local_order, pedido_cliente, order_items_by_isbn


@router.get("/confront/{order_id}")
async def confront_order_with_active_campaigns(
    order_id: str,
    cnpj: Optional[str] = Query(None, description="CNPJ do comprador já conhecido pela tela do pedido"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Confronta o pedido Bookinfo atual contra TODAS as campanhas EM_ANDAMENTO
    que contenham o CNPJ deste comprador, e informa se há outros pedidos pendentes
    para o mesmo CNPJ aguardando análise/confronto.
    """
    company_id = _require_seller_or_master(current_user)
    if not _is_campaigns_module_enabled(db, company_id):
        return {
            "module_enabled": False,
            "has_active_campaigns": False,
            "cnpj": _clean_numeric_code(cnpj, pad_cnpj=True),
            "order_id": str(order_id),
            "campaigns": [],
            "other_pending_orders": [],
        }
    cnpj_hint_clean = _clean_numeric_code(cnpj, pad_cnpj=True)

    # Caminho ultra-rápido: se já temos o CNPJ, checa primeiro no PostgreSQL se há alguma campanha ativa para ele
    if cnpj_hint_clean:
        active_camp_ids = [
            row[0]
            for row in db.query(BookinfoCampaign.id)
            .join(BookinfoCampaignItem, BookinfoCampaignItem.campaign_id == BookinfoCampaign.id)
            .filter(
                BookinfoCampaign.company_id == company_id,
                BookinfoCampaign.status == "EM_ANDAMENTO",
                BookinfoCampaignItem.cnpj == cnpj_hint_clean,
            )
            .distinct()
            .all()
        ]
        if not active_camp_ids:
            return {
                "has_active_campaigns": False,
                "cnpj": cnpj_hint_clean,
                "order_id": str(order_id),
                "campaigns": [],
                "other_pending_orders": [],
            }

    cnpj_clean, local_order, pedido_cliente, order_items_by_isbn = await _load_order_items_and_cnpj(
        db=db,
        company_id=company_id,
        order_id=str(order_id),
        cnpj_hint=cnpj_hint_clean or None,
    )

    if not cnpj_clean:
        return {
            "has_active_campaigns": False,
            "cnpj": "",
            "order_id": str(order_id),
            "campaigns": [],
            "other_pending_orders": [],
        }

    # Busca todas as campanhas EM_ANDAMENTO que contêm esse CNPJ
    active_campaigns = (
        db.query(BookinfoCampaign)
        .join(BookinfoCampaignItem, BookinfoCampaignItem.campaign_id == BookinfoCampaign.id)
        .filter(
            BookinfoCampaign.company_id == company_id,
            BookinfoCampaign.status == "EM_ANDAMENTO",
            BookinfoCampaignItem.cnpj == cnpj_clean,
        )
        .distinct()
        .order_by(BookinfoCampaign.created_at.desc())
        .all()
    )

    if not active_campaigns:
        return {
            "has_active_campaigns": False,
            "cnpj": cnpj_clean,
            "order_id": str(order_id),
            "campaigns": [],
            "other_pending_orders": [],
        }

    active_camp_ids = [c.id for c in active_campaigns]

    # Busca itens das campanhas ativas para este CNPJ e links já conciliados
    all_camp_items = (
        db.query(BookinfoCampaignItem)
        .filter(
            BookinfoCampaignItem.campaign_id.in_(active_camp_ids),
            BookinfoCampaignItem.cnpj == cnpj_clean,
        )
        .order_by(BookinfoCampaignItem.isbn13.asc())
        .all()
    )
    all_links = (
        db.query(BookinfoCampaignOrderLink)
        .filter(
            BookinfoCampaignOrderLink.campaign_id.in_(active_camp_ids),
            BookinfoCampaignOrderLink.cnpj == cnpj_clean,
        )
        .order_by(BookinfoCampaignOrderLink.reconciled_at.desc())
        .all()
    )

    items_by_camp: Dict[int, List[BookinfoCampaignItem]] = {}
    for it in all_camp_items:
        items_by_camp.setdefault(it.campaign_id, []).append(it)

    links_by_camp: Dict[int, List[BookinfoCampaignOrderLink]] = {}
    for lnk in all_links:
        links_by_camp.setdefault(lnk.campaign_id, []).append(lnk)

    # Busca outros pedidos pendentes para o mesmo CNPJ
    other_pending_orders = await _find_other_pending_bookinfo_orders(
        db=db,
        company_id=company_id,
        cnpj_clean=cnpj_clean,
        current_order_id=str(order_id),
        active_campaign_ids=active_camp_ids,
    )

    confrontations: List[Dict[str, Any]] = []
    for camp in active_campaigns:
        c_items = items_by_camp.get(camp.id, [])
        c_links = links_by_camp.get(camp.id, [])

        current_order_link = next((l for l in c_links if str(l.order_external_id) == str(order_id)), None)

        # Soma conciliada por OUTROS pedidos (excluindo o pedido aberto agora)
        other_rec_by_isbn: Dict[str, int] = {}
        for lnk in c_links:
            if str(lnk.order_external_id) == str(order_id):
                continue
            try:
                payload = json.loads(lnk.items_json or "{}")
            except Exception:
                payload = {}
            if isinstance(payload, dict):
                for k_isbn, v_qty in payload.items():
                    other_rec_by_isbn[str(k_isbn)] = other_rec_by_isbn.get(str(k_isbn), 0) + int(v_qty or 0)

        camp_isbns_seen = set()
        rows: List[Dict[str, Any]] = []
        counts = {
            "matched_exact": 0,
            "qty_divergent": 0,
            "missing_in_order": 0,
            "extra_in_order": 0,
            "already_reconciled_other": 0,
        }

        total_expected_units = 0
        total_reconciled_units = 0
        total_pending_units = 0

        for ci in c_items:
            camp_isbns_seen.add(ci.isbn13)
            exp_q = int(ci.expected_qty or 0)
            rec_total = int(ci.reconciled_qty or 0)
            other_rec = other_rec_by_isbn.get(ci.isbn13, 0)
            remaining_target = max(0, exp_q - other_rec)

            total_expected_units += exp_q
            total_reconciled_units += min(exp_q, rec_total)
            total_pending_units += max(0, exp_q - rec_total)

            ord_entry = order_items_by_isbn.get(ci.isbn13)
            ord_qty = int(ord_entry["order_qty"]) if ord_entry else 0

            if ord_entry is not None:
                if remaining_target == 0 and ord_qty > 0:
                    match_status = "JA_CONCILIADO_OUTRO_PEDIDO"
                    counts["already_reconciled_other"] += 1
                    diff = ord_qty
                elif ord_qty == remaining_target:
                    match_status = "CONFERE"
                    counts["matched_exact"] += 1
                    diff = 0
                else:
                    match_status = "DIVERGENCIA_QTD"
                    counts["qty_divergent"] += 1
                    diff = ord_qty - remaining_target
            else:
                if remaining_target <= 0:
                    match_status = "JA_CONCILIADO_OUTRO_PEDIDO"
                    counts["already_reconciled_other"] += 1
                    diff = 0
                else:
                    match_status = "FALTANDO_NO_PEDIDO"
                    counts["missing_in_order"] += 1
                    diff = -remaining_target

            rows.append(
                {
                    "isbn13": ci.isbn13,
                    "title": (ord_entry["title"] if ord_entry and ord_entry.get("title") else ci.title) or "Sem título na planilha",
                    "expected_qty": exp_q,
                    "reconciled_other_orders_qty": other_rec,
                    "target_remaining_qty": remaining_target,
                    "order_qty": ord_qty,
                    "diff": diff,
                    "match_status": match_status,
                    "order_item_id": ord_entry["order_item_id"] if ord_entry else None,
                    "partner_situation": ord_entry["partner_situation"] if ord_entry else None,
                    "available_qty": ord_entry["available_qty"] if ord_entry else None,
                }
            )

        # Itens presentes no pedido atual, mas NÃO previstos na planilha para este CNPJ
        for isbn, ord_entry in order_items_by_isbn.items():
            if isbn in camp_isbns_seen:
                continue
            counts["extra_in_order"] += 1
            rows.append(
                {
                    "isbn13": isbn,
                    "title": ord_entry.get("title") or "Item do pedido Bookinfo",
                    "expected_qty": 0,
                    "reconciled_other_orders_qty": 0,
                    "target_remaining_qty": 0,
                    "order_qty": int(ord_entry["order_qty"]),
                    "diff": int(ord_entry["order_qty"]),
                    "match_status": "EXTRA_NO_PEDIDO",
                    "order_item_id": ord_entry["order_item_id"],
                    "partner_situation": ord_entry["partner_situation"],
                    "available_qty": ord_entry["available_qty"],
                }
            )

        # Ordena por prioridade visual para conferência rápida:
        # 1. Faltando no pedido, 2. Divergência Qtd, 3. Extra no pedido, 4. Confere, 5. Já conciliado em outro pedido
        priority_map = {
            "FALTANDO_NO_PEDIDO": 0,
            "DIVERGENCIA_QTD": 1,
            "EXTRA_NO_PEDIDO": 2,
            "CONFERE": 3,
            "JA_CONCILIADO_OUTRO_PEDIDO": 4,
        }
        rows.sort(key=lambda r: (priority_map.get(r["match_status"], 9), r["isbn13"]))

        confrontations.append(
            {
                "campaign_id": camp.id,
                "campaign_name": camp.name,
                "filename": camp.filename,
                "status": camp.status,
                "created_at": camp.created_at.isoformat() if camp.created_at else None,
                "is_order_reconciled": current_order_link is not None,
                "order_reconciled_at": (
                    current_order_link.reconciled_at.isoformat()
                    if current_order_link and current_order_link.reconciled_at
                    else None
                ),
                "cnpj_total_expected_units": total_expected_units,
                "cnpj_total_reconciled_units": total_reconciled_units,
                "cnpj_total_pending_units": total_pending_units,
                "summary": counts,
                "reconciled_orders": [
                    {
                        "order_external_id": lnk.order_external_id,
                        "pedido_cliente": lnk.pedido_cliente,
                        "matched_isbns": lnk.matched_isbns,
                        "matched_units": lnk.matched_units,
                        "reconciled_at": lnk.reconciled_at.isoformat() if lnk.reconciled_at else None,
                    }
                    for lnk in c_links
                ],
                "items": rows,
            }
        )

    return {
        "has_active_campaigns": True,
        "cnpj": cnpj_clean,
        "order_id": str(order_id),
        "pedido_cliente": pedido_cliente,
        "campaigns": confrontations,
        "other_pending_orders": other_pending_orders,
    }


@router.post("/{campaign_id}/reconcile-order/{order_id}")
async def reconcile_order_in_campaign(
    campaign_id: int,
    order_id: str,
    cnpj: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Marca os itens deste pedido Bookinfo como conciliados na campanha (idempotente).
    """
    company_id = _require_seller_or_master(current_user)
    _require_campaigns_module(db, company_id)
    campaign = (
        db.query(BookinfoCampaign)
        .filter(BookinfoCampaign.id == campaign_id, BookinfoCampaign.company_id == company_id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="Campanha não encontrada.")

    cnpj_clean, local_order, pedido_cliente, order_items_by_isbn = await _load_order_items_and_cnpj(
        db=db,
        company_id=company_id,
        order_id=str(order_id),
        cnpj_hint=cnpj,
    )
    if not cnpj_clean:
        raise HTTPException(status_code=400, detail="Não foi possível identificar o CNPJ deste pedido.")

    camp_items = (
        db.query(BookinfoCampaignItem)
        .filter(
            BookinfoCampaignItem.campaign_id == campaign.id,
            BookinfoCampaignItem.cnpj == cnpj_clean,
        )
        .all()
    )
    if not camp_items:
        raise HTTPException(status_code=404, detail="Este CNPJ não possui itens nesta campanha.")

    camp_isbns = {ci.isbn13 for ci in camp_items}
    matched_dict: Dict[str, int] = {}
    for isbn, ord_entry in order_items_by_isbn.items():
        if isbn in camp_isbns and int(ord_entry["order_qty"] or 0) > 0:
            matched_dict[isbn] = int(ord_entry["order_qty"])

    link = (
        db.query(BookinfoCampaignOrderLink)
        .filter(
            BookinfoCampaignOrderLink.campaign_id == campaign.id,
            BookinfoCampaignOrderLink.order_external_id == str(order_id),
        )
        .first()
    )
    if not link:
        link = BookinfoCampaignOrderLink(
            campaign_id=campaign.id,
            company_id=company_id,
            cnpj=cnpj_clean,
            order_external_id=str(order_id),
        )
        db.add(link)

    link.order_id = local_order.id if local_order else None
    link.pedido_cliente = pedido_cliente
    link.matched_isbns = len(matched_dict)
    link.matched_units = sum(matched_dict.values())
    link.items_json = json.dumps(matched_dict)
    link.reconciled_by_user_id = current_user.id
    link.reconciled_at = datetime.utcnow()
    db.flush()

    _recompute_campaign_cnpj_progress(db, campaign.id, cnpj_clean)
    db.commit()

    return {
        "message": f"Pedido #{order_id} conciliado na campanha '{campaign.name}' ({link.matched_isbns} ISBN(s), {link.matched_units} un.).",
        "matched_isbns": link.matched_isbns,
        "matched_units": link.matched_units,
    }


@router.delete("/{campaign_id}/reconcile-order/{order_id}")
def undo_reconcile_order_in_campaign(
    campaign_id: int,
    order_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Desfaz a conciliação de um pedido na campanha e recalcula os saldos pendentes com precisão.
    """
    company_id = _require_seller_or_master(current_user)
    _require_campaigns_module(db, company_id)
    link = (
        db.query(BookinfoCampaignOrderLink)
        .filter(
            BookinfoCampaignOrderLink.campaign_id == campaign_id,
            BookinfoCampaignOrderLink.company_id == company_id,
            BookinfoCampaignOrderLink.order_external_id == str(order_id),
        )
        .first()
    )
    if not link:
        raise HTTPException(status_code=404, detail="Conciliação deste pedido não encontrada nesta campanha.")

    cnpj_clean = link.cnpj
    db.delete(link)
    db.flush()
    _recompute_campaign_cnpj_progress(db, campaign_id, cnpj_clean)
    db.commit()

    return {"message": f"Conciliação do pedido #{order_id} desfeita com sucesso."}
