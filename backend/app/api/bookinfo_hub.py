from fastapi import APIRouter, Depends, HTTPException, Query, Body
from sqlalchemy.orm import Session
from typing import Optional, List, Dict, Any
import asyncio
import math
import time
import httpx
from datetime import datetime
from pydantic import BaseModel

from app.db.session import get_db
from app.core.dependencies import get_current_user
from app.models.user import User, UserRole
from app.models.company_settings import CompanySettings

from app.models.order import Order, OrderItem
from app.models.customer import Customer
from app.models.company import Company
from app.models.order_log import OrderLog
from app.integrators.horus_products import HorusProducts
from app.integrators.horus_clients import HorusClients
from app.core.security import get_password_hash
from app.core.commercial_supervisor import (
    has_commercial_supervisor_password,
    verify_commercial_supervisor_password,
)

# Garante que todos os modelos referenciados por Company estejam carregados
# (evita SQLAlchemy InvalidRequestError ao resolver relationships como User, PrintPoint, SysEmailTemplate)
import app.models.print_point
import app.models.user        # Company.users -> User
try:
    import app.models.email_template  # Company.email_templates -> SysEmailTemplate
except ImportError:
    pass



router = APIRouter(prefix="/bookinfo", tags=["bookinfo"])

def get_bookinfo_client(company_id: int, db: Session):
    # Fetch integration configs configured in SystemIntegrators
    from app.models.integrator import Integrator
    import json
    
    config = db.query(Integrator).filter(
        Integrator.company_id == company_id,
        Integrator.platform == "BOOKINFO",
        Integrator.active == True
    ).first()
    
    if not config or not config.credentials:
        raise HTTPException(status_code=400, detail="Integração Bookinfo não configurada para essa empresa.")
        
    try:
        creds = json.loads(config.credentials) if isinstance(config.credentials, str) else config.credentials
    except Exception:
        creds = {}
        
    env = creds.get("Ambiente", "PROD")
    token = creds.get("Token", "")
    
    base_url = "https://bookhub-api.bookinfo.com.br" if env == "PROD" else "https://bookhub-api-hml.bookinfo.com.br"
    
    if not token:
        raise HTTPException(status_code=400, detail="Token Bookinfo ausente nas configurações.")
        
    return httpx.AsyncClient(
        base_url=base_url, 
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        timeout=15.0,
        verify=False
    )

class BookinfoSyncToggleRequest(BaseModel):
    bookinfo_sync_enabled: bool

@router.put("/companies/{company_id}/sync-toggle")
def toggle_bookinfo_sync(
    company_id: int,
    body: BookinfoSyncToggleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Ativa ou desativa a sincronização automática de vendas (Bookinfo -> Horus -> Faturamento) para o seller.
    Acesso restrito ao MASTER (ou ao próprio SELLER da empresa).
    """
    if current_user.type != UserRole.MASTER and current_user.company_id != company_id:
        raise HTTPException(status_code=403, detail="Acesso não autorizado para alterar este seller.")

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    if not settings:
        settings = CompanySettings(company_id=company_id)
        db.add(settings)

    settings.bookinfo_sync_enabled = body.bookinfo_sync_enabled
    db.commit()
    db.refresh(settings)

    return {
        "company_id": company_id,
        "bookinfo_sync_enabled": settings.bookinfo_sync_enabled,
        "message": f"Sincronização automática {'ativada' if settings.bookinfo_sync_enabled else 'desativada'} com sucesso."
    }

@router.get("/logs")
async def get_background_logs(
    limit: int = 150,
    company_id: Optional[int] = Query(None, description="Filtrar logs por seller/empresa"),
    job_filter: Optional[str] = Query(None, description="Filtrar por tipo de job (ex: Job 3, Job 4, etc.)"),
    current_user: User = Depends(get_current_user)
):
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    # Se for seller, restringe forçadamente à própria empresa
    if current_user.type == UserRole.SELLER:
        company_id = current_user.company_id

    import os
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    log_file = os.path.join(base_dir, "jobs.log")
    backend_log = os.path.join(base_dir, "backend.log")
    
    lines = []
    # Lê jobs.log
    if os.path.exists(log_file):
        try:
            with open(log_file, "r", encoding="utf-8", errors="ignore") as f:
                lines.extend(f.readlines())
        except Exception as e:
            lines.append(f"Erro ao ler jobs.log: {str(e)}\n")

    # Lê backend.log recente se existir
    if os.path.exists(backend_log):
        try:
            with open(backend_log, "r", encoding="utf-8", errors="ignore") as f:
                # pega ultimas 200 linhas de backend.log que mencionem Job ou Bookinfo ou Horus
                b_lines = [
                    l for l in f.readlines()[-300:]
                    if any(term in l for term in ["[Job 3]", "[Job 4]", "Bookinfo", "Horus", "sync_horus", "send_nfe"])
                ]
                lines.extend(b_lines)
        except Exception:
            pass

    if not lines:
        return {"logs": ["Nenhum log encontrado. Os jobs ainda não rodaram."]}

    # Filtra por company_id se fornecido
    filtered = []
    cid_str = f"empresa {company_id}" if company_id else None
    cid_str_alt = f"company_id={company_id}" if company_id else None
    cid_bracket = f"[{company_id}]" if company_id else None

    for line in lines:
        line_clean = line.strip()
        if not line_clean:
            continue
            
        if company_id:
            # Mantém se a linha referenciar o seller ou se for uma mensagem geral de ciclo
            is_company_match = (
                (cid_str and cid_str in line_clean) or 
                (cid_str_alt and cid_str_alt in line_clean) or 
                (cid_bracket and cid_bracket in line_clean) or
                f"empresa={company_id}" in line_clean
            )
            if not is_company_match:
                continue

        if job_filter and job_filter.lower() not in line_clean.lower():
            continue

        filtered.append(line_clean)

    # Retorna as últimas N linhas filtradas
    result_lines = filtered[-limit:] if filtered else [f"Nenhum log registrado para os filtros selecionados (Empresa: {company_id or 'Todas'})."]
    return {"logs": result_lines}

# Cache curto em memória para varredura paginada da API Bookinfo (busca por CNPJ + status)
# Limitado a 4 chaves e TTL de 45s para manter baixo consumo de RAM no servidor.
_BOOKINFO_ORDERS_SCAN_CACHE: Dict[tuple, Dict[str, Any]] = {}
_BOOKINFO_ORDERS_SCAN_TTL_SECONDS = 45.0
_BOOKINFO_ORDERS_SCAN_MAX_KEYS = 4
_BOOKINFO_ORDERS_SCAN_MAX_PAGES = 15  # até 1.500 pedidos por status (15 x 100)


def _prune_bookinfo_scan_cache(now_ts: float) -> None:
    expired = [
        k for k, v in _BOOKINFO_ORDERS_SCAN_CACHE.items()
        if (now_ts - float(v.get("ts") or 0)) > _BOOKINFO_ORDERS_SCAN_TTL_SECONDS
    ]
    for k in expired:
        _BOOKINFO_ORDERS_SCAN_CACHE.pop(k, None)
    while len(_BOOKINFO_ORDERS_SCAN_CACHE) > _BOOKINFO_ORDERS_SCAN_MAX_KEYS:
        oldest_key = min(
            _BOOKINFO_ORDERS_SCAN_CACHE.keys(),
            key=lambda k: float(_BOOKINFO_ORDERS_SCAN_CACHE[k].get("ts") or 0),
        )
        _BOOKINFO_ORDERS_SCAN_CACHE.pop(oldest_key, None)


def _parse_bookinfo_dt(date_str: Any) -> float:
    """Converte dataCriacao da Bookinfo ('DD/MM/YYYY HH:MM' ou ISO) em timestamp para ordenação."""
    if not date_str:
        return 0.0
    s = str(date_str).strip()
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).timestamp()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


@router.get("/orders")
async def get_orders(
    pagina: int = 0,
    tamanho: int = 50,
    status: Optional[str] = None,
    cnpj: Optional[str] = None,
    pedido_cliente: Optional[str] = None,
    order_dir: str = "desc",
    refresh: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Lista pedidos na Bookinfo e verifica se os CNPJs existem na base de clientes Horus (B2B local).
    Suporta consulta direta na API Bookinfo por:
    - `pedido_cliente`: filtro nativo da API Bookinfo (`GET /pedido?pedido_cliente=...&status=...`)
    - `cnpj`: varredura paginada em paralelo (`tamanho=100`, respeitando o filtro `status`)
      diretamente na API Bookinfo, superando o limite de 100 itens por página.
    - `order_dir`: `"desc"` (mais recentes primeiro, padrão Bookinfo) ou `"asc"` (mais antigos primeiro).
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    safe_tamanho = max(1, min(int(tamanho or 50), 100))
    safe_pagina = max(0, int(pagina or 0))
    status_clean = status.strip().upper() if status and status.strip().upper() != "ALL" else None
    cnpj_digits = "".join(filter(str.isdigit, str(cnpj or "")))
    pedido_cli_clean = (pedido_cliente or "").strip()
    sort_dir = "asc" if str(order_dir or "desc").strip().lower() == "asc" else "desc"

    async with get_bookinfo_client(current_user.company_id, db) as client:
        try:
            if pedido_cli_clean:
                # 1. Busca direta nativa na API Bookinfo por pedido_cliente (+ status opcional)
                params = {"pagina": 0, "tamanho": 100, "pedido_cliente": pedido_cli_clean}
                if status_clean:
                    params["status"] = status_clean
                response = await client.get("/pedido", params=params)
                response.raise_for_status()
                raw_data = response.json()
                raw_orders = raw_data.get("itens", []) or []
                if cnpj_digits:
                    raw_orders = [
                        o for o in raw_orders
                        if cnpj_digits in "".join(filter(str.isdigit, str(o.get("cnpjComprador") or "")))
                    ]
                raw_orders.sort(
                    key=lambda o: _parse_bookinfo_dt(o.get("dataCriacao")),
                    reverse=(sort_dir == "desc"),
                )
                total_matched = len(raw_orders)
                start_idx = safe_pagina * safe_tamanho
                orders = [dict(o) for o in raw_orders[start_idx : start_idx + safe_tamanho]]
                data = {
                    "itens": orders,
                    "total": total_matched,
                    "pagina": safe_pagina,
                    "tamanho": safe_tamanho,
                    "order_dir": sort_dir,
                    "search_mode": "api_pedido_cliente",
                    "api_total_scanned": len(raw_data.get("itens", []) or []),
                    "api_total_available": int(raw_data.get("total") or raw_data.get("totalElementos") or total_matched),
                    "api_truncated": False,
                }
            elif cnpj_digits or sort_dir == "asc":
                # 2. Varredura paginada paralela na API Bookinfo (usada para filtro por CNPJ ou ordenação global ASC)
                now_ts = time.monotonic()
                _prune_bookinfo_scan_cache(now_ts)
                cache_key = (current_user.company_id, status_clean or "ALL")
                cached_entry = None if refresh else _BOOKINFO_ORDERS_SCAN_CACHE.get(cache_key)

                if cached_entry and (now_ts - float(cached_entry.get("ts") or 0)) <= _BOOKINFO_ORDERS_SCAN_TTL_SECONDS:
                    scanned_all = cached_entry["itens"]
                    api_total_available = cached_entry["api_total_available"]
                    api_truncated = cached_entry["api_truncated"]
                else:
                    base_params: Dict[str, Any] = {"pagina": 0, "tamanho": 100}
                    if status_clean:
                        base_params["status"] = status_clean

                    resp0 = await client.get("/pedido", params=base_params)
                    resp0.raise_for_status()
                    d0 = resp0.json()
                    page0_items = d0.get("itens", []) or []
                    api_total_available = int(d0.get("total") or d0.get("totalElementos") or len(page0_items))
                    total_pages_needed = max(1, math.ceil(api_total_available / 100)) if api_total_available > 0 else 1
                    pages_to_scan = min(total_pages_needed, _BOOKINFO_ORDERS_SCAN_MAX_PAGES)
                    api_truncated = total_pages_needed > _BOOKINFO_ORDERS_SCAN_MAX_PAGES

                    scanned_pages: List[List[Dict[str, Any]]] = [page0_items]
                    if pages_to_scan > 1:
                        sem = asyncio.Semaphore(4)

                        async def _fetch_page(pg_idx: int) -> List[Dict[str, Any]]:
                            async with sem:
                                p_params = {"pagina": pg_idx, "tamanho": 100}
                                if status_clean:
                                    p_params["status"] = status_clean
                                r_pg = await client.get("/pedido", params=p_params)
                                r_pg.raise_for_status()
                                return r_pg.json().get("itens", []) or []

                        extra_results = await asyncio.gather(
                            *[_fetch_page(pg) for pg in range(1, pages_to_scan)],
                            return_exceptions=True,
                        )
                        for res_pg in extra_results:
                            if isinstance(res_pg, list):
                                scanned_pages.append(res_pg)

                    # Deduplica preservando ordem original da Bookinfo
                    seen_ids = set()
                    scanned_all = []
                    for pg_list in scanned_pages:
                        for o in pg_list:
                            oid = str(o.get("id") or "")
                            if oid and oid in seen_ids:
                                continue
                            if oid:
                                seen_ids.add(oid)
                            scanned_all.append(o)

                    _BOOKINFO_ORDERS_SCAN_CACHE[cache_key] = {
                        "ts": time.monotonic(),
                        "itens": scanned_all,
                        "api_total_available": api_total_available,
                        "api_truncated": api_truncated,
                    }
                    _prune_bookinfo_scan_cache(time.monotonic())

                if cnpj_digits:
                    matched_all = [
                        o for o in scanned_all
                        if cnpj_digits in "".join(filter(str.isdigit, str(o.get("cnpjComprador") or "")))
                    ]
                else:
                    matched_all = list(scanned_all)

                matched_all.sort(
                    key=lambda o: _parse_bookinfo_dt(o.get("dataCriacao")),
                    reverse=(sort_dir == "desc"),
                )
                total_matched = len(matched_all)
                start_idx = safe_pagina * safe_tamanho
                orders = [dict(o) for o in matched_all[start_idx : start_idx + safe_tamanho]]
                data = {
                    "itens": orders,
                    "total": total_matched,
                    "pagina": safe_pagina,
                    "tamanho": safe_tamanho,
                    "order_dir": sort_dir,
                    "search_mode": "api_cnpj" if cnpj_digits else "default_asc",
                    "api_total_scanned": len(scanned_all),
                    "api_total_available": api_total_available,
                    "api_truncated": api_truncated,
                }
            else:
                # 3. Listagem paginada padrão DESC (1 requisição direta à Bookinfo)
                params = {"pagina": safe_pagina, "tamanho": safe_tamanho}
                if status_clean:
                    params["status"] = status_clean
                response = await client.get("/pedido", params=params)
                response.raise_for_status()
                data = response.json()
                orders = data.get("itens", []) or []
                data["total"] = int(data.get("total") or data.get("totalElementos") or len(orders))
                data["order_dir"] = "desc"
                data["search_mode"] = "default"
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 401:
                raise HTTPException(
                    status_code=401,
                    detail="Token da Bookinfo expirado ou inválido. Acesse Configurações > Bookinfo para atualizar o token de integração."
                )
            raise HTTPException(status_code=502, detail=f"Erro ao consultar Bookinfo ({e.response.status_code}): {e.response.text}")
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Erro ao consultar Bookinfo: {str(e)}")
        
        # Collect CNPJs and external IDs
        cnpjs_in_orders = set()
        order_external_ids = []
        for order in orders:
            if order.get("cnpjComprador"):
                cnpjs_in_orders.add("".join(filter(str.isdigit, str(order.get("cnpjComprador")))))
            if order.get("id"):
                order_external_ids.append(str(order.get("id")))
                
        # Batch fetch real Customer profiles (to satisfy ord_order foreign key)
        mapped_customers = {}
        if cnpjs_in_orders:
            db_customers = db.query(Customer).filter(
                Customer.company_id == current_user.company_id,
                Customer.document.in_(cnpjs_in_orders)
            ).all()
            mapped_customers = {c.document: c.id for c in db_customers if c.document}
            
        # Batch fetch local orders
        mapped_local_orders = {}
        if order_external_ids:
            db_local_orders = db.query(Order).filter(
                Order.company_id == current_user.company_id,
                Order.origin == "bookinfo",
                Order.external_id.in_(order_external_ids)
            ).all()
            mapped_local_orders = {str(o.external_id): o for o in db_local_orders}

        # Validate CNPJs and enrich orders with Horus & local status
        for order in orders:
            order_bk_id = str(order.get("id") or "")
            cnpj = order.get("cnpjComprador")
            if cnpj:
                cnpj_clean = "".join(filter(str.isdigit, str(cnpj)))
                c_id = mapped_customers.get(cnpj_clean)
                order["enable"] = bool(c_id)
                order["idCustomer"] = c_id
            else:
                order["enable"] = False
                
            # Add ui badge logic equivalent to PHP badgeStatus
            s = order.get("status", "")
            if s == "RECEBIDO":
                order["badge"] = {"slug": "emerald", "label": "Recebido"}
            elif s == "PROCESSADO":
                order["badge"] = {"slug": "blue", "label": "Processado"}
            elif s == "RECUSADO":
                order["badge"] = {"slug": "rose", "label": "Recusado"}
            elif s == "AGUARDANDO_PROCESSAMENTO":
                order["badge"] = {"slug": "amber", "label": "Aguardando"}
            elif s == "FATURADO":
                order["badge"] = {"slug": "indigo", "label": "Faturado"}
            elif s == "CONCLUIDO":
                order["badge"] = {"slug": "slate", "label": "Concluído"}
            else:
                order["badge"] = {"slug": "slate", "label": s.replace("_", " ").title()}
                
            # Local order matching & enrichment
            local_order = mapped_local_orders.get(order_bk_id)

            # If order is already processed/received and customer exists, ensure it's mirrored locally
            if not local_order and order["enable"] and s in ["RECEBIDO", "PROCESSADO", "FATURADO", "CONCLUIDO"]:
                try:
                    local_order = __upsert_bookinfo_order_local(db, current_user.company_id, order["idCustomer"], order)
                    if local_order:
                        mapped_local_orders[order_bk_id] = local_order
                except Exception as e:
                    print(f"Warning: failed to auto-sync processed order {order.get('id')}: {e}")
                
            if local_order:
                horus_num = (local_order.horus_pedido_venda or "").strip()
                if not horus_num:
                    bk_erp = str(order.get("numeroPedidoERP") or order.get("nroPedido") or "").strip()
                    if bk_erp and bk_erp.lower() != "pendente":
                        horus_num = bk_erp
                        local_order.horus_pedido_venda = horus_num
                        db.commit()

                # Se tem pedido no Hórus, marca como validado no ERP
                if horus_num and not local_order.validated_items_erp:
                    local_order.validated_items_erp = True
                    db.commit()

                order["horus_pedido_venda"] = horus_num or None
                order["numeroPedidoERP"] = horus_num or order.get("numeroPedidoERP") or order.get("nroPedido") or None
                order["local_order_id"] = local_order.id
                order["local_status"] = local_order.status
                order["validated_items_erp"] = local_order.validated_items_erp
                order["validated_items_partner"] = local_order.validated_items_partner
                order["customer_order_ref"] = local_order.customer_order_ref or order.get("pedidoCliente")
                order["invoice_number"] = local_order.invoice_number
                order["bookinfo_nfe_sent"] = local_order.bookinfo_nfe_sent
            else:
                bk_erp = str(order.get("numeroPedidoERP") or order.get("nroPedido") or "").strip()
                final_erp = bk_erp if bk_erp and bk_erp.lower() != "pendente" else None
                order["horus_pedido_venda"] = final_erp
                order["numeroPedidoERP"] = final_erp
                order["local_order_id"] = None
                order["local_status"] = None
                order["validated_items_erp"] = False
                order["validated_items_partner"] = False
                order["customer_order_ref"] = order.get("pedidoCliente")
                order["invoice_number"] = None
                order["bookinfo_nfe_sent"] = False

        data["itens"] = orders
        return data

def __upsert_bookinfo_order_local(db: Session, company_id: int, customer_id: int, bookinfo_order: dict) -> Order:
    order_id = str(bookinfo_order["id"])
    existing_order = db.query(Order).filter(
        Order.company_id == company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo"
    ).first()
    
    status_mapped = bookinfo_order.get("status", "RECEBIDO")
    nro_erp = str(bookinfo_order.get("numeroPedidoERP") or bookinfo_order.get("nroPedido") or "").strip()
    if nro_erp.lower() == "pendente":
        nro_erp = ""
    ref_cliente = str(
        bookinfo_order.get("pedidoCliente") or 
        bookinfo_order.get("numero") or 
        bookinfo_order.get("idReference") or 
        bookinfo_order.get("referencia") or 
        ""
    ).strip()
    
    items_payload = bookinfo_order.get("itens", []) or []

    if existing_order:
        updated = False
        # Não rebaixa status internos como ANALISADO ou SENT_TO_HORUS se a Bookinfo ainda está RECEBIDO/NOVO
        if existing_order.status in ["ANALISADO", "SENT_TO_HORUS"] and status_mapped in ["RECEBIDO", "AGUARDANDO_PROCESSAMENTO", "NOVO"]:
            pass
        elif existing_order.status != status_mapped:
            existing_order.status = status_mapped
            updated = True
        if nro_erp and existing_order.horus_pedido_venda != nro_erp:
            existing_order.horus_pedido_venda = nro_erp
            updated = True
        if ref_cliente:
            if not existing_order.customer_order_ref or existing_order.customer_order_ref != ref_cliente:
                existing_order.customer_order_ref = ref_cliente
                updated = True
            if not existing_order.partner_reference or existing_order.partner_reference != ref_cliente:
                existing_order.partner_reference = ref_cliente
                updated = True
        # Backfill seguro caso o pedido tenha sido criado antes sem itens (ex.: falha anterior no 1º clique)
        if items_payload and not (existing_order.items or []):
            for dt_item in items_payload:
                qty = int(dt_item.get("quantidade") or 1)
                gross = float(dt_item.get("precoCapa") or dt_item.get("precoEfetivo") or 0.0)
                disc_prop = float(dt_item.get("descontoProposto") or 0.0)
                unit = float(dt_item.get("precoVenda") or dt_item.get("valorOriginal") or (round(gross * (1.0 - disc_prop / 100.0), 2) if gross > 0 else 0.0))
                isbn = str(dt_item.get("isbn13") or "").strip()
                t_name = dt_item.get("titulo") or dt_item.get("nome") or (f"ISBN {isbn}" if isbn else "Item Bookinfo")
                sit_detail = (dt_item.get("observacao") or dt_item.get("SITUACAO_ITEM") or "").strip() or None
                db.add(
                    OrderItem(
                        order_id=existing_order.id,
                        ean_isbn=isbn,
                        name=t_name,
                        quantity=qty,
                        quantity_requested=qty,
                        price_gross=gross,
                        partner_discount=disc_prop,
                        unit_price=unit,
                        total_price=round(qty * unit, 2),
                        situation_detail=sit_detail,
                        partner_item_id=str(dt_item.get("id") or "") or None,
                    )
                )
            updated = True
        if updated:
            db.commit()
        return existing_order

    total_price = 0.0
    for dt_item in items_payload:
        qty = int(dt_item.get("quantidade") or 1)
        gross = float(dt_item.get("precoCapa") or dt_item.get("precoEfetivo") or 0.0)
        disc_prop = float(dt_item.get("descontoProposto") or 0.0)
        unit = float(dt_item.get("precoVenda") or dt_item.get("valorOriginal") or (round(gross * (1.0 - disc_prop / 100.0), 2) if gross > 0 else 0.0))
        total_price += (qty * unit)

    new_order = Order(
        company_id=company_id,
        customer_id=customer_id,
        status=status_mapped,
        type_order="C" if bookinfo_order.get("compraConsignacao") == "S" else "V",
        origin="bookinfo",
        horus_pedido_venda=nro_erp or None,
        external_id=order_id,
        customer_order_ref=ref_cliente or None,
        partner_reference=ref_cliente or None,
        subtotal=round(total_price, 2),
        discount=0.0,
        total=round(total_price, 2),
    )
    db.add(new_order)
    db.flush()  # Obtém new_order.id sem commit prematuro — garante atomicidade pedido + itens!

    for dt_item in items_payload:
        qty = int(dt_item.get("quantidade") or 1)
        gross = float(dt_item.get("precoCapa") or dt_item.get("precoEfetivo") or 0.0)
        disc_prop = float(dt_item.get("descontoProposto") or 0.0)
        unit = float(dt_item.get("precoVenda") or dt_item.get("valorOriginal") or (round(gross * (1.0 - disc_prop / 100.0), 2) if gross > 0 else 0.0))
        isbn = str(dt_item.get("isbn13") or "").strip()
        t_name = dt_item.get("titulo") or dt_item.get("nome") or (f"ISBN {isbn}" if isbn else "Item Bookinfo")
        sit_detail = (dt_item.get("observacao") or dt_item.get("SITUACAO_ITEM") or "").strip() or None

        oi = OrderItem(
            order_id=new_order.id,
            ean_isbn=isbn,
            name=t_name,
            quantity=qty,
            quantity_requested=qty,
            price_gross=gross,
            partner_discount=disc_prop,
            unit_price=unit,
            total_price=round(qty * unit, 2),
            situation_detail=sit_detail,
            partner_item_id=str(dt_item.get("id") or "") or None,
        )
        db.add(oi)

    db.commit()
    db.refresh(new_order)
    return new_order
    return new_order


_CONSIGN_SUMMARY_CACHE: Dict[tuple, tuple] = {}
_CONSIGN_SUMMARY_TTL_SECONDS = 180.0


async def _get_customer_financial_summary(
    db: Session,
    company_id: int,
    customer: Any,
    settings: Optional[Any],
    company: Optional[Any] = None,
) -> dict:
    if not customer:
        return {}
    consign_items = 0
    consign_val = 0.0
    cache_key = (int(company_id), int(getattr(customer, "id", 0) or 0))
    now_ts = time.monotonic()
    cached = _CONSIGN_SUMMARY_CACHE.get(cache_key)
    if cached and (now_ts - cached[0]) < _CONSIGN_SUMMARY_TTL_SECONDS:
        consign_items, consign_val = cached[1], cached[2]
    else:
        try:
            from app.integrators.horus_clients import HorusClients
            comp_obj = company or db.query(Company).filter(Company.id == company_id).first()
            id_guid = getattr(customer, "id_guid", None) or (getattr(settings, "horus_default_b2b_guid", None) if settings else "")
            if id_guid and comp_obj and comp_obj.document and customer.document:
                h_client = HorusClients(db, company_id)
                try:
                    res_consign = await asyncio.wait_for(
                        h_client.get_consignment_summary(
                            cnpj_destino=comp_obj.document,
                            cnpj_cliente=customer.document,
                            id_guid=id_guid,
                            limit=50
                        ),
                        timeout=4.0,
                    )
                finally:
                    await h_client.close()
                if isinstance(res_consign, list):
                    for ctr in res_consign:
                        if isinstance(ctr, dict) and not ctr.get("Falha"):
                            consign_items += int(ctr.get("SALDO_ITENS", 0) or 0)
                            val_str = str(ctr.get("VLR_TOTAL_LIQUIDO", 0) or 0).replace(",", ".")
                            try:
                                consign_val += float(val_str)
                            except Exception:
                                pass
                elif isinstance(res_consign, dict) and not res_consign.get("Falha"):
                    consign_items = int(res_consign.get("SALDO_ITENS", 0) or 0)
                    val_str = str(res_consign.get("VLR_TOTAL_LIQUIDO", 0) or 0).replace(",", ".")
                    try:
                        consign_val = float(val_str)
                    except Exception:
                        pass
                _CONSIGN_SUMMARY_CACHE[cache_key] = (now_ts, consign_items, consign_val)
        except Exception as e:
            print(f"[_get_customer_financial_summary] Aviso/timeout ao consultar saldo consignado: {e}")

    credit_limit = float(getattr(customer, "credit_limit", 0.0) or 0.0)
    open_debts = float(getattr(customer, "open_debts", 0.0) or 0.0)

    return {
        "id": getattr(customer, "id", None),
        "name": getattr(customer, "name", None) or getattr(customer, "corporate_name", None),
        "document": getattr(customer, "document", None),
        "credit_limit": credit_limit,
        "open_debts": open_debts,
        "available_credit": max(0.0, credit_limit - open_debts),
        "consignment_status": getattr(customer, "consignment_status", "INACTIVE"),
        "consignment_balance_items": consign_items,
        "consignment_balance_value": round(consign_val, 2),
        "commercial_notes": getattr(customer, "commercial_notes", None) or getattr(customer, "notes_message", None),
        "last_settlement_date": getattr(customer, "last_settlement_date", None).isoformat() if getattr(customer, "last_settlement_date", None) else None
    }


@router.get("/orders/{order_id}")
async def get_order_detail(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    # 1. Carrega registros locais no PostgreSQL (~2ms) ANTES das chamadas externas para paralelizar tudo
    local_order = db.query(Order).filter(
        Order.external_id == order_id,
        Order.company_id == current_user.company_id,
        Order.origin == "bookinfo"
    ).first()

    target_company_id = local_order.company_id if local_order else current_user.company_id
    company = db.query(Company).filter(Company.id == target_company_id).first()
    cmp_settings = db.query(CompanySettings).filter(CompanySettings.company_id == target_company_id).first()
    customer = db.query(Customer).filter(Customer.id == local_order.customer_id).first() if local_order else None

    async with get_bookinfo_client(current_user.company_id, db) as client:
        try:
            # 2. Executa Bookinfo + status Horus + resumo consignado em PARALELO (reduz latência de ~15s para ~1-2s)
            async def _fetch_bookinfo_order():
                resp = await client.get(f"/pedido/{order_id}")
                resp.raise_for_status()
                return resp.json()

            async def _fetch_horus_status_order():
                if not local_order or not local_order.horus_pedido_venda:
                    return None
                from app.integrators.horus_orders import HorusOrders
                horus_client = HorusOrders(db, current_user.company_id)
                try:
                    cnpj_dest = (company.document if company and company.document else None) or (cmp_settings.horus_branch if cmp_settings else None)
                    return await asyncio.wait_for(
                        horus_client.get_order(
                            id_doc=customer.document if customer else None,
                            id_guid=customer.id_guid if customer else None,
                            cnpj_destino=cnpj_dest,
                            cod_pedido_origem=None,
                            cod_ped_venda=local_order.horus_pedido_venda,
                            ignore_customer_context=True,
                            include_invoice=not bool(local_order.invoice_xml),
                        ),
                        timeout=8.0,
                    )
                except Exception as e:
                    print(f"[get_order_detail] Aviso/timeout ao consultar status Horus #{local_order.horus_pedido_venda}: {e}")
                    return None
                finally:
                    await horus_client.close()

            async def _fetch_fin_summary():
                if not customer:
                    return {}
                return await _get_customer_financial_summary(db, current_user.company_id, customer, cmp_settings, company=company)

            bookinfo_data, h_order, customer_data = await asyncio.gather(
                _fetch_bookinfo_order(),
                _fetch_horus_status_order(),
                _fetch_fin_summary(),
            )

            company_data = {
                "name": company.name,
                "document": company.document
            } if company else {}
            order_internal = {}
            timeline = []

            if local_order:
                ref_cli = str(
                    bookinfo_data.get("pedidoCliente") or
                    bookinfo_data.get("numero") or
                    bookinfo_data.get("idReference") or
                    bookinfo_data.get("referencia") or
                    ""
                ).strip()
                if ref_cli and (not local_order.customer_order_ref or not local_order.partner_reference):
                    local_order.customer_order_ref = ref_cli
                    local_order.partner_reference = ref_cli
                    db.commit()

                # Sincroniza automaticamente alterações de situação/quantidade vindas da Bookinfo
                # (ex.: itens rejeitados via API ou diretamente no portal Bookinfo)
                # Só sincroniza quando o pedido NÃO está em rascunho de reavaliação local não submetida.
                bk_status_upper = str(bookinfo_data.get("status") or "").strip().upper()
                bk_items_raw = bookinfo_data.get("itens") or []
                can_sync_from_bookinfo = (
                    local_order.validated_items_partner is not False
                    or bk_status_upper in ("RECUSADO", "CANCELADO", "FATURADO", "CONCLUIDO")
                )

                all_local_items = db.query(OrderItem).filter(
                    OrderItem.order_id == local_order.id
                ).all()

                if can_sync_from_bookinfo and isinstance(bk_items_raw, list) and len(bk_items_raw) > 0:
                    bk_by_isbn = {}
                    bk_statuses_seen = []
                    for bi in bk_items_raw:
                        b_isbn = str(bi.get("isbn13") or "").strip()
                        b_stat = str(bi.get("status") or "").strip().lower()
                        if b_isbn:
                            bk_by_isbn[b_isbn] = bi
                        if b_stat:
                            bk_statuses_seen.append(b_stat)

                    dirty_sync = False
                    synced_total = 0.0
                    has_synced_qty_change = False

                    for it in all_local_items:
                        it_isbn = str(it.ean_isbn or "").strip()
                        bi = bk_by_isbn.get(it_isbn)
                        if not bi:
                            synced_total += float(it.total_price or 0.0)
                            continue

                        b_stat_raw = str(bi.get("status") or "").strip().lower()
                        if b_stat_raw:
                            # Preserva distinção interna sem_cadastro_erp -> item_nao_comercializado
                            if not (it.partner_situation == "sem_cadastro_erp" and b_stat_raw == "item_nao_comercializado"):
                                if it.partner_situation != b_stat_raw:
                                    it.partner_situation = b_stat_raw
                                    if b_stat_raw == "item_rejeitado":
                                        it.situation_detail = "Item rejeitado na Bookinfo"
                                    dirty_sync = True

                        if bi.get("quantidadeEfetiva") is not None:
                            try:
                                bk_qty_eff = int(bi.get("quantidadeEfetiva") or 0)
                            except Exception:
                                bk_qty_eff = 0
                            if (it.quantity_fulfilled or 0) != bk_qty_eff or (bk_qty_eff == 0 and (it.quantity or 0) != 0):
                                it.quantity_fulfilled = bk_qty_eff
                                it.quantity = bk_qty_eff
                                it.total_price = round(float(it.unit_price or 0.0) * bk_qty_eff, 2)
                                dirty_sync = True
                                has_synced_qty_change = True

                        synced_total += float(it.total_price or 0.0)

                    all_items_rejected_on_bk = (
                        len(bk_statuses_seen) > 0
                        and len(bk_statuses_seen) == len(bk_items_raw)
                        and all(s == "item_rejeitado" for s in bk_statuses_seen)
                    )
                    if bk_status_upper in ("RECUSADO", "CANCELADO") or all_items_rejected_on_bk:
                        if local_order.status != "CANCELLED":
                            old_st = local_order.status
                            local_order.status = "CANCELLED"
                            local_order.subtotal = 0.0
                            local_order.total = 0.0
                            db.add(
                                OrderLog(
                                    order_id=local_order.id,
                                    old_status=old_st,
                                    new_status="CANCELLED",
                                    note=(
                                        "Status e itens sincronizados automaticamente com a Bookinfo "
                                        "(todos os itens como ITEM_REJEITADO / pedido recusado)."
                                    ),
                                )
                            )
                            dirty_sync = True
                    elif has_synced_qty_change:
                        local_order.subtotal = round(synced_total, 2)
                        local_order.total = round(synced_total, 2)

                    if dirty_sync:
                        db.commit()

                # Busca itens analisados (ord_order_item com partner_situation preenchido)
                analysed_items_db = [it for it in all_local_items if it.partner_situation is not None]

                analysed_items_list = [
                    {
                        "id": it.id,
                        "ean_isbn": it.ean_isbn,
                        "isbn13": it.ean_isbn,
                        "name": it.name,
                        "brand": it.brand,
                        "qty_requested": it.quantity_requested,
                        "quantity_requested": it.quantity_requested,
                        "quantity": it.quantity,
                        "quantity_fulfilled": it.quantity_fulfilled,
                        "available_qty": int(it.available_qty or 0),
                        "price_gross": float(it.price_gross or 0),
                        "unit_price": float(it.unit_price or 0),
                        "total_price": float(it.total_price or 0),
                        "discount_allowed": float(it.discount_allowed or 0),
                        "partner_discount": float(it.partner_discount or 0),
                        "partner_situation": it.partner_situation,
                        "situation_detail": it.situation_detail,
                        "sit_manual_change": it.sit_manual_change,
                        "partner_item_id": it.partner_item_id,
                        "consigned_balance": int(getattr(it, "consigned_balance", 0) or 0),
                        "has_erp_registration": getattr(it, "has_erp_registration", True),
                        "analysed_at": it.analysed_at.isoformat() if it.analysed_at else None,
                        "is_manual_added": bool(getattr(it, "is_manual_added", False)),
                        "manual_edited": bool(getattr(it, "manual_edited", False)),
                        "original_quantity_requested": getattr(it, "original_quantity_requested", None),
                        "original_partner_discount": float(it.original_partner_discount) if getattr(it, "original_partner_discount", None) is not None else None,
                    }
                    for it in analysed_items_db
                ]

                horus_status = None
                horus_invoice = local_order.invoice_number or None
                if h_order:
                    h_data = h_order[0] if isinstance(h_order, list) else h_order
                    if isinstance(h_data, dict):
                        horus_status = (h_data.get("STATUS_PEDIDO_VENDA") or h_data.get("STATUS_PEDIDO") or "").strip().upper()
                        nf_data = h_data.get("NOTA_FISCAL")
                        if isinstance(nf_data, dict):
                            nro_nf = str(nf_data.get("NRO_NOTA_FISCAL") or "").strip()
                            chave_nfe = str(nf_data.get("CHAVE_ACESSO_NFE") or "").strip()
                            xml_b64 = nf_data.get("XML_Base64")
                            dirty_nf = False
                            if nro_nf and local_order.invoice_number != nro_nf:
                                local_order.invoice_number = nro_nf
                                dirty_nf = True
                            if chave_nfe and local_order.invoice_key != chave_nfe:
                                local_order.invoice_key = chave_nfe
                                dirty_nf = True
                            if xml_b64 and not local_order.invoice_xml:
                                local_order.invoice_xml = xml_b64
                                dirty_nf = True
                            if dirty_nf:
                                db.commit()
                            horus_invoice = nro_nf or local_order.invoice_number or ("Emitida" if xml_b64 else None)
                        elif nf_data:
                            horus_invoice = local_order.invoice_number or str(nf_data)

                logs_q = db.query(OrderLog).filter(OrderLog.order_id == local_order.id).order_by(OrderLog.created_at.asc()).all()
                timeline = [
                    {
                        "id": l.id,
                        "old_status": l.old_status,
                        "new_status": l.new_status,
                        "note": getattr(l, "note", None),
                        "created_at": l.created_at.isoformat() if l.created_at else None
                    }
                    for l in logs_q
                ]

                horus_send_audit = None
                for l in reversed(logs_q):
                    note_txt = str(getattr(l, "note", "") or "")
                    if "Integrado ao Hórus:" in note_txt:
                        horus_send_audit = {
                            "used_order_discount": "EXCEÇÃO COMERCIAL" in note_txt or "VLR_LIQUIDO" in note_txt,
                            "note": note_txt,
                            "created_at": l.created_at.isoformat() if l.created_at else None,
                        }
                        break

                order_internal = {
                    "id": local_order.id,
                    "status": local_order.status,
                    "tracking_code": local_order.tracking_code,
                    "horus_pedido_venda": local_order.horus_pedido_venda,
                    "horus_status": horus_status,
                    "horus_invoice": horus_invoice,
                    "horus_send_audit": horus_send_audit,
                    "invoice_number": local_order.invoice_number,
                    "invoice_key": local_order.invoice_key,
                    "has_invoice_xml": bool(local_order.invoice_xml),
                    "created_at": local_order.created_at.isoformat() if local_order.created_at else None,
                    "bookinfo_nfe_sent": bool(local_order.bookinfo_nfe_sent),
                    "validated_items_erp": local_order.validated_items_erp,
                    "validated_items_partner": local_order.validated_items_partner,
                    "analysed_items": analysed_items_list,
                }
            else:
                # If not locally imported yet, let's at least try to find the customer by CNPJ
                cnpj_str = bookinfo_data.get("cnpjComprador", "")
                if cnpj_str:
                    clean_cnpj = "".join(filter(str.isdigit, str(cnpj_str)))
                    customer = db.query(Customer).filter(
                        Customer.document == clean_cnpj,
                        Customer.company_id == current_user.company_id
                    ).first()
                    if customer:
                        customer_data = await _get_customer_financial_summary(db, current_user.company_id, customer, cmp_settings, company=company)

            settings_data = {
                "bookinfo_analysis_timing": cmp_settings.bookinfo_analysis_timing if cmp_settings and cmp_settings.bookinfo_analysis_timing else "BEFORE_CONFERENCE",
                "bookinfo_min_stock_buffer": cmp_settings.bookinfo_min_stock_buffer if cmp_settings else 0,
                "bookinfo_block_consign_low_stock": cmp_settings.bookinfo_block_consign_low_stock if cmp_settings else False,
                "bookinfo_consign_low_stock_threshold": cmp_settings.bookinfo_consign_low_stock_threshold if cmp_settings else 5,
                "bookinfo_check_existing_consign_balance": cmp_settings.bookinfo_check_existing_consign_balance if cmp_settings else False,
                "bookinfo_max_consign_client_units": cmp_settings.bookinfo_max_consign_client_units if cmp_settings else None,
                "bookinfo_allow_partial_fulfill": cmp_settings.bookinfo_allow_partial_fulfill if cmp_settings and cmp_settings.bookinfo_allow_partial_fulfill is not None else True,
                "bookinfo_allow_edit_origin_order": bool(getattr(cmp_settings, "bookinfo_allow_edit_origin_order", False)),
                "bookinfo_campaigns_enabled": bool(getattr(cmp_settings, "bookinfo_campaigns_enabled", False)),
                "has_commercial_supervisor_password": has_commercial_supervisor_password(cmp_settings),
                "horus_sql_enabled": bool(getattr(cmp_settings, "horus_sql_enabled", False)),
            }

            return {
                "order_internal": order_internal,
                "customer": customer_data,
                "company": company_data,
                "settings": settings_data,
                "timeline": timeline,
                "bookinfo_api": bookinfo_data,
                "bookinfo_payload": None
            }

        except httpx.HTTPStatusError as e:
            raise HTTPException(status_code=e.response.status_code, detail="Pedido não encontrado na Bookinfo")
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            with open("/tmp/bookinfo_error.txt", "w") as f:
                f.write(tb)
            raise HTTPException(status_code=502, detail=f"Erro interno: {str(e)}\n\nTraceback: {tb}")

@router.post("/orders/{order_id}/acknowledge")
async def acknowledge_order(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Confirma recebimento de um pedido da Bookinfo, salva espelho local (pedido + itens atomicamente)
    e notifica a API oficial da Bookinfo (`PUT /pedido/{id}/avaliacao/RECEBIDO`).
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    existing_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo"
    ).first()

    async with get_bookinfo_client(current_user.company_id, db) as client:
        # 1. Busca o pedido na Bookinfo (sempre quando novo ou se existing_order estiver sem itens)
        bookinfo_order = None
        if not existing_order or not (existing_order.items or []):
            try:
                response = await client.get(f"/pedido/{order_id}")
                response.raise_for_status()
                bookinfo_order = response.json()
            except Exception as e:
                raise HTTPException(status_code=502, detail=f"Erro ao resgatar detalhes do pedido na Bookinfo: {str(e)}")

        if existing_order:
            if bookinfo_order:
                __upsert_bookinfo_order_local(db, current_user.company_id, existing_order.customer_id, bookinfo_order)
            try:
                put_resp = await client.put(f"/pedido/{order_id}/avaliacao/RECEBIDO")
                if put_resp.status_code in (200, 201, 204) and existing_order.status in ("NOVO", "AGUARDANDO_PROCESSAMENTO"):
                    existing_order.status = "RECEBIDO"
                    db.commit()
            except Exception as e_put:
                logger.warning(f"[BOOKINFO ACK] Aviso ao re-notificar RECEBIDO para {order_id}: {e_put}")
            return {"error": False, "message": "Pedido recebido e sincronizado com sucesso!", "id": existing_order.id}

        cnpj = bookinfo_order.get("cnpjComprador")
        if not cnpj:
            raise HTTPException(status_code=400, detail="CNPJ Comprador não fornecido no payload da parceira.")

        cnpj_clean = "".join(filter(str.isdigit, str(cnpj)))

        crm_customer = db.query(Customer).filter(
            Customer.company_id == current_user.company_id,
            Customer.document == cnpj_clean
        ).first()

        if crm_customer:
            customer_id = crm_customer.id
        else:
            user_customer = db.query(User).filter(
                User.company_id == current_user.company_id,
                User.document == cnpj_clean,
                User.type == UserRole.CUSTOMER
            ).first()
            if not user_customer:
                raise HTTPException(
                    status_code=400,
                    detail=f"Cliente com CNPJ {cnpj_clean} não está vinculado ao ERP. Clique em 'Vincular Cliente ERP' primeiro."
                )
            customer_id = user_customer.id

        # 2. Notifica Bookinfo (PUT sem body conforme Swagger oficial)
        bk_status_now = str(bookinfo_order.get("status") or "").strip().upper()
        if bk_status_now in ("NOVO", "AGUARDANDO_PROCESSAMENTO", ""):
            try:
                put_resp = await client.put(f"/pedido/{order_id}/avaliacao/RECEBIDO")
                if put_resp.status_code in (200, 201, 204):
                    bookinfo_order["status"] = "RECEBIDO"
                elif put_resp.status_code >= 500:
                    raise HTTPException(
                        status_code=502,
                        detail=f"Bookinfo indisponível ao marcar pedido como RECEBIDO (HTTP {put_resp.status_code}).",
                    )
                else:
                    logger.warning(f"[BOOKINFO ACK] Bookinfo retornou HTTP {put_resp.status_code} em PUT RECEBIDO ({order_id}): {put_resp.text}")
            except HTTPException:
                raise
            except Exception as e_put:
                logger.warning(f"[BOOKINFO ACK] Falha ao notificar RECEBIDO ({order_id}): {e_put}")

        # 3. Salva pedido + itens atomicamente no Cronuz B2B
        new_order = __upsert_bookinfo_order_local(db, current_user.company_id, customer_id, bookinfo_order)
        return {"error": False, "message": "Pedido recebido com sucesso!", "id": new_order.id}


class CustomerSyncRequest(BaseModel):
    cnpj: str
    fallback_name: Optional[str] = None

@router.post("/customers/sync")
async def sync_customer_from_horus(
    payload: CustomerSyncRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Cadastra o cliente consultando o Horus (Puxa do legado ou ERP online).
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    if not settings or not settings.horus_url:
        raise HTTPException(status_code=400, detail="ERP Horus não configurado para busca de clientes.")
        
    cnpj_clean = "".join(filter(str.isdigit, str(payload.cnpj)))
    if not cnpj_clean:
         raise HTTPException(status_code=400, detail="CNPJ inválido")

    # Verifica se já existe o cliente CRM e User cadastrados
    existing_user = db.query(User).filter(
        User.company_id == current_user.company_id,
        User.document == cnpj_clean,
        User.type == UserRole.CUSTOMER
    ).first()
    
    existing_customer = db.query(Customer).filter(
        Customer.company_id == current_user.company_id,
        Customer.document == cnpj_clean
    ).first()
    
    if existing_user and existing_customer and existing_customer.id_guid:
         return {"error": False, "message": "Cliente já está sincronizado no painel B2B!"}
         
    try:
        h_client = HorusClients(db, current_user.company_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Erro ao inicializar conexão com Horus: {str(e)}")
        
    try:
        from app.models.company import Company
        company = db.query(Company).filter(Company.id == current_user.company_id).first()
        cnpj_destino = company.document if company else (settings.horus_branch or "1")
        res = await h_client.get_client(cnpj_destino=cnpj_destino, cnpj_cliente=cnpj_clean)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Horus: {str(e)}")
    finally:
        await h_client.close()
    
    if not res or res.get("error"):
         horus_msg = res.get("msg") if res else "Nenhum retorno recebido do ERP Horus."
         raise HTTPException(status_code=400, detail=f"Horus: {horus_msg}")
         
    # Sucesso, extract
    h_data = res.get("data", {})
    name = h_data.get("NOME_FANTASIA") or h_data.get("RAZAO_SOCIAL") or h_data.get("DESCRICAO") or payload.fallback_name or f"Cliente {cnpj_clean}"
    razao = h_data.get("RAZAO_SOCIAL") or name
    raw_email = (h_data.get("EMAIL") or "").replace("\xa0", " ").strip()
    
    # Tratamento de e-mail para usr_user:
    # 1. Pega o primeiro e-mail válido caso venham múltiplos separados por vírgula ou ponto e vírgula
    import re
    emails_found = re.findall(r'[\w\.-]+@[\w\.-]+\.\w+', raw_email)
    primary_email = emails_found[0].lower() if emails_found else f"{cnpj_clean}@placeholder.com"
    
    # 2. Se esse e-mail já estiver em uso por OUTRO documento dentro da mesma empresa, gera um e-mail único com o CNPJ
    email_in_use = db.query(User).filter(
        User.company_id == current_user.company_id,
        User.type == UserRole.CUSTOMER,
        User.email == primary_email,
        User.document != cnpj_clean
    ).first()
    
    user_login_email = f"{cnpj_clean}@placeholder.com" if email_in_use else primary_email

    # Criar ou Atualizar User (Autenticação / B2B Login)
    if not existing_user:
        existing_user = User(
            company_id=current_user.company_id,
            type=UserRole.CUSTOMER,
            name=name,
            document=cnpj_clean,
            email=user_login_email,
            password_hash=get_password_hash(cnpj_clean), # Senha padrão B2B é o CNPJ
            active=True
        )
        db.add(existing_user)
    else:
        existing_user.name = name
        existing_user.active = True
        
    db.commit()
    db.refresh(existing_user)
    
    # Criar ou Atualizar Perfil CRM
    from app.core.utils import parse_horus_price
    credit_limit = parse_horus_price(h_data.get("LIMITE", "0")) if "LIMITE" in h_data else 0.0
    open_debts = parse_horus_price(h_data.get("TOTAL_DEBITOS", "0")) if "TOTAL_DEBITOS" in h_data else 0.0
    consign_status = "ACTIVE" if h_data.get("B2B_ACEITA_PED_CONSIG") == "S" else "INACTIVE"
    
    if not existing_customer:
        existing_customer = Customer(
            company_id=current_user.company_id,
            name=name,
            corporate_name=razao,
            document=cnpj_clean,
            email=raw_email or primary_email,
            billing_emails=raw_email if len(emails_found) > 1 else None,
            id_doc=h_data.get("ID_CLIENTE") or cnpj_clean,
            id_guid=h_data.get("ID_GUID") or "",
            credit_limit=credit_limit,
            open_debts=open_debts,
            consignment_status=consign_status
        )
        db.add(existing_customer)
    else:
        existing_customer.name = name
        existing_customer.corporate_name = razao
        if raw_email:
            existing_customer.email = raw_email
        existing_customer.id_doc = h_data.get("ID_CLIENTE") or existing_customer.id_doc or cnpj_clean
        existing_customer.id_guid = h_data.get("ID_GUID") or existing_customer.id_guid or ""
        existing_customer.credit_limit = credit_limit
        existing_customer.open_debts = open_debts
        existing_customer.consignment_status = consign_status

    db.commit()
    
    return {"error": False, "message": f"Cliente '{name}' sincronizado com sucesso do Horus!"}


# ── Horus Direct: Política para Desconto e Condições de Pagamento do Cliente (UCadCliPoliticaDesc) ──

_HORUS_POLICY_LOOKUPS_CACHE: Dict[int, Dict[str, Any]] = {}
_HORUS_POLICY_LOOKUPS_TTL_SECONDS = 300.0  # 5 min


class HorusCustomerPolicyUpdateRequest(BaseModel):
    vlr_desc_cli: Optional[float] = None
    cod_forma: Optional[int] = None
    prazo_vencimentos: Optional[str] = None
    condicao_pagamento: Optional[str] = None
    desc_banco: Optional[str] = None
    desc_agencia: Optional[str] = None
    desc_contac: Optional[str] = None
    cod_transp: Optional[int] = None
    tipo_frete: Optional[str] = None  # "E" (Emitente), "D" (Destinatário) ou ""/None (Informar Manualmente)


def _load_horus_policy_lookups(hc) -> Dict[str, Any]:
    now_ts = time.monotonic()
    cached = _HORUS_POLICY_LOOKUPS_CACHE.get(hc.company_id)
    if cached and (now_ts - float(cached.get("ts") or 0)) <= _HORUS_POLICY_LOOKUPS_TTL_SECONDS:
        return cached["data"]

    formas_rows = hc.query(
        "SELECT COD_FORMA, LTRIM(RTRIM(NOM_FORMA)) AS NOM_FORMA FROM FORMA_PAGTO ORDER BY NOM_FORMA",
        max_rows=500,
    )
    transp_rows = hc.query(
        """
        SELECT COD_FORNECEDOR AS COD_TRANSP,
               MAX(COALESCE(NULLIF(LTRIM(RTRIM(NOM_FANTASIA)), ''), LTRIM(RTRIM(NOM_FORNECEDOR)))) AS NOM_TRANSP
        FROM FORNECEDORES
        WHERE STA_FORNECEDOR = 'T'
        GROUP BY COD_FORNECEDOR
        ORDER BY NOM_TRANSP
        """,
        max_rows=1000,
    )
    data = {
        "formas_pagto": [
            {"cod_forma": int(r["COD_FORMA"]), "nom_forma": str(r.get("NOM_FORMA") or "").strip()}
            for r in formas_rows
            if r.get("COD_FORMA") is not None
        ],
        "transportadoras": [
            {"cod_transp": int(r["COD_TRANSP"]), "nom_transp": str(r.get("NOM_TRANSP") or "").strip()}
            for r in transp_rows
            if r.get("COD_TRANSP") is not None
        ],
        "condicoes_prazo": [
            {"code": "DD", "label": "DD — Dias Diretos"},
            {"code": "DF", "label": "DF — Dias Fora"},
            {"code": "FS", "label": "FS — Fora a Semana"},
            {"code": "FD", "label": "FD — Fora a Dezena"},
            {"code": "FQ", "label": "FQ — Fora a Quinzena"},
            {"code": "FM", "label": "FM — Fora o Mês"},
        ],
        "tipos_frete": [
            {"code": "E", "label": "Emitente"},
            {"code": "D", "label": "Destinatário"},
            {"code": "", "label": "Informar Manualmente"},
        ],
    }
    _HORUS_POLICY_LOOKUPS_CACHE[hc.company_id] = {"ts": now_ts, "data": data}
    return data


def _find_horus_cliente_by_doc(hc, doc_digits: str) -> Optional[Dict[str, Any]]:
    col_expr = (
        "REPLACE(REPLACE(REPLACE(REPLACE(ISNULL(CNPJ, ''), '.', ''), '/', ''), '-', ''), ' ', '') = %s"
        if len(doc_digits) > 11
        else "REPLACE(REPLACE(REPLACE(ISNULL(CPF, ''), '.', ''), '-', ''), ' ', '') = %s"
    )
    rows = hc.query(
        f"""
        SELECT TOP 1
            COD_CLI,
            LTRIM(RTRIM(ISNULL(NOM_CLI, ''))) AS NOM_CLI,
            LTRIM(RTRIM(ISNULL(NOM_REDUZIDO, ''))) AS NOM_REDUZIDO,
            LTRIM(RTRIM(ISNULL(CNPJ, ''))) AS CNPJ,
            LTRIM(RTRIM(ISNULL(CPF, ''))) AS CPF,
            VLR_DESC_CLI,
            COD_FORMA,
            LTRIM(RTRIM(ISNULL(PRAZO_VENCIMENTOS, ''))) AS PRAZO_VENCIMENTOS,
            LTRIM(RTRIM(ISNULL(CONDICAO_PAGAMENTO, ''))) AS CONDICAO_PAGAMENTO,
            LTRIM(RTRIM(ISNULL(DESC_BANCO, ''))) AS DESC_BANCO,
            LTRIM(RTRIM(ISNULL(DESC_AGENCIA, ''))) AS DESC_AGENCIA,
            LTRIM(RTRIM(ISNULL(DESC_CONTAC, ''))) AS DESC_CONTAC,
            COD_TRANSP,
            LTRIM(RTRIM(ISNULL(TIPO_FRETE, ''))) AS TIPO_FRETE
        FROM CLIENTES
        WHERE {col_expr}
        ORDER BY CASE WHEN STA_ATIVO = 'S' THEN 0 ELSE 1 END, COD_CLI DESC
        """,
        (doc_digits,),
        max_rows=1,
    )
    return rows[0] if rows else None


def _format_horus_policy_row(row: Dict[str, Any], lookups: Dict[str, Any]) -> Dict[str, Any]:
    cod_forma = int(row["COD_FORMA"]) if row.get("COD_FORMA") is not None else None
    cod_transp = int(row["COD_TRANSP"]) if row.get("COD_TRANSP") is not None else None
    forma_map = {f["cod_forma"]: f["nom_forma"] for f in lookups.get("formas_pagto", [])}
    transp_map = {t["cod_transp"]: t["nom_transp"] for t in lookups.get("transportadoras", [])}
    tipo_frete_val = str(row.get("TIPO_FRETE") or "").strip().upper()
    if tipo_frete_val not in ("E", "D"):
        tipo_frete_val = ""
    return {
        "cod_cli": int(row["COD_CLI"]),
        "nom_cli": str(row.get("NOM_CLI") or "").strip(),
        "nom_reduzido": str(row.get("NOM_REDUZIDO") or "").strip(),
        "document": str(row.get("CNPJ") or row.get("CPF") or "").strip(),
        "vlr_desc_cli": float(row["VLR_DESC_CLI"]) if row.get("VLR_DESC_CLI") is not None else 0.0,
        "cod_forma": cod_forma,
        "nom_forma": forma_map.get(cod_forma) if cod_forma is not None else None,
        "prazo_vencimentos": str(row.get("PRAZO_VENCIMENTOS") or "").strip(),
        "condicao_pagamento": str(row.get("CONDICAO_PAGAMENTO") or "").strip(),
        "desc_banco": str(row.get("DESC_BANCO") or "").strip(),
        "desc_agencia": str(row.get("DESC_AGENCIA") or "").strip(),
        "desc_contac": str(row.get("DESC_CONTAC") or "").strip(),
        "cod_transp": cod_transp,
        "nom_transp": transp_map.get(cod_transp) if cod_transp is not None else None,
        "tipo_frete": tipo_frete_val,
    }


@router.get("/customers/{cnpj}/horus-policy")
async def get_customer_horus_direct_policy(
    cnpj: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Consulta no Horus SQL Direct (tabela CLIENTES — tela UCadCliPoliticaDesc) as condições
    comerciais padrão do cliente: Desconto Autorizado, Forma de Pagamento, Prazo Autorizado,
    Dados Bancários, Transportadora de Preferência e Frete Padrão.
    Disponível exclusivamente para sellers com Horus SQL Direct habilitado.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    if not settings or not getattr(settings, "horus_sql_enabled", False):
        raise HTTPException(
            status_code=400,
            detail="Horus Direct (SQL) não está habilitado para esta empresa.",
        )

    doc_digits = "".join(filter(str.isdigit, str(cnpj or "")))
    if len(doc_digits) < 11:
        raise HTTPException(status_code=400, detail="CPF/CNPJ inválido para consulta no Horus Direct.")

    from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError

    def _run_read():
        hc = HorusSQLClient(db, current_user.company_id)
        lookups = _load_horus_policy_lookups(hc)
        row = _find_horus_cliente_by_doc(hc, doc_digits)
        return row, lookups

    try:
        row, lookups = await asyncio.to_thread(_run_read)
    except HorusSQLConfigError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Falha ao consultar política do cliente no Horus Direct: {str(e)}")

    if not row:
        return {
            "found": False,
            "policy": None,
            "options": lookups,
            "message": f"Cliente com documento {doc_digits} não encontrado na tabela CLIENTES do Horus.",
        }

    return {
        "found": True,
        "policy": _format_horus_policy_row(row, lookups),
        "options": lookups,
    }


@router.put("/customers/{cnpj}/horus-policy")
async def update_customer_horus_direct_policy(
    cnpj: str,
    payload: HorusCustomerPolicyUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Atualiza diretamente no Horus SQL Direct (tabela CLIENTES — tela UCadCliPoliticaDesc)
    a política padrão de desconto, forma de pagamento, prazo, dados bancários,
    transportadora de preferência e frete padrão do cliente.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    if not settings or not getattr(settings, "horus_sql_enabled", False):
        raise HTTPException(
            status_code=400,
            detail="Horus Direct (SQL) não está habilitado para esta empresa.",
        )

    doc_digits = "".join(filter(str.isdigit, str(cnpj or "")))
    if len(doc_digits) < 11:
        raise HTTPException(status_code=400, detail="CPF/CNPJ inválido.")

    vlr_desc = round(float(payload.vlr_desc_cli), 2) if payload.vlr_desc_cli is not None else 0.0
    if vlr_desc < 0 or vlr_desc > 100:
        raise HTTPException(status_code=400, detail="Desconto autorizado deve estar entre 0% e 100%.")

    tipo_frete_raw = (payload.tipo_frete or "").strip().upper()
    if tipo_frete_raw not in ("", "E", "D"):
        raise HTTPException(status_code=400, detail="Tipo de frete inválido. Use 'E' (Emitente), 'D' (Destinatário) ou vazio (Informar Manualmente).")
    tipo_frete_db = tipo_frete_raw if tipo_frete_raw else None

    prazo_db = (payload.prazo_vencimentos or "").strip()[:100] or None
    condicao_db = (payload.condicao_pagamento or "").strip()[:10] or None
    banco_db = (payload.desc_banco or "").strip()[:50] or None
    agencia_db = (payload.desc_agencia or "").strip()[:50] or None
    contac_db = (payload.desc_contac or "").strip()[:50] or None
    cod_forma_db = int(payload.cod_forma) if payload.cod_forma is not None and int(payload.cod_forma) > 0 else None
    cod_transp_db = int(payload.cod_transp) if payload.cod_transp is not None and int(payload.cod_transp) > 0 else None

    from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError

    def _run_update():
        hc = HorusSQLClient(db, current_user.company_id)
        row = _find_horus_cliente_by_doc(hc, doc_digits)
        if not row:
            return None, None
        cod_cli = int(row["COD_CLI"])
        hc.execute(
            """
            UPDATE CLIENTES
            SET VLR_DESC_CLI = %s,
                COD_FORMA = %s,
                PRAZO_VENCIMENTOS = %s,
                CONDICAO_PAGAMENTO = %s,
                DESC_BANCO = %s,
                DESC_AGENCIA = %s,
                DESC_CONTAC = %s,
                COD_TRANSP = %s,
                TIPO_FRETE = %s,
                DAT_ULT_ATL = GETDATE()
            WHERE COD_CLI = %s
            """,
            (
                vlr_desc,
                cod_forma_db,
                prazo_db,
                condicao_db,
                banco_db,
                agencia_db,
                contac_db,
                cod_transp_db,
                tipo_frete_db,
                cod_cli,
            ),
        )
        lookups = _load_horus_policy_lookups(hc)
        updated_row = _find_horus_cliente_by_doc(hc, doc_digits)
        return updated_row, lookups

    try:
        updated_row, lookups = await asyncio.to_thread(_run_update)
    except HorusSQLConfigError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Falha ao gravar política comercial no Horus Direct: {str(e)}")

    if not updated_row:
        raise HTTPException(status_code=404, detail=f"Cliente com documento {doc_digits} não encontrado no Horus.")

    # Mantém desconto sincronizado no cadastro local de Customer, se existir
    local_cust = db.query(Customer).filter(
        Customer.company_id == current_user.company_id,
        Customer.document == doc_digits,
    ).first()
    if local_cust and hasattr(local_cust, "discount"):
        try:
            local_cust.discount = vlr_desc
            db.commit()
        except Exception:
            db.rollback()

    return {
        "success": True,
        "message": "Condições comerciais padrão atualizadas diretamente no Horus com sucesso!",
        "policy": _format_horus_policy_row(updated_row, lookups),
    }


async def _get_horus_customer_context(db: Session, company_id: int, cnpj: str, settings: CompanySettings) -> tuple[str, str]:
    from app.models.customer import Customer
    from app.models.user import User
    from app.core.security import get_password_hash
    from app.models.user import UserRole
    
    id_doc = "0"
    id_guid = ""
    if not cnpj:
        return id_doc, id_guid
        
    cnpj_clean = "".join(filter(str.isdigit, str(cnpj)))
    id_doc = cnpj_clean
    customer = db.query(Customer).filter(
        Customer.company_id == company_id,
        Customer.document == cnpj_clean
    ).first()
    
    if customer and customer.id_guid:
        return customer.document or cnpj_clean, customer.id_guid

    # Tenta sincronizar automaticamente do Horus
    try:
        from app.integrators.horus_clients import HorusClients
        from app.models.company import Company
        h_client = HorusClients(db, company_id)
        try:
            company = db.query(Company).filter(Company.id == company_id).first()
            cnpj_destino = company.document if company else (settings.horus_branch or "1")
            res = await h_client.get_client(cnpj_destino=cnpj_destino, cnpj_cliente=cnpj_clean)
        finally:
            await h_client.close()

        if not res.get("error") and res.get("data"):
            h_data = res.get("data", {})
            fetched_guid = h_data.get("ID_GUID") or ""
            fetched_doc = h_data.get("ID_CLIENTE") or cnpj_clean
            
            if customer:
                customer.id_guid = fetched_guid
                customer.id_doc = fetched_doc
                from app.core.utils import parse_horus_price
                if "LIMITE" in h_data:
                    customer.credit_limit = parse_horus_price(h_data.get("LIMITE", "0"))
                if "TOTAL_DEBITOS" in h_data:
                    customer.open_debts = parse_horus_price(h_data.get("TOTAL_DEBITOS", "0"))
                if "B2B_ACEITA_PED_CONSIG" in h_data:
                    customer.consignment_status = "ACTIVE" if h_data.get("B2B_ACEITA_PED_CONSIG") == "S" else "INACTIVE"
                db.commit()
                return customer.document or cnpj_clean, customer.id_guid
            else:
                name = h_data.get("NOME_FANTASIA") or h_data.get("RAZAO_SOCIAL") or h_data.get("DESCRICAO") or f"Cliente {cnpj_clean}"
                razao = h_data.get("RAZAO_SOCIAL") or name
                raw_email = (h_data.get("EMAIL") or "").replace("\xa0", " ").strip()
                import re
                emails_found = re.findall(r'[\w\.-]+@[\w\.-]+\.\w+', raw_email)
                primary_email = emails_found[0].lower() if emails_found else f"{cnpj_clean}@placeholder.com"
                
                email_in_use = db.query(User).filter(
                    User.company_id == company_id,
                    User.type == UserRole.CUSTOMER,
                    User.email == primary_email,
                    User.document != cnpj_clean
                ).first()
                user_login_email = f"{cnpj_clean}@placeholder.com" if email_in_use else primary_email
                
                new_user = db.query(User).filter(
                    User.company_id == company_id,
                    User.document == cnpj_clean,
                    User.type == UserRole.CUSTOMER
                ).first()
                if not new_user:
                    new_user = User(
                        company_id=company_id,
                        type=UserRole.CUSTOMER,
                        name=name,
                        document=cnpj_clean,
                        email=user_login_email,
                        password_hash=get_password_hash(cnpj_clean),
                        active=True
                    )
                    db.add(new_user)
                    db.commit()
                    db.refresh(new_user)
                
                from app.core.utils import parse_horus_price
                credit_limit = parse_horus_price(h_data.get("LIMITE", "0")) if "LIMITE" in h_data else 0.0
                open_debts = parse_horus_price(h_data.get("TOTAL_DEBITOS", "0")) if "TOTAL_DEBITOS" in h_data else 0.0
                consign_status = "ACTIVE" if h_data.get("B2B_ACEITA_PED_CONSIG") == "S" else "INACTIVE"

                customer = Customer(
                    company_id=company_id,
                    name=name,
                    corporate_name=razao,
                    document=cnpj_clean,
                    email=raw_email or primary_email,
                    billing_emails=raw_email if len(emails_found) > 1 else None,
                    id_doc=fetched_doc,
                    id_guid=fetched_guid,
                    credit_limit=credit_limit,
                    open_debts=open_debts,
                    consignment_status=consign_status
                )
                db.add(customer)
                db.commit()
                db.refresh(customer)
                return customer.document or cnpj_clean, customer.id_guid
    except Exception as e:
        print(f"[analyse] Auto-sync of customer {cnpj_clean} failed: {e}")
        
    if customer:
        return customer.document or cnpj_clean, customer.id_guid or ""
    return id_doc, id_guid


@router.get("/orders/{order_id}/evaluate-preview")
async def evaluate_preview(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Executa a régua de negócio De/Para do legado PHP contra o Horus ERP.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    # Get horus settings
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    if not settings or not settings.horus_url:
        raise HTTPException(status_code=400, detail="ERP Horus não configurado nesta empresa.")
    
    # 1. Fetch Order from Bookinfo to get requested Items
    async with get_bookinfo_client(current_user.company_id, db) as client:
        try:
            response = await client.get(f"/pedido/{order_id}")
            response.raise_for_status()
            bookinfo_order = response.json()
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Erro ao resgatar detalhes do pedido na Bookinfo: {str(e)}")
            
    items = bookinfo_order.get("itens", [])
    if not items:
        return []
        
    horus_client = HorusProducts(db=db, company_id=current_user.company_id)
    
    # Customer ID Doc for Horus Context (if required)
    cnpj = bookinfo_order.get("cnpjComprador")
    id_doc, id_guid = await _get_horus_customer_context(db, current_user.company_id, cnpj, settings)
    
    if not id_guid:
        raise HTTPException(
            status_code=400,
            detail="Cliente não possui ID GUID do Horus. Por favor, certifique-se de que o cliente está cadastrado e ativo no Horus ERP antes de analisar."
        )
         
    evaluation = []
    
    # In a fully optimized flow, we'd batch-request ISBNs. `busca_acervo_b2b` allows `isbns=[{"BARRAS_ISBN": "..."}]`
    # Let's use batch query for speed!
    isbns_payload = [{"BARRAS_ISBN": item.get("isbn13")} for item in items if item.get("isbn13")]
    
    try:
         # Uses POST searchInList equivalent to retrieve multiple items via Busca_AcervoB2B
         horus_res = await horus_client.busca_acervo_b2b(
              id_doc=id_doc,
              id_guid=id_guid,
              isbns=isbns_payload,
              limit=5000
         )
         # Format returned payload into a easily searchable dict by ISBN
         # Note: Depending on horus version, response might be a LIST or standard Dict
         horus_items = horus_res if isinstance(horus_res, list) else []
         if isinstance(horus_res, dict) and "itens" in horus_res:
             horus_items = horus_res["itens"]
         elif isinstance(horus_res, dict) and "Falha" not in horus_res:
             # sometimes it returns a dict with single item or array nested differently
             if "COD_ITEM" in horus_res:
                 horus_items = [horus_res]
                 
    except Exception as e:
         horus_items = []
         print("Horus fetch failed:", str(e))
         
    # Create dict for fast lookup
    horus_map = {str(i.get("BARRAS_ISBN", "")): i for i in horus_items if "BARRAS_ISBN" in i}
    
    for req_item in items:
        isbn = str(req_item.get("isbn13", ""))
        hr_product = horus_map.get(isbn)
        
        # PHP Trait `processSituation`
        status = ""
        details = ""
        
        allow_qty = 0
        req_qty = int(req_item.get("quantidade", 0))
        allow_discount = 0.0
        req_discount = float(req_item.get("descontoProposto", 0.0))
        
        if hr_product is None:
            status = "item_nao_comercializado"
            details = "Não comercializado"
        else:
            allow_qty = int(hr_product.get("SALDO_DISPONIVEL", 0))
            allow_discount = float(hr_product.get("VLR_DESC_CLI", 0.0))
            situacao_item = hr_product.get("SITUACAO_ITEM", "")
            
            if situacao_item == "FE":
                status = "esgotado"
                details = "Esgotado"
            elif situacao_item == "FC":
                status = "fora_catalogo"
                details = "Fora de catálogo"
            else:
                details_list = []
                if req_discount > allow_discount:
                    details_list.append("Divergência de desconto")
                    
                if req_qty <= 0:
                    status = "sem_estoque"
                    details_list.append("Quantidade pedida zerada (0 un)")
                elif allow_qty >= req_qty:
                    status = "reservado_total"
                    details_list.append("Disponível")
                elif allow_qty > 0:
                    status = "atendimento_parcial_sem_reserva"
                    details_list.append("Atendimento parcial")
                else:
                    status = "sem_estoque"
                    details_list.append("Sem estoque")
                    
                details = "; ".join(details_list)
        
        evaluation.append({
            "isbn13": isbn,
            "bookinfo_item": req_item,
            "horus_item": hr_product,
            "analysis": {
                "status": status,
                "details": details,
                "allowed_qty": allow_qty,
                "allowed_discount": allow_discount,
                "requested_qty": req_qty,
                "requested_discount": req_discount
            }
        })
        
    return evaluation

class EvaluateSubmitRequest(BaseModel):
    items: List[Dict[str, Any]]

@router.post("/orders/{order_id}/evaluate-submit")
async def evaluate_submit(
    order_id: str,
    payload: EvaluateSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Submete a avaliação de De/Para curada pelo lojista devolta pra Bookinfo.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    local_order = db.query(Order).filter(Order.company_id == current_user.company_id, Order.external_id == order_id).first()

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    is_after_conference = settings and settings.bookinfo_analysis_timing == "AFTER_CONFERENCE"

    if is_after_conference:
        if not local_order or not local_order.horus_pedido_venda:
            raise HTTPException(
                status_code=400,
                detail="No fluxo Pós-Conferência, o pedido precisa primeiro ser enviado ao Hórus ERP."
            )
        if not local_order.validated_items_erp:
            raise HTTPException(
                status_code=400,
                detail="No fluxo Pós-Conferência, a conferência física no Hórus precisa ser validada (Status LFT ou FAT) antes de processar na Bookinfo."
            )
    else:
        if local_order and local_order.horus_pedido_venda:
            raise HTTPException(status_code=400, detail="Pedido já integrado ao Horus ERP. Modificações bloqueadas.")

    # Sanitiza situações internas para os códigos aceitos pela API Bookinfo
    # Nota: ITEM_REJEITADO é um enum oficial da Bookinfo; apenas SEM_CADASTRO_ERP é interno do Cronuz.
    sanitized_items = []
    for it in payload.items:
        it_dict = it if isinstance(it, dict) else (it.dict() if hasattr(it, "dict") else dict(it))
        sit = str(it_dict.get("status") or "").upper()
        if sit == "SEM_CADASTRO_ERP":
            it_dict["status"] = "ITEM_NAO_COMERCIALIZADO"
            it_dict["quantidadeEfetiva"] = 0
        elif sit == "ITEM_REJEITADO":
            it_dict["status"] = "ITEM_REJEITADO"
            it_dict["quantidadeEfetiva"] = 0
        sanitized_items.append(it_dict)

    async with get_bookinfo_client(current_user.company_id, db) as client:
        try:
            # POST /pedido/{idOrder}/avaliacao
            put_resp = await client.post(f"/pedido/{order_id}/avaliacao", json=sanitized_items)
            put_resp.raise_for_status()

            if local_order:
                local_order.validated_items_partner = True
                local_order.status = "PROCESSADO"

                # Atualiza os itens locais com as quantidades efetivas e situações aprovadas
                total_order_amount = 0.0
                for it_data in payload.items:
                    it_dict = it_data if isinstance(it_data, dict) else (it_data.dict() if hasattr(it_data, "dict") else dict(it_data))
                    isbn = str(it_dict.get("isbn13") or "")
                    if not isbn:
                        continue
                    
                    qty_efetiva = int(it_dict.get("quantidadeEfetiva") or 0)
                    sit = str(it_dict.get("status") or "").lower()
                    disc_efetivo = float(it_dict.get("descontoEfetivo") or 0.0)
                    preco_capa = float(it_dict.get("precoCapa") or 0.0)

                    # Se a situação for de corte, quantidade efetiva é 0
                    if sit in ["sem_estoque", "esgotado", "fora_catalogo", "item_nao_comercializado", "item_rejeitado", "sem_cadastro_erp"]:
                        qty_efetiva = 0

                    db_item = db.query(OrderItem).filter(
                        OrderItem.order_id == local_order.id,
                        OrderItem.ean_isbn == isbn
                    ).first()

                    if db_item:
                        db_item.quantity = qty_efetiva
                        db_item.quantity_fulfilled = qty_efetiva
                        db_item.partner_situation = sit
                        db_item.partner_discount = disc_efetivo
                        if preco_capa > 0:
                            db_item.price_gross = preco_capa
                            unit_net = round(preco_capa * (1.0 - (disc_efetivo / 100.0)), 2)
                            db_item.unit_price = unit_net
                            db_item.total_price = round(unit_net * qty_efetiva, 2)
                        elif db_item.unit_price > 0:
                            db_item.total_price = round(db_item.unit_price * qty_efetiva, 2)
                        
                        total_order_amount += (db_item.total_price or 0.0)

                if total_order_amount > 0:
                    local_order.subtotal = total_order_amount
                    local_order.total = total_order_amount

                db.commit()

            return {"error": False, "message": "Avaliação sincronizada com sucesso!"}
        except httpx.HTTPStatusError as e:
            raise HTTPException(status_code=e.response.status_code, detail=f"Erro na plataforma Bookinfo: {e.response.text}")
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Falha ao contatar servidor Bookinfo: {str(e)}")


class SendHorusRequest(BaseModel):
    use_order_discount: bool = False
    supervisor_password: Optional[str] = None


@router.post("/orders/{order_id}/send-horus")
async def send_bookinfo_order_to_horus(
    order_id: str,
    payload: Optional[SendHorusRequest] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Envia o pedido da Bookinfo para o ERP Hórus.
    - Padrão (`use_order_discount=False`): segue a regra comercial cadastrada no Hórus (sem enviar VLR_LIQUIDO).
    - Exceção comercial (`use_order_discount=True`): exige obrigatoriamente a Senha de Supervisor Comercial
      e envia `VLR_LIQUIDO` calculado pelo desconto proposto no pedido Bookinfo.
    No fluxo Pós-Conferência (AFTER_CONFERENCE), garante que a análise preliminar de catálogo
    seja registrada (se ainda não feita) e envia TODOS os itens do pedido na íntegra (sem corte).
    """
    from app.api.orders import send_order_to_horus

    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    use_order_discount = bool(payload.use_order_discount) if payload else False
    if use_order_discount:
        verify_commercial_supervisor_password(
            db=db,
            company_id=current_user.company_id,
            raw_password=payload.supervisor_password if payload else None,
            action_label="enviar pedido ao Hórus aplicando o desconto do pedido Bookinfo (VLR_LIQUIDO fora da regra do Hórus)",
        )

    local_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo"
    ).first()

    # Se ainda não estiver espelhado localmente, busca na Bookinfo e cria
    bk_data_prefetched: Optional[Dict[str, Any]] = None
    if not local_order:
        async with get_bookinfo_client(current_user.company_id, db) as client:
            resp = await client.get(f"/pedido/{order_id}")
            if resp.status_code != 200:
                raise HTTPException(status_code=404, detail="Pedido não localizado na Bookinfo.")
            bk_data_prefetched = resp.json()
            
            # Localiza ou valida o cliente
            cnpj_str = bk_data_prefetched.get("cnpjComprador", "")
            clean_cnpj = "".join(filter(str.isdigit, str(cnpj_str)))
            customer = db.query(Customer).filter(
                Customer.document == clean_cnpj,
                Customer.company_id == current_user.company_id
            ).first()
            if not customer:
                raise HTTPException(
                    status_code=400,
                    detail=f"Cliente {bk_data_prefetched.get('nomeComprador')} (CNPJ: {clean_cnpj}) não encontrado na base Cronuz. Cadastre-o primeiro."
                )

            local_order = __upsert_bookinfo_order_local(db, current_user.company_id, customer.id, bk_data_prefetched)

    if local_order.horus_pedido_venda:
        return {
            "success": True,
            "horus_pedido_venda": local_order.horus_pedido_venda,
            "message": f"Pedido já integrado ao Hórus (#{local_order.horus_pedido_venda})"
        }

    # Garante que a REF (pedidoCliente) esteja preenchida antes do envio ao ERP (sem repetir GET se já buscou)
    if not local_order.customer_order_ref and bk_data_prefetched is None:
        try:
            async with get_bookinfo_client(current_user.company_id, db) as client:
                resp = await client.get(f"/pedido/{order_id}", timeout=6.0)
                if resp.status_code == 200:
                    bk_data_prefetched = resp.json()
                    ref_cli = str(
                        bk_data_prefetched.get("pedidoCliente") or 
                        bk_data_prefetched.get("numero") or 
                        bk_data_prefetched.get("idReference") or 
                        bk_data_prefetched.get("referencia") or 
                        ""
                    ).strip()
                    if ref_cli:
                        local_order.customer_order_ref = ref_cli
                        local_order.partner_reference = ref_cli
                        db.commit()
        except Exception as _e:
            print(f"[send_bookinfo_order_to_horus] Aviso ao buscar REF: {_e}")

    # Só executa pré-análise automática se o pedido AINDA NÃO foi analisado (evita re-análise lenta desnecessária
    # quando 1 item sem cadastro no ERP tem price_gross=0)
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    is_post_conf = bool(settings and getattr(settings, "bookinfo_analysis_timing", "BEFORE_CONFERENCE") == "AFTER_CONFERENCE")
    already_analysed = any(it.analysed_at is not None or it.partner_situation for it in (local_order.items or []))
    if (is_post_conf or use_order_discount) and not already_analysed:
        try:
            await _auto_analyse_items(local_order, settings, db)
            db.refresh(local_order)
        except Exception as _an_err:
            print(f"[send_bookinfo_order_to_horus] Aviso ao pré-analisar itens antes do envio: {_an_err}")

    # Executa o envio para o Hórus (100% via API REST TServerB2B)
    supervisor_operator = (current_user.name or current_user.email or "").strip() if use_order_discount else None
    res = await send_order_to_horus(
        local_order,
        db,
        use_order_discount=use_order_discount,
        supervisor_authorized_by=supervisor_operator,
        prefetched_bookinfo_data=bk_data_prefetched,
    )
    if not res.get("success"):
        raise HTTPException(
            status_code=400,
            detail=res.get("detail") or "Falha ao enviar pedido ao Hórus ERP."
        )

    total_net_sent = res.get("total_net_sent")
    net_summary = f" — Total líquido enviado: R$ {total_net_sent:.2f}" if (use_order_discount and total_net_sent is not None) else ""
    suffix_msg = (
        f" aplicando desconto do pedido (VLR_LIQUIDO — autorizado por Supervisor Comercial{net_summary})"
        if use_order_discount
        else ""
    )
    return {
        "success": True,
        "horus_pedido_venda": local_order.horus_pedido_venda,
        "used_order_discount": use_order_discount,
        "items_sent": res.get("items_sent"),
        "total_net_sent": total_net_sent,
        "sent_items_audit": res.get("sent_items_audit") or [],
        "message": f"Pedido enviado ao Hórus com sucesso (#{local_order.horus_pedido_venda}){suffix_msg}!"
    }


class CancelBookinfoOrderRequest(BaseModel):
    reason: Optional[str] = None


@router.post("/orders/{order_id}/cancel")
async def cancel_bookinfo_order(
    order_id: str,
    payload: Optional[CancelBookinfoOrderRequest] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Cancela / Recusa um pedido diretamente na plataforma Bookinfo via API oficial:
    1) Marca TODOS os itens do pedido como `ITEM_REJEITADO` (`quantidadeEfetiva = 0`)
       via `POST /pedido/{id}/avaliacao` (enum oficial do Swagger BookHub Core API);
    2) Atualiza o status do pedido na Bookinfo para `RECUSADO` via
       `PUT /pedido/{id}/avaliacao/RECUSADO` (mesmo se já estiver `PROCESSADO`);
    3) Atualiza todos os itens locais para `item_rejeitado` e o pedido local para `CANCELLED`.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    reason_clean = (payload.reason or "").strip()[:300] if payload else ""
    operator_tag = (current_user.name or current_user.email or "Operador").strip()

    local_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo",
    ).first()

    local_items_by_isbn: Dict[str, OrderItem] = {}
    if local_order:
        for it in (local_order.items or []):
            isbn_key = str(it.ean_isbn or "").strip()
            if isbn_key:
                local_items_by_isbn[isbn_key] = it

    def _extract_bookinfo_err(resp_obj) -> str:
        try:
            err_json = resp_obj.json()
            if isinstance(err_json, dict):
                return str(err_json.get("message") or err_json.get("error") or resp_obj.text)
            return resp_obj.text
        except Exception:
            return resp_obj.text

    reject_payload: List[Dict[str, Any]] = []
    bk_initial_status = ""
    header_refused = False
    header_refuse_note = None
    bookinfo_final_status = "RECUSADO"

    async with get_bookinfo_client(current_user.company_id, db) as client:
        try:
            # 1. Busca os itens atuais direto na Bookinfo para garantir que TODOS os ISBNs sejam rejeitados
            bk_order_items: List[Dict[str, Any]] = []
            try:
                get_resp = await client.get(f"/pedido/{order_id}")
                if get_resp.status_code == 200:
                    bk_data = get_resp.json()
                    if isinstance(bk_data, dict):
                        bk_initial_status = str(bk_data.get("status") or "").strip().upper()
                        if isinstance(bk_data.get("itens"), list):
                            bk_order_items = bk_data.get("itens") or []
            except Exception as e_get:
                logger.warning(f"[BOOKINFO CANCEL] Falha ao buscar itens na Bookinfo para {order_id} (usando itens locais): {e_get}")

            seen_isbns = set()
            for bk_it in bk_order_items:
                isbn = str(bk_it.get("isbn13") or "").strip()
                if not isbn or isbn in seen_isbns:
                    continue
                seen_isbns.add(isbn)
                loc_it = local_items_by_isbn.get(isbn)
                preco_capa = float(
                    (loc_it.price_gross if loc_it and (loc_it.price_gross or 0) > 0 else None)
                    or bk_it.get("precoCapa")
                    or bk_it.get("precoEfetivo")
                    or (loc_it.unit_price if loc_it and (loc_it.unit_price or 0) > 0 else 0.0)
                    or 0.0
                )
                desconto_efetivo = float(
                    (loc_it.partner_discount if loc_it and loc_it.partner_discount is not None else None)
                    or bk_it.get("descontoProposto")
                    or 0.0
                )
                reject_payload.append({
                    "isbn13": isbn,
                    "quantidadeEfetiva": 0,
                    "status": "ITEM_REJEITADO",
                    "descontoEfetivo": desconto_efetivo,
                    "precoCapa": round(preco_capa, 2),
                })

            # Fallback/complemento com itens locais caso GET /pedido/{id} não tenha retornado algum ISBN
            for isbn, loc_it in local_items_by_isbn.items():
                if isbn in seen_isbns:
                    continue
                seen_isbns.add(isbn)
                preco_capa = float(loc_it.price_gross or loc_it.unit_price or 0.0)
                desconto_efetivo = float(loc_it.partner_discount or 0.0)
                reject_payload.append({
                    "isbn13": isbn,
                    "quantidadeEfetiva": 0,
                    "status": "ITEM_REJEITADO",
                    "descontoEfetivo": desconto_efetivo,
                    "precoCapa": round(preco_capa, 2),
                })

            # 2. Envia a avaliação marcando TODOS os itens como ITEM_REJEITADO (quantidadeEfetiva = 0)
            if reject_payload:
                eval_resp = await client.post(f"/pedido/{order_id}/avaliacao", json=reject_payload)
                if eval_resp.status_code not in (200, 201, 204):
                    err_txt = _extract_bookinfo_err(eval_resp)
                    raise HTTPException(
                        status_code=400 if eval_resp.status_code < 500 else 502,
                        detail=(
                            f"A Bookinfo recusou a rejeição dos itens (ITEM_REJEITADO - HTTP {eval_resp.status_code}): "
                            f"{err_txt or 'Verifique se o pedido já está faturado/concluído na Bookinfo.'}"
                        ),
                    )

            # Checkpoint imediato: como a Bookinfo já aceitou ITEM_REJEITADO em todos os itens,
            # atualizamos imediatamente os itens locais no Cronuz B2B para nunca ficar dessincronizado!
            if local_order:
                local_order.subtotal = 0.0
                local_order.total = 0.0
                local_order.validated_items_partner = True
                for it in (local_order.items or []):
                    it.partner_situation = "item_rejeitado"
                    it.quantity = 0
                    it.quantity_fulfilled = 0
                    it.total_price = 0.0
                    it.sit_manual_change = True
                    it.situation_detail = "Rejeitado no cancelamento do pedido na Bookinfo"
                db.commit()

            # 3. Tenta atualizar o status do cabeçalho do pedido na Bookinfo para RECUSADO.
            # Nota operacional da Bookinfo: para pedidos ainda não processados (NOVO/RECEBIDO/AGUARDANDO_PROCESSAMENTO),
            # PUT /avaliacao/RECUSADO retorna 200. Para pedidos já PROCESSADO, a Bookinfo aceita a rejeição de todos os
            # itens via POST /avaliacao (etapa 2), mas retorna HTTP 400 "Ação inválida" no PUT /RECUSADO.
            resp = await client.put(f"/pedido/{order_id}/avaliacao/RECUSADO")
            if resp.status_code in (200, 201, 204):
                header_refused = True
                bookinfo_final_status = "RECUSADO"
            else:
                err_txt = _extract_bookinfo_err(resp)
                if reject_payload and resp.status_code in (400, 409, 422):
                    header_refused = False
                    bookinfo_final_status = bk_initial_status or "PROCESSADO"
                    header_refuse_note = (
                        f"Todos os {len(reject_payload)} item(ns) foram atualizados para ITEM_REJEITADO (qtd 0) na Bookinfo "
                        f"e no Cronuz B2B. A Bookinfo manteve o cabeçalho como {bookinfo_final_status} porque pedidos já "
                        f"processados não aceitam mudança manual para RECUSADO ({err_txt})."
                    )
                else:
                    raise HTTPException(
                        status_code=400 if resp.status_code < 500 else 502,
                        detail=(
                            f"Itens marcados como ITEM_REJEITADO, mas a Bookinfo recusou o status RECUSADO no pedido "
                            f"(HTTP {resp.status_code}): {err_txt or 'Verifique o status atual na Bookinfo.'}"
                        ),
                    )
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=502,
                detail=f"Falha ao comunicar cancelamento à API da Bookinfo: {str(e)}",
            )

    horus_warning = None
    if local_order:
        old_status = local_order.status
        local_order.status = "CANCELLED"
        reason_part = f" | Motivo: {reason_clean}" if reason_clean else ""
        header_part = (
            "e pedido marcado como RECUSADO"
            if header_refused
            else f"(cabeçalho mantido como {bookinfo_final_status} pela regra da Bookinfo)"
        )
        db.add(
            OrderLog(
                order_id=local_order.id,
                old_status=old_status,
                new_status="CANCELLED",
                note=(
                    f"Pedido cancelado na Bookinfo ({len(reject_payload)} item(ns) marcados como "
                    f"ITEM_REJEITADO {header_part}) por {operator_tag}{reason_part}"
                ),
            )
        )
        db.commit()
        if local_order.horus_pedido_venda:
            horus_warning = (
                f"Atenção: este pedido já possuía o pedido #{local_order.horus_pedido_venda} no Hórus ERP. "
                f"Caso ainda esteja em aberto no ERP, cancele-o também no Hórus."
            )

    return {
        "success": True,
        "bookinfo_status": bookinfo_final_status,
        "bookinfo_header_refused": header_refused,
        "bookinfo_note": header_refuse_note,
        "items_rejected": len(reject_payload),
        "horus_warning": horus_warning,
        "message": (
            f"Pedido cancelado na Bookinfo: {len(reject_payload)} item(ns) marcados como ITEM_REJEITADO "
            f"e status do pedido alterado para RECUSADO."
            if header_refused
            else f"Cancelamento aplicado: {len(reject_payload)} item(ns) atualizados para ITEM_REJEITADO (qtd 0) na Bookinfo e no Cronuz B2B!"
        ),
    }


@router.get("/orders/{order_id}/invoice-xml")
async def get_bookinfo_order_invoice_xml(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Retorna o XML da NF-e (em Base64), número e chave de acesso do pedido Bookinfo.
    Se ainda não estiver salvo localmente, consulta no Hórus ERP.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    local_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo"
    ).first()

    if not local_order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    if not local_order.invoice_xml and local_order.horus_pedido_venda:
        try:
            from app.integrators.horus_orders import HorusOrders
            company = db.query(Company).filter(Company.id == local_order.company_id).first()
            customer = db.query(Customer).filter(Customer.id == local_order.customer_id).first()
            cmp_settings = db.query(CompanySettings).filter(CompanySettings.company_id == local_order.company_id).first()
            cnpj_dest = (company.document if company and company.document else None) or (cmp_settings.horus_branch if cmp_settings else None)
            horus_client = HorusOrders(db, local_order.company_id)
            h_order = await horus_client.get_order(
                id_doc=customer.document if customer else None,
                id_guid=customer.id_guid if customer else None,
                cnpj_destino=cnpj_dest,
                cod_pedido_origem=None,
                cod_ped_venda=local_order.horus_pedido_venda,
                ignore_customer_context=True
            )
            await horus_client.close()
            if h_order:
                h_data = h_order[0] if isinstance(h_order, list) else h_order
                if isinstance(h_data, dict):
                    nf_data = h_data.get("NOTA_FISCAL")
                    if isinstance(nf_data, dict):
                        if nf_data.get("NRO_NOTA_FISCAL"):
                            local_order.invoice_number = str(nf_data.get("NRO_NOTA_FISCAL")).strip()
                        if nf_data.get("CHAVE_ACESSO_NFE"):
                            local_order.invoice_key = str(nf_data.get("CHAVE_ACESSO_NFE")).strip()
                        if nf_data.get("XML_Base64"):
                            local_order.invoice_xml = nf_data.get("XML_Base64")
                        db.commit()
        except Exception as e:
            print(f"[get_bookinfo_order_invoice_xml] Erro ao buscar XML no Hórus: {e}")

    if not local_order.invoice_xml:
        raise HTTPException(status_code=404, detail="XML da Nota Fiscal não localizado no Hórus para este pedido.")

    return {
        "invoice_number": local_order.invoice_number,
        "invoice_key": local_order.invoice_key,
        "invoice_xml": local_order.invoice_xml
    }


@router.post("/orders/{order_id}/send-nfe-and-complete")
async def send_bookinfo_nfe_and_complete(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Transmite o XML da Nota Fiscal (Base64) obtido no Hórus ERP para a Bookinfo
    e em seguida finaliza o pedido (status CONCLUIDO) na Bookinfo.
    Acessível ao Seller e ao Master na tela de detalhes do pedido.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    local_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo"
    ).first()

    if not local_order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado na base local.")

    if not local_order.horus_pedido_venda:
        raise HTTPException(
            status_code=400,
            detail="Este pedido ainda não possui número de pedido integrado no Hórus ERP."
        )

    # 1. Busca dados atualizados da Nota Fiscal no Hórus se necessário
    try:
        from app.integrators.horus_orders import HorusOrders
        company = db.query(Company).filter(Company.id == local_order.company_id).first()
        customer = db.query(Customer).filter(Customer.id == local_order.customer_id).first()
        cmp_settings = db.query(CompanySettings).filter(CompanySettings.company_id == local_order.company_id).first()
        cnpj_dest = (company.document if company and company.document else None) or (cmp_settings.horus_branch if cmp_settings else None)

        horus_client = HorusOrders(db, local_order.company_id)
        h_order = await horus_client.get_order(
            id_doc=customer.document if customer else None,
            id_guid=customer.id_guid if customer else None,
            cnpj_destino=cnpj_dest,
            cod_pedido_origem=None,
            cod_ped_venda=local_order.horus_pedido_venda,
            ignore_customer_context=True
        )
        await horus_client.close()

        if h_order:
            h_data = h_order[0] if isinstance(h_order, list) else h_order
            if isinstance(h_data, dict):
                nf_data = h_data.get("NOTA_FISCAL")
                if isinstance(nf_data, dict):
                    nro_nf = str(nf_data.get("NRO_NOTA_FISCAL") or "").strip()
                    chave_nfe = str(nf_data.get("CHAVE_ACESSO_NFE") or "").strip()
                    xml_b64 = nf_data.get("XML_Base64")
                    if nro_nf:
                        local_order.invoice_number = nro_nf
                    if chave_nfe:
                        local_order.invoice_key = chave_nfe
                    if xml_b64:
                        local_order.invoice_xml = xml_b64
                    db.commit()
    except Exception as e:
        print(f"[send_bookinfo_nfe_and_complete] Aviso ao consultar NF no Hórus #{local_order.horus_pedido_venda}: {e}")

    xml_base64 = local_order.invoice_xml
    nro_nf = local_order.invoice_number or ""
    chave_nfe = local_order.invoice_key or ""

    if not xml_base64:
        raise HTTPException(
            status_code=400,
            detail="Nota Fiscal com XML ainda não disponível no Hórus ERP para este pedido. Verifique se o pedido já está Faturado (FAT) com NF-e autorizada."
        )

    # 2. Envia o XML Base64 para a Bookinfo e finaliza o pedido (CONCLUIDO)
    async with get_bookinfo_client(local_order.company_id, db) as client:
        # Verifica status atual na Bookinfo
        bk_status = ""
        try:
            get_resp = await client.get(f"/pedido/{order_id}")
            if get_resp.status_code == 200:
                bk_status = str(get_resp.json().get("status") or "").strip().upper()
        except Exception:
            pass

        # Etapa A: Transmitir XML NF-e (se ainda não estiver FATURADO/CONCLUIDO ou se bookinfo_nfe_sent for False)
        if bk_status != "CONCLUIDO":
            nf_payload = {
                "base64": xml_base64,
                "tipo_arquivo": "application/xml",
                "nome_arquivo": f"NFe_{nro_nf or 'Autorizada'}.xml"
            }
            resp_nf = await client.post(
                f"/pedido/{order_id}/nota-fiscal/base64",
                json=nf_payload
            )
            if 200 <= resp_nf.status_code < 300:
                local_order.bookinfo_nfe_sent = True
                if local_order.status not in ["INVOICED", "CONCLUIDO"]:
                    local_order.status = "INVOICED"
                db.commit()
            else:
                # Se a Bookinfo já estava com status FATURADO (XML já enviado antes), prossegue para CONCLUIDO
                if bk_status == "FATURADO" or local_order.bookinfo_nfe_sent:
                    local_order.bookinfo_nfe_sent = True
                    db.commit()
                else:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Bookinfo recusou o XML da NF-e (HTTP {resp_nf.status_code}): {resp_nf.text}"
                    )

        # Etapa B: Finalizar pedido na Bookinfo (CONCLUIDO)
        resp_conc = await client.put(f"/pedido/{order_id}/avaliacao/CONCLUIDO")
        if 200 <= resp_conc.status_code < 300 or bk_status == "CONCLUIDO":
            old_st = local_order.status
            local_order.status = "CONCLUIDO"
            local_order.bookinfo_nfe_sent = True
            db.add(OrderLog(
                order_id=local_order.id,
                old_status=old_st,
                new_status="CONCLUIDO",
                note=f"XML da NF-e #{nro_nf} transmitido e pedido finalizado (CONCLUIDO) na Bookinfo."
            ))
            db.commit()
            return {
                "status": "success",
                "nfe_sent": True,
                "completed": True,
                "invoice_number": nro_nf,
                "invoice_key": chave_nfe,
                "message": f"XML da NF-e #{nro_nf} transmitido e pedido finalizado (CONCLUÍDO) na Bookinfo com sucesso!"
            }
        else:
            # XML foi enviado com sucesso, mas a transição para CONCLUIDO ainda aguarda processamento na Bookinfo
            db.add(OrderLog(
                order_id=local_order.id,
                old_status=local_order.status,
                new_status="INVOICED",
                note=f"XML da NF-e #{nro_nf} transmitido para a Bookinfo. Conclusão retornou HTTP {resp_conc.status_code}: {resp_conc.text}"
            ))
            db.commit()
            return {
                "status": "partial_success",
                "nfe_sent": True,
                "completed": False,
                "invoice_number": nro_nf,
                "invoice_key": chave_nfe,
                "message": f"XML da NF-e #{nro_nf} enviado com sucesso! A conclusão final na Bookinfo retornou: {resp_conc.text or resp_conc.status_code}"
            }

# ---------------------------------------------------------------------------
# ANALYSE ITEMS — persiste resultado da análise Horus no banco local
# ---------------------------------------------------------------------------

class UpdateSituationRequest(BaseModel):
    situation: str  # reservado_total, sem_estoque, esgotado, fora_catalogo, item_nao_comercializado, atendimento_parcial_sem_reserva

VALID_SITUATIONS = {
    "reservado_total",
    "atendimento_parcial_sem_reserva",
    "sem_estoque",
    "esgotado",
    "fora_catalogo",
    "item_nao_comercializado",
    "sem_cadastro_erp",
    "item_rejeitado",
}

@router.post("/orders/{order_id}/analyse")
async def analyse_order_items(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Analisa os itens do pedido Bookinfo consultando o Horus em bloco
    e persiste o resultado em ord_order_item (upsert por ean_isbn).
    Pode ser chamado múltiplas vezes (revalidação) — cada chamada sobrescreve
    a situação automática e registra analysed_at, mas preserva alterações manuais
    que o usuário tenha feito (sit_manual_change=True).
    """
    from datetime import datetime as dt

    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    local_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo"
    ).first()

    # Se ainda não estiver espelhado no BD local, busca na Bookinfo e espelha dinamicamente
    if not local_order:
        async with get_bookinfo_client(current_user.company_id, db) as client:
            resp = await client.get(f"/pedido/{order_id}")
            if resp.status_code != 200:
                raise HTTPException(status_code=404, detail="Pedido não localizado na Bookinfo.")
            bk_data = resp.json()
            
            cnpj_str = bk_data.get("cnpjComprador", "")
            clean_cnpj = "".join(filter(str.isdigit, str(cnpj_str)))
            customer = db.query(Customer).filter(
                Customer.document == clean_cnpj,
                Customer.company_id == current_user.company_id
            ).first()
            if not customer:
                raise HTTPException(
                    status_code=400,
                    detail=f"Cliente {bk_data.get('nomeComprador')} (CNPJ: {clean_cnpj}) não encontrado na base Cronuz. Cadastre-o primeiro."
                )

            local_order = __upsert_bookinfo_order_local(db, current_user.company_id, customer.id, bk_data)

    settings = db.query(CompanySettings).filter(
        CompanySettings.company_id == current_user.company_id
    ).first()
    if not settings or not settings.horus_url:
        raise HTTPException(status_code=400, detail="ERP Horus não configurado.")

    is_after_conference = settings.bookinfo_analysis_timing == "AFTER_CONFERENCE"

    # Pedidos com status final absoluto
    if local_order.status in ["FATURADO", "CANCELADO", "FINALIZADO"]:
        raise HTTPException(
            status_code=400,
            detail=f"Pedido em estado final ({local_order.status}). Nenhuma alteração ou reanálise é permitida."
        )

    # Se for PÓS-CONFERÊNCIA:
    if is_after_conference:
        if local_order.horus_pedido_venda:
            raise HTTPException(
                status_code=400,
                detail=f"O pedido já foi enviado ao Hórus (#{local_order.horus_pedido_venda}). Para confrontar os itens após a conferência física, utilize o botão 'Confrontar Conferência Hórus'."
            )
        if local_order.validated_items_partner:
            raise HTTPException(
                status_code=400,
                detail="Pedido já concluído na Bookinfo. Nenhuma alteração é permitida."
            )
    else:
        # Se for PRÉ-CONFERÊNCIA:
        # Só bloqueia se já foi integrado ao Hórus ERP
        if local_order.horus_pedido_venda:
            raise HTTPException(
                status_code=400,
                detail=f"Pedido já integrado ao Horus ERP (#{local_order.horus_pedido_venda}). Análise bloqueada."
            )

    # 1. Busca itens na Bookinfo
    async with get_bookinfo_client(current_user.company_id, db) as client:
        try:
            response = await client.get(f"/pedido/{order_id}")
            response.raise_for_status()
            bookinfo_order = response.json()
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Erro ao buscar pedido na Bookinfo: {str(e)}")

    items = bookinfo_order.get("itens", [])
    if not items:
        raise HTTPException(status_code=400, detail="Pedido não possui itens.")

    # 2. Consulta em bloco no Horus (Busca_AcervoB2B)
    horus_client = HorusProducts(db=db, company_id=current_user.company_id)
    cnpj = bookinfo_order.get("cnpjComprador", "0")
    id_doc, id_guid = await _get_horus_customer_context(db, current_user.company_id, cnpj, settings)
    
    if not id_guid:
        raise HTTPException(
            status_code=400,
            detail="Cliente não possui ID GUID do Horus. Por favor, certifique-se de que o cliente está cadastrado e ativo no Horus ERP antes de analisar os itens."
        )

    isbns_payload = [{"BARRAS_ISBN": item.get("isbn13")} for item in items if item.get("isbn13")]

    try:
        horus_res = await horus_client.busca_acervo_b2b(
            id_doc=id_doc,
            id_guid=id_guid,
            isbns=isbns_payload,
            limit=5000
        )
        horus_items = horus_res if isinstance(horus_res, list) else []
        if isinstance(horus_res, dict):
            if "itens" in horus_res:
                horus_items = horus_res["itens"]
            elif "COD_ITEM" in horus_res:
                horus_items = [horus_res]
    except Exception as e:
        import traceback as _tb
        _err_detail = f"Falha ao consultar Horus: {str(e)}"
        _err_trace  = _tb.format_exc()
        print(f"[analyse] {_err_detail}\n{_err_trace}")
        raise HTTPException(
            status_code=502,
            detail=f"{_err_detail}\n\nTraceback:\n{_err_trace}"
        )


    # Monta dicionário ISBN → produto Horus
    horus_map: dict = {}
    for hi in horus_items:
        isbn_key = str(hi.get("COD_BARRA_ITEM") or hi.get("BARRAS_ISBN") or "")
        if isbn_key:
            horus_map[isbn_key] = hi

    # 3. Processa situação e faz upsert em ord_order_item
    analysed_count = 0
    results = []
    now = dt.utcnow()

    for req_item in items:
        isbn = str(req_item.get("isbn13", "") or "")
        if not isbn:
            continue

        req_qty      = int(req_item.get("quantidade", 0))
        req_discount = float(req_item.get("descontoProposto", 0.0))
        partner_item_id = str(req_item.get("id") or "")

        hr = horus_map.get(isbn)

        # --- processSituation com Regras Comerciais Flexíveis ---
        min_buffer = getattr(settings, "bookinfo_min_stock_buffer", 0) or 0
        block_consign_low = getattr(settings, "bookinfo_block_consign_low_stock", False)
        consign_threshold = getattr(settings, "bookinfo_consign_low_stock_threshold", 5) or 5
        allow_partial = getattr(settings, "bookinfo_allow_partial_fulfill", True)
        is_consign = (local_order.type_order == "C")

        if hr is None:
            auto_situation = "sem_cadastro_erp"
            detail         = "Item não localizado no catálogo do ERP Hórus"
            avail_qty      = 0
            price_gross    = 0.0
            disc_allowed   = 0.0
            has_erp_reg    = False
        else:
            has_erp_reg = True
            avail_qty   = int(hr.get("SALDO_DISPONIVEL", 0) or 0)
            price_gross = float(str(hr.get("VLR_CAPA", 0) or 0).replace(",", "."))
            disc_allowed = float(str(hr.get("VLR_DESC_CLI", 0) or 0).replace(",", "."))
            sit_item    = hr.get("SITUACAO_ITEM", "")

            if sit_item == "FE":
                auto_situation = "esgotado"
                detail = "esgotado"
            elif sit_item == "FC":
                auto_situation = "fora_catalogo"
                detail = "fora de catálogo"
            else:
                details_list = []
                if min_buffer > 0:
                    details_list.append(f"buffer mín {min_buffer}")

                if req_discount > disc_allowed:
                    details_list.append("divergência de desconto")

                effective_stock = max(0, avail_qty - min_buffer)

                # Regra: se quantidade pedida <= 0, classifica como sem_estoque
                if req_qty <= 0:
                    auto_situation = "sem_estoque"
                    details_list.append("quantidade pedida zerada (0 un)")
                elif is_consign and block_consign_low and avail_qty <= consign_threshold:
                    auto_situation = "sem_estoque"
                    details_list.append(f"consignação retida (estoque crítico {avail_qty} un)")
                elif effective_stock >= req_qty:
                    auto_situation = "reservado_total"
                    details_list.append("disponível")
                elif effective_stock > 0 and allow_partial:
                    auto_situation = "atendimento_parcial_sem_reserva"
                    details_list.append(f"atendimento parcial ({effective_stock}/{req_qty})")
                else:
                    auto_situation = "sem_estoque"
                    details_list.append("sem estoque livre")
                detail = "; ".join(details_list)

        # Saldo consignado do cliente no Horus (campo REMESSA)
        try:
            remessa_raw = hr.get("REMESSA") if hr else None
            consigned_bal = int(float(str(remessa_raw).replace(',', '.'))) if remessa_raw else 0
        except (ValueError, TypeError):
            consigned_bal = 0

        # Upsert: busca pelo isbn + order_id
        existing_item = db.query(OrderItem).filter(
            OrderItem.order_id == local_order.id,
            OrderItem.ean_isbn == isbn
        ).first()

        if existing_item:
            # Preserva situação manual — só sobrescreve se não foi alterado manualmente
            if not existing_item.sit_manual_change:
                existing_item.partner_situation = auto_situation
                existing_item.situation_detail  = detail
            existing_item.available_qty    = avail_qty
            existing_item.price_gross      = price_gross
            existing_item.discount_allowed = disc_allowed
            existing_item.partner_discount = req_discount
            existing_item.partner_item_id  = partner_item_id
            existing_item.consigned_balance = consigned_bal
            existing_item.has_erp_registration = has_erp_reg
            existing_item.analysed_at      = now
            existing_item.quantity_requested = req_qty
            # Atualiza nome/editora se vier do Horus
            if hr:
                existing_item.name  = hr.get("NOM_ITEM") or existing_item.name
                existing_item.brand = hr.get("NOM_EDITORA") or existing_item.brand
        else:
            title = (hr.get("NOM_ITEM") if hr else None) or req_item.get("titulo") or "ND"
            brand = (hr.get("NOM_EDITORA") if hr else None) or "ND"
            existing_item = OrderItem(
                order_id          = local_order.id,
                ean_isbn          = isbn,
                name              = title,
                brand             = brand,
                quantity          = req_qty,
                quantity_requested= req_qty,
                quantity_fulfilled= 0,
                unit_price        = 0.0,
                total_price       = 0.0,
                partner_situation = auto_situation,
                situation_detail  = detail,
                available_qty     = avail_qty,
                price_gross       = price_gross,
                discount_allowed  = disc_allowed,
                partner_discount  = req_discount,
                sit_manual_change = False,
                has_erp_registration = has_erp_reg,
                partner_item_id   = partner_item_id,
                consigned_balance = consigned_bal,
                analysed_at       = now,
            )
            db.add(existing_item)

        analysed_count += 1
        results.append({
            "id": existing_item.id,
            "ean_isbn": isbn,
            "isbn13": isbn,
            "name": existing_item.name,
            "brand": existing_item.brand,
            "qty_requested": req_qty,
            "quantity_requested": req_qty,
            "quantity": existing_item.quantity,
            "quantity_fulfilled": existing_item.quantity_fulfilled,
            "available_qty": avail_qty,
            "consigned_balance": consigned_bal,
            "price_gross": price_gross,
            "discount_allowed": float(disc_allowed),
            "partner_discount": float(req_discount),
            "partner_situation": existing_item.partner_situation,
            "situation_detail": detail,
            "sit_manual_change": existing_item.sit_manual_change,
            "has_erp_registration": has_erp_reg,
            "analysed_at": now.isoformat(),
        })

    # 4. Marca pedido como analisado e registra log
    local_order.validated_items_erp = True
    local_order.updated_at = now

    # Se for Pré-Conferência e ainda não tiver sido enviado ao Hórus:
    # A reavaliação reabre o pedido para permitir reprocessamento na Bookinfo com os novos dados
    if not is_after_conference and not local_order.horus_pedido_venda:
        local_order.validated_items_partner = False
        if local_order.status == "PROCESSADO":
            local_order.status = "ANALISADO"

    # Log de análise
    log_entry = OrderLog(
        order_id   = local_order.id,
        old_status = local_order.status,
        new_status = local_order.status,
        note       = f"Análise Horus executada: {analysed_count} item(ns) processado(s)."
    )
    db.add(log_entry)
    db.commit()

    # Resumo por situação
    summary: dict = {}
    for r in results:
        sit = r["partner_situation"]
        summary[sit] = summary.get(sit, 0) + 1

    return {
        "error": False,
        "analysed": analysed_count,
        "summary": summary,
        "items": results,
    }


@router.patch("/orders/{order_id}/items/{item_id}/situation")
async def update_item_situation(
    order_id: str,
    item_id: int,
    payload: UpdateSituationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Permite ao usuário alterar manualmente a situação de um item.
    Marca sit_manual_change=True para preservar em próximas revalidações.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    if payload.situation not in VALID_SITUATIONS:
        raise HTTPException(status_code=400, detail=f"Situação inválida: {payload.situation}")

    local_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo"
    ).first()

    if not local_order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    is_after_conference = settings and settings.bookinfo_analysis_timing == "AFTER_CONFERENCE"

    # Se já faturado ou cancelado, bloqueia
    if local_order.status in ["FATURADO", "CANCELADO", "FINALIZADO"]:
        raise HTTPException(status_code=400, detail="Este pedido já foi finalizado. Alterações manuais estão bloqueadas.")

    if is_after_conference:
        if local_order.validated_items_partner:
            raise HTTPException(status_code=400, detail="Este pedido já foi finalizado e processado na Bookinfo. Alterações manuais estão bloqueadas.")
    else:
        if local_order.horus_pedido_venda:
            raise HTTPException(status_code=400, detail="Pedido já integrado ao Horus ERP. Alterações bloqueadas.")

    item = db.query(OrderItem).filter(
        OrderItem.id == item_id,
        OrderItem.order_id == local_order.id
    ).first()

    if not item:
        raise HTTPException(status_code=404, detail="Item não encontrado.")

    old_situation = item.partner_situation
    item.partner_situation  = payload.situation
    item.sit_manual_change  = True
    item.situation_detail   = (item.situation_detail or "") + f"; alterado manualmente de '{old_situation}' para '{payload.situation}'"
    db.commit()

    return {
        "error": False,
        "message": "Situação atualizada com sucesso.",
        "item_id": item_id,
        "old_situation": old_situation,
        "new_situation": payload.situation,
    }


# ── Módulo: Alterar Pedido Origem (Bookinfo) — Pesquisa 100% via API Hórus (Busca_AcervoB2B) ──

def _parse_horus_num(val: Any) -> float:
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except Exception:
        return 0.0


def _classify_item_stock(qty_req: int, avail_qty: int, min_buffer: int = 0, allow_partial: bool = True) -> tuple[str, int, str]:
    effective_stock = max(0, int(avail_qty or 0) - max(0, int(min_buffer or 0)))
    if effective_stock >= qty_req:
        return "reservado_total", qty_req, "Estoque disponível no Hórus"
    if effective_stock > 0 and allow_partial:
        return "atendimento_parcial_sem_reserva", effective_stock, f"Atendimento parcial ({effective_stock} de {qty_req} disponíveis)"
    return "sem_estoque", 0, "Sem estoque disponível no Hórus"


def _recalculate_local_order_totals(db: Session, local_order: Order) -> float:
    all_items = db.query(OrderItem).filter(OrderItem.order_id == local_order.id).all()
    total = 0.0
    cut_sits = {"sem_estoque", "esgotado", "fora_catalogo", "item_nao_comercializado", "item_rejeitado", "sem_cadastro_erp"}
    for it in all_items:
        sit = str(it.partner_situation or "").lower()
        if sit in cut_sits:
            continue
        total += float(it.total_price or 0.0)
    total_r = round(total, 2)
    local_order.subtotal = total_r
    local_order.total = total_r
    return total_r


class AddBookinfoOriginItemRequest(BaseModel):
    isbn13: str
    quantity: int = 1
    partner_discount: Optional[float] = None
    name: Optional[str] = None
    brand: Optional[str] = None
    price_gross: Optional[float] = None
    discount_allowed: Optional[float] = None
    available_qty: Optional[int] = None
    consigned_balance: Optional[int] = None


class EditBookinfoOriginItemRequest(BaseModel):
    quantity: Optional[int] = None
    partner_discount: Optional[float] = None


@router.get("/orders/{order_id}/horus-catalog-search")
async def search_horus_catalog_for_bookinfo_order(
    order_id: str,
    q: str = Query(..., min_length=2),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Pesquisa itens no catálogo do Hórus ERP 100% via API REST (`Busca_AcervoB2B` — mesmo motor
    do Storefront B2B), retornando Preço Capa, Desconto Padrão do Cliente (`VLR_DESC_CLI`) e Saldo Disponível.
    Requer módulo `bookinfo_allow_edit_origin_order` ativo para a empresa.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    if not settings or not getattr(settings, "bookinfo_allow_edit_origin_order", False):
        raise HTTPException(
            status_code=403,
            detail="O módulo 'Alterar Pedido Origem (Bookinfo)' não está habilitado para esta empresa.",
        )
    if not settings.horus_url:
        raise HTTPException(status_code=400, detail="API do Hórus ERP não configurada para esta empresa.")

    local_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo",
    ).first()

    customer_cnpj = ""
    if local_order and local_order.customer_id:
        cust = db.query(Customer).filter(Customer.id == local_order.customer_id).first()
        if cust and cust.document:
            customer_cnpj = cust.document

    if not customer_cnpj:
        async with get_bookinfo_client(current_user.company_id, db) as bk_client:
            bk_resp = await bk_client.get(f"/pedido/{order_id}")
            if bk_resp.status_code == 200:
                customer_cnpj = str(bk_resp.json().get("cnpjComprador") or "")

    id_doc, id_guid = await _get_horus_customer_context(db, current_user.company_id, customer_cnpj, settings)
    if not id_guid:
        raise HTTPException(
            status_code=400,
            detail="Cliente sem vínculo/ID_GUID no Hórus ERP. Vincule o cliente primeiro antes de pesquisar itens.",
        )

    term_clean = q.strip()
    digits_only = "".join(filter(str.isdigit, term_clean))
    is_isbn_like = bool(digits_only) and len(digits_only) >= 8 and digits_only == term_clean.replace("-", "").replace(" ", "")

    horus_prod = HorusProducts(db, current_user.company_id)
    try:
        if is_isbn_like:
            raw = await horus_prod.busca_acervo_b2b(
                id_doc=id_doc,
                id_guid=id_guid,
                term=digits_only,
                search_option="BARRAS_ISBN",
                limit=limit,
            )
        else:
            raw = await horus_prod.busca_acervo_b2b(
                id_doc=id_doc,
                id_guid=id_guid,
                term=term_clean,
                search_option="NOM_ITEM",
                limit=limit,
            )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Erro ao pesquisar acervo na API do Hórus: {str(e)}")
    finally:
        await horus_prod.close()

    rows = raw if isinstance(raw, list) else ([raw] if isinstance(raw, dict) else [])
    results = []
    for row in rows:
        if not isinstance(row, dict) or row.get("Falha"):
            continue
        isbn = str(row.get("BARRAS_ISBN") or row.get("COD_BARRA_ITEM") or row.get("ISBN") or "").strip()
        if not isbn:
            continue
        gross = _parse_horus_num(row.get("VLR_CAPA") or row.get("VLR_PRECO_CAPA") or row.get("PRECO_CAPA"))
        disc_cli = _parse_horus_num(row.get("VLR_DESC_CLI") or row.get("PER_DESCONTO") or row.get("DESCONTO"))
        if disc_cli <= 0 and gross > 0:
            vlr_liq_api = _parse_horus_num(row.get("VLR_LIQUIDO"))
            if 0 < vlr_liq_api < gross:
                disc_cli = round((1.0 - (vlr_liq_api / gross)) * 100.0, 2)
        net_price = round(gross * (1.0 - (disc_cli / 100.0)), 2) if gross > 0 else 0.0
        avail = int(_parse_horus_num(row.get("SALDO_DISPONIVEL") or row.get("QTD_SALDO") or 0))
        consig = int(_parse_horus_num(row.get("REMESSA") or row.get("SALDO_CONSIGNADO") or 0))

        results.append({
            "cod_item": row.get("COD_ITEM"),
            "isbn13": isbn,
            "name": str(row.get("NOM_ITEM") or row.get("TITULO") or f"ISBN {isbn}").strip(),
            "brand": str(row.get("NOM_EDITORA") or row.get("EDITORA") or "").strip(),
            "price_gross": round(gross, 2),
            "discount_allowed": round(disc_cli, 2),
            "price_net": net_price,
            "available_qty": max(0, avail),
            "consigned_balance": max(0, consig),
        })

    return {"items": results, "total": len(results)}


@router.post("/orders/{order_id}/items/add")
async def add_item_to_bookinfo_origin_order(
    order_id: str,
    payload: AddBookinfoOriginItemRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Adiciona um novo item ao pedido Bookinfo (ou soma quantidade se o ISBN já existir),
    usando dados e desconto padrão do cliente via API REST do Hórus (`Busca_AcervoB2B`),
    com suporte a desconto manual e rastreamento explícito Original vs. Manual.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    if not settings or not getattr(settings, "bookinfo_allow_edit_origin_order", False):
        raise HTTPException(
            status_code=403,
            detail="O módulo 'Alterar Pedido Origem (Bookinfo)' não está habilitado para esta empresa.",
        )

    local_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo",
    ).first()
    if not local_order:
        raise HTTPException(
            status_code=400,
            detail="Receba ou analise o pedido primeiro para criar o espelho local antes de adicionar itens.",
        )
    if local_order.horus_pedido_venda:
        raise HTTPException(status_code=400, detail="Pedido já enviado ao Hórus ERP. Alterações bloqueadas.")
    if str(local_order.status or "").upper() in ("CANCELLED", "CANCELADO", "FATURADO", "CONCLUIDO"):
        raise HTTPException(status_code=400, detail="Pedido já encerrado/cancelado. Não é possível adicionar itens.")

    isbn_clean = "".join(filter(str.isdigit, str(payload.isbn13 or ""))) or str(payload.isbn13 or "").strip()
    if not isbn_clean:
        raise HTTPException(status_code=400, detail="ISBN inválido.")
    qty_add = int(payload.quantity or 0)
    if qty_add < 1:
        raise HTTPException(status_code=400, detail="A quantidade deve ser maior ou igual a 1.")

    # Busca dados oficiais na API do Hórus caso algum campo não tenha vindo preenchido
    item_name = (payload.name or "").strip()
    item_brand = (payload.brand or "").strip()
    price_gross = float(payload.price_gross or 0.0)
    discount_allowed = float(payload.discount_allowed or 0.0)
    avail_qty = int(payload.available_qty) if payload.available_qty is not None else None
    consig_bal = int(payload.consigned_balance or 0)

    if price_gross <= 0 or avail_qty is None or not item_name:
        cust = db.query(Customer).filter(Customer.id == local_order.customer_id).first() if local_order.customer_id else None
        id_doc, id_guid = await _get_horus_customer_context(
            db, current_user.company_id, cust.document if cust else "", settings
        )
        if id_guid and settings.horus_url:
            horus_prod = HorusProducts(db, current_user.company_id)
            try:
                raw = await horus_prod.busca_acervo_b2b(
                    id_doc=id_doc,
                    id_guid=id_guid,
                    term=isbn_clean,
                    search_option="BARRAS_ISBN",
                    limit=5,
                )
                rows = raw if isinstance(raw, list) else ([raw] if isinstance(raw, dict) else [])
                match_row = next((r for r in rows if isinstance(r, dict) and not r.get("Falha")), None)
                if match_row:
                    item_name = item_name or str(match_row.get("NOM_ITEM") or f"ISBN {isbn_clean}").strip()
                    item_brand = item_brand or str(match_row.get("NOM_EDITORA") or "").strip()
                    if price_gross <= 0:
                        price_gross = round(_parse_horus_num(match_row.get("VLR_CAPA")), 2)
                    if discount_allowed <= 0:
                        discount_allowed = round(_parse_horus_num(match_row.get("VLR_DESC_CLI")), 2)
                    if avail_qty is None:
                        avail_qty = max(0, int(_parse_horus_num(match_row.get("SALDO_DISPONIVEL"))))
                    consig_bal = max(0, int(_parse_horus_num(match_row.get("REMESSA") or match_row.get("SALDO_CONSIGNADO") or 0)))
            finally:
                await horus_prod.close()

    avail_qty = max(0, int(avail_qty or 0))
    chosen_discount = (
        round(float(payload.partner_discount), 2)
        if payload.partner_discount is not None
        else round(discount_allowed, 2)
    )
    if chosen_discount < 0 or chosen_discount > 100:
        raise HTTPException(status_code=400, detail="Desconto deve estar entre 0% e 100%.")

    min_buffer = int(getattr(settings, "bookinfo_min_stock_buffer", 0) or 0)
    allow_partial = bool(getattr(settings, "bookinfo_allow_partial_fulfill", True))
    operator_tag = (current_user.name or current_user.email or "Operador").strip()

    existing_item = db.query(OrderItem).filter(
        OrderItem.order_id == local_order.id,
        OrderItem.ean_isbn == isbn_clean,
    ).first()

    if existing_item:
        if existing_item.original_quantity_requested is None and not getattr(existing_item, "is_manual_added", False):
            existing_item.original_quantity_requested = int(existing_item.quantity_requested or 0)
        if payload.partner_discount is not None and existing_item.original_partner_discount is None and not getattr(existing_item, "is_manual_added", False):
            existing_item.original_partner_discount = float(existing_item.partner_discount or 0.0)

        old_qty = int(existing_item.quantity_requested or 0)
        new_qty = old_qty + qty_add
        existing_item.quantity_requested = new_qty
        if price_gross > 0:
            existing_item.price_gross = price_gross
        if discount_allowed > 0:
            existing_item.discount_allowed = discount_allowed
        if payload.partner_discount is not None:
            existing_item.partner_discount = chosen_discount
        existing_item.available_qty = avail_qty

        sit, fulf_qty, sit_desc = _classify_item_stock(new_qty, avail_qty, min_buffer, allow_partial)
        eff_gross = float(existing_item.price_gross or 0.0)
        eff_disc = float(existing_item.partner_discount or 0.0)
        unit_net = round(eff_gross * (1.0 - (eff_disc / 100.0)), 2) if eff_gross > 0 else float(existing_item.unit_price or 0.0)

        existing_item.partner_situation = sit
        existing_item.quantity = fulf_qty
        existing_item.quantity_fulfilled = fulf_qty
        existing_item.unit_price = unit_net
        existing_item.total_price = round(unit_net * fulf_qty, 2)
        existing_item.manual_edited = True
        existing_item.sit_manual_change = True
        existing_item.situation_detail = f"Quantidade acrescida manualmente ({old_qty} → {new_qty}) por {operator_tag} | {sit_desc}"
        existing_item.analysed_at = datetime.utcnow()
        target_item = existing_item
        log_note = f"Alteração pedido origem: ISBN {isbn_clean} teve quantidade aumentada de {old_qty} para {new_qty} (desc. {eff_disc:.2f}%) por {operator_tag}."
        action_type = "incremented"
    else:
        sit, fulf_qty, sit_desc = _classify_item_stock(qty_add, avail_qty, min_buffer, allow_partial)
        unit_net = round(price_gross * (1.0 - (chosen_discount / 100.0)), 2) if price_gross > 0 else 0.0
        target_item = OrderItem(
            order_id=local_order.id,
            ean_isbn=isbn_clean,
            name=item_name or f"ISBN {isbn_clean}",
            brand=item_brand or None,
            quantity=fulf_qty,
            quantity_requested=qty_add,
            quantity_fulfilled=fulf_qty,
            available_qty=avail_qty,
            price_gross=price_gross,
            unit_price=unit_net,
            total_price=round(unit_net * fulf_qty, 2),
            discount_allowed=discount_allowed,
            partner_discount=chosen_discount,
            partner_situation=sit,
            situation_detail=f"Adicionado manualmente via API Hórus por {operator_tag} | {sit_desc}",
            sit_manual_change=True,
            has_erp_registration=True,
            partner_item_id=None,
            consigned_balance=consig_bal,
            analysed_at=datetime.utcnow(),
            is_manual_added=True,
            manual_edited=True,
            original_quantity_requested=0,
            original_partner_discount=None,
        )
        db.add(target_item)
        log_note = (
            f"Alteração pedido origem: item ISBN {isbn_clean} ({target_item.name}) adicionado manualmente "
            f"(qtd {qty_add}, desc. {chosen_discount:.2f}%, padrão Hórus {discount_allowed:.2f}%) por {operator_tag}."
        )
        action_type = "added"

    # Se já havia sido processado na Bookinfo, sinaliza pendente de reprocessamento
    if local_order.validated_items_partner:
        local_order.validated_items_partner = False

    db.flush()
    _recalculate_local_order_totals(db, local_order)
    db.add(
        OrderLog(
            order_id=local_order.id,
            old_status=local_order.status,
            new_status=local_order.status,
            note=log_note,
        )
    )
    db.commit()
    db.refresh(target_item)

    return {
        "success": True,
        "action": action_type,
        "message": (
            f"Item '{target_item.name}' adicionado ao pedido com sucesso!"
            if action_type == "added"
            else f"Quantidade de '{target_item.name}' atualizada para {target_item.quantity_requested} un!"
        ),
        "item_id": target_item.id,
    }


@router.patch("/orders/{order_id}/items/{item_id}/edit")
async def edit_bookinfo_origin_item(
    order_id: str,
    item_id: int,
    payload: EditBookinfoOriginItemRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Permite alterar quantidade e/ou desconto de um item do pedido Bookinfo (guardando os valores
    originais em original_quantity_requested e original_partner_discount para auditoria).
    Requer módulo `bookinfo_allow_edit_origin_order` ativo.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    if not settings or not getattr(settings, "bookinfo_allow_edit_origin_order", False):
        raise HTTPException(
            status_code=403,
            detail="O módulo 'Alterar Pedido Origem (Bookinfo)' não está habilitado para esta empresa.",
        )

    local_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo",
    ).first()
    if not local_order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
    if local_order.horus_pedido_venda:
        raise HTTPException(status_code=400, detail="Pedido já integrado ao Hórus ERP. Alterações bloqueadas.")
    if str(local_order.status or "").upper() in ("CANCELLED", "CANCELADO", "FATURADO", "CONCLUIDO"):
        raise HTTPException(status_code=400, detail="Pedido já encerrado/cancelado. Alterações bloqueadas.")

    item = db.query(OrderItem).filter(
        OrderItem.id == item_id,
        OrderItem.order_id == local_order.id,
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item não encontrado.")

    changes = []
    operator_tag = (current_user.name or current_user.email or "Operador").strip()

    if payload.quantity is not None:
        new_qty = int(payload.quantity)
        if new_qty < 1:
            raise HTTPException(status_code=400, detail="A quantidade deve ser no mínimo 1.")
        old_qty = int(item.quantity_requested or 0)
        if new_qty != old_qty:
            if item.original_quantity_requested is None and not getattr(item, "is_manual_added", False):
                item.original_quantity_requested = old_qty
            item.quantity_requested = new_qty
            min_buffer = int(getattr(settings, "bookinfo_min_stock_buffer", 0) or 0)
            allow_partial = bool(getattr(settings, "bookinfo_allow_partial_fulfill", True))
            sit, fulf_qty, _ = _classify_item_stock(new_qty, int(item.available_qty or 0), min_buffer, allow_partial)
            item.partner_situation = sit
            item.quantity = fulf_qty
            item.quantity_fulfilled = fulf_qty
            item.manual_edited = True
            item.sit_manual_change = True
            changes.append(f"Qtd {old_qty}→{new_qty}")

    if payload.partner_discount is not None:
        new_disc = round(float(payload.partner_discount), 2)
        if new_disc < 0 or new_disc > 100:
            raise HTTPException(status_code=400, detail="Desconto deve estar entre 0% e 100%.")
        old_disc = round(float(item.partner_discount or 0.0), 2)
        if abs(new_disc - old_disc) > 0.001:
            if item.original_partner_discount is None and not getattr(item, "is_manual_added", False):
                item.original_partner_discount = old_disc
            item.partner_discount = new_disc
            item.manual_edited = True
            changes.append(f"Desc {old_disc:.2f}%→{new_disc:.2f}%")

    if not changes:
        return {"success": True, "message": "Nenhuma alteração aplicada.", "item_id": item.id}

    eff_gross = float(item.price_gross or 0.0)
    eff_disc = float(item.partner_discount or 0.0)
    unit_net = round(eff_gross * (1.0 - (eff_disc / 100.0)), 2) if eff_gross > 0 else float(item.unit_price or 0.0)
    eff_qty = int(item.quantity_fulfilled if item.quantity_fulfilled is not None else item.quantity or 0)
    item.unit_price = unit_net
    item.total_price = round(unit_net * eff_qty, 2)
    item.situation_detail = f"Alterado manualmente ({', '.join(changes)}) por {operator_tag}"

    if local_order.validated_items_partner:
        local_order.validated_items_partner = False

    _recalculate_local_order_totals(db, local_order)
    db.add(
        OrderLog(
            order_id=local_order.id,
            old_status=local_order.status,
            new_status=local_order.status,
            note=f"Alteração pedido origem: ISBN {item.ean_isbn} ({', '.join(changes)}) por {operator_tag}.",
        )
    )
    db.commit()
    db.refresh(item)

    return {
        "success": True,
        "message": f"Item atualizado ({', '.join(changes)}) com sucesso!",
        "item_id": item.id,
        "quantity_requested": item.quantity_requested,
        "partner_discount": float(item.partner_discount or 0.0),
        "partner_situation": item.partner_situation,
    }


@router.delete("/orders/{order_id}/items/{item_id}")
async def remove_manual_bookinfo_origin_item(
    order_id: str,
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Remove um item adicionado manualmente (nunca remove itens originais vindos da Bookinfo).
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    if not settings or not getattr(settings, "bookinfo_allow_edit_origin_order", False):
        raise HTTPException(status_code=403, detail="Módulo 'Alterar Pedido Origem (Bookinfo)' não habilitado.")

    local_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo",
    ).first()
    if not local_order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
    if local_order.horus_pedido_venda:
        raise HTTPException(status_code=400, detail="Pedido já integrado ao Hórus ERP. Remoção bloqueada.")

    item = db.query(OrderItem).filter(
        OrderItem.id == item_id,
        OrderItem.order_id == local_order.id,
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item não encontrado.")
    if not getattr(item, "is_manual_added", False):
        raise HTTPException(
            status_code=400,
            detail="Itens originais da Bookinfo não podem ser excluídos — altere a situação para Rejeitado/Sem Estoque se necessário.",
        )

    isbn_rem = item.ean_isbn
    name_rem = item.name
    operator_tag = (current_user.name or current_user.email or "Operador").strip()
    db.delete(item)
    db.flush()
    _recalculate_local_order_totals(db, local_order)
    db.add(
        OrderLog(
            order_id=local_order.id,
            old_status=local_order.status,
            new_status=local_order.status,
            note=f"Item adicionado manualmente removido: ISBN {isbn_rem} ({name_rem}) por {operator_tag}.",
        )
    )
    db.commit()
    return {"success": True, "message": f"Item '{name_rem}' removido do pedido."}


@router.post("/orders/{order_id}/analyse-post-conference")
async def analyse_order_post_conference(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Executa a análise de itens PÓS-CONFERÊNCIA e PÓS-FATURAMENTO no Horus ERP:
    Confronta os itens solicitados pela Bookinfo com os itens efetivamente conferidos e faturados no ERP.
    - Se o item foi conferido/atendido no retorno do Hórus (fulfilled_qty > 0), atualiza para
      reservado_total (se integral) ou atendimento_parcial_sem_reserva (se parcial).
    - Se não foi conferido/atendido (fulfilled_qty == 0), mantém a classificação do catálogo
      (ex: fora_catalogo, esgotado, sem_estoque, sem_cadastro_erp) ou altera para sem_estoque
      caso estivesse anteriormente previsto como disponível.
    """
    from datetime import datetime as dt
    from app.integrators.horus_orders import HorusOrders
    from app.models.product import Product

    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    local_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo"
    ).first()

    if not local_order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    if not local_order.horus_pedido_venda:
        raise HTTPException(
            status_code=400,
            detail="Para realizar a análise pós-conferência, o pedido precisa ter sido previamente enviado ao Horus ERP (código de pedido de venda pendente)."
        )

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    if not settings or not settings.horus_url:
        raise HTTPException(status_code=400, detail="ERP Horus não configurado para esta empresa.")

    # Se os itens ainda não passaram pela análise preliminar de catálogo (ou não têm preço/situação inicial),
    # roda _auto_analyse_items primeiro para garantir que fora_catalogo / esgotado / preços estejam preenchidos.
    if not local_order.items or any(it.partner_situation is None or float(it.price_gross or 0) == 0 for it in local_order.items):
        try:
            await _auto_analyse_items(local_order, settings, db)
            db.refresh(local_order)
        except Exception as _pre_err:
            print(f"[analyse-post-conference] Aviso ao carregar análise de catálogo preliminar: {_pre_err}")

    horus_orders = HorusOrders(db=db, company_id=current_user.company_id)
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    customer = db.query(Customer).filter(Customer.id == local_order.customer_id).first()

    # 0. Verifica o status do pedido no Horus (deve ser LFT ou FAT para confirmar conferência física)
    horus_status = ""
    try:
        raw_h_order = await horus_orders.get_order(
            id_doc=customer.document if customer else None,
            id_guid=customer.id_guid if customer else None,
            cnpj_destino=company.document if company else None,
            cod_pedido_origem=None,
            cod_ped_venda=local_order.horus_pedido_venda,
            ignore_customer_context=True
        )
        if raw_h_order:
            h_data = raw_h_order[0] if isinstance(raw_h_order, list) else raw_h_order
            if isinstance(h_data, dict):
                horus_status = (h_data.get("STATUS_PEDIDO_VENDA") or h_data.get("STATUS_PEDIDO") or "").strip().upper()
    except Exception as e:
        print(f"[analyse-post-conference] Aviso ao consultar status do pedido no Horus: {e}")

    if horus_status not in ["LFT", "FAT"]:
        await horus_orders.close()
        status_label = horus_status if horus_status else "Em Digitação/Expedição"
        raise HTTPException(
            status_code=400,
            detail=f"O pedido #{local_order.horus_pedido_venda} ainda não concluiu a conferência física no ERP Hórus (Status atual: '{status_label}'). A análise pós-conferência só pode ser finalizada após o pedido atingir o status LFT (Liberado Faturamento) ou FAT (Faturado)."
        )

    # 1. Consulta itens faturados/conferidos no Horus
    horus_items_list = []
    try:
        raw_items = await horus_orders.get_order_items(local_order.horus_pedido_venda, limit=5000)
        if raw_items and isinstance(raw_items, list):
            horus_items_list = raw_items
    except Exception as e:
        print(f"[analyse-post-conference] Erro ao buscar itens do pedido no Horus: {e}")
    finally:
        await horus_orders.close()

    # Monta mapa de itens do Horus por todos os campos possíveis de código de barras / ISBN
    horus_items_map: Dict[str, dict] = {}
    for h_it in horus_items_list:
        if not isinstance(h_it, dict) or h_it.get("Falha"):
            continue
        for key_field in ("BARRAS_ISBN", "COD_BARRA_ITEM", "COD_BARRA_ITEM_ALT", "COD_ISBN_ITEM"):
            val = str(h_it.get(key_field) or "").strip()
            if val and val not in ("0", "0000000000", "None"):
                horus_items_map[val] = h_it

    now = dt.utcnow()
    results = []
    summary: Dict[str, int] = {}
    non_stock_cut_situations = {
        "fora_catalogo",
        "esgotado",
        "item_nao_comercializado",
        "sem_cadastro_erp",
        "item_rejeitado",
        "sem_estoque",
    }

    for item in local_order.items:
        isbn = (item.ean_isbn or item.sku or "").strip()
        h_match = horus_items_map.get(isbn)
        req_qty = int(item.quantity_requested or item.quantity or 0)
        prev_sit = (item.partner_situation or "").strip().lower()

        if h_match:
            item.has_erp_registration = True
            # Extrai quantidade efetivamente conferida/atendida no Horus (NUNCA faz fallback para QT_PEDIDA quando QTD_ATENDIDA == 0)
            raw_atendida = h_match.get("QTD_ATENDIDA")
            if raw_atendida is None:
                raw_atendida = h_match.get("QTD_FATURADA")
            try:
                fulfilled_qty = int(float(str(raw_atendida if raw_atendida is not None else 0).replace(",", ".")))
            except (ValueError, TypeError):
                fulfilled_qty = 0
        else:
            fulfilled_qty = 0

        item.quantity_fulfilled = fulfilled_qty
        item.quantity = fulfilled_qty

        if not item.sit_manual_change:
            if fulfilled_qty > 0 and req_qty > 0:
                # Foi conferido e atendido no retorno do Hórus: atualiza a situação mesmo que antes fosse fora_catalogo/esgotado/sem_estoque
                if fulfilled_qty >= req_qty:
                    item.partner_situation = "reservado_total"
                    item.situation_detail  = f"Faturado e conferido integralmente ({fulfilled_qty} un)"
                else:
                    item.partner_situation = "atendimento_parcial_sem_reserva"
                    item.situation_detail  = f"Conferido e faturado parcialmente ({fulfilled_qty}/{req_qty} un)"
            else:
                # Não foi conferido/atendido no retorno (fulfilled_qty == 0):
                # Se já possuía uma classificação de corte da pré-análise (ex: fora_catalogo, esgotado, sem_estoque, sem_cadastro_erp),
                # preserva essa classificação original! Caso estivesse como reservado_total/atendimento_parcial, muda para sem_estoque.
                if prev_sit in non_stock_cut_situations:
                    item.partner_situation = prev_sit
                    if prev_sit == "fora_catalogo":
                        item.situation_detail = "Fora de catálogo (não atendido na conferência)"
                    elif prev_sit == "esgotado":
                        item.situation_detail = "Esgotado (não atendido na conferência)"
                    elif prev_sit == "sem_cadastro_erp":
                        item.situation_detail = "Item não localizado no catálogo do ERP Hórus"
                    elif prev_sit == "item_nao_comercializado":
                        item.situation_detail = "Item não comercializado (não atendido na conferência)"
                    elif prev_sit == "sem_estoque":
                        item.situation_detail = "Sem estoque / não atendido na conferência física"
                elif not getattr(item, "has_erp_registration", True) and not h_match:
                    item.partner_situation = "sem_cadastro_erp"
                    item.situation_detail  = "Item não localizado no catálogo do ERP Hórus"
                else:
                    item.partner_situation = "sem_estoque"
                    item.situation_detail  = "Item cortado na conferência física / faturamento do ERP"

        item.analysed_at = now
        sit = item.partner_situation or "sem_estoque"
        summary[sit] = summary.get(sit, 0) + 1

        results.append({
            "id": item.id,
            "ean_isbn": item.ean_isbn,
            "isbn13": item.ean_isbn,
            "name": item.name,
            "brand": item.brand,
            "qty_requested": req_qty,
            "quantity_requested": req_qty,
            "quantity": item.quantity,
            "quantity_fulfilled": item.quantity_fulfilled,
            "qty_fulfilled": item.quantity_fulfilled,
            "available_qty": int(item.available_qty or 0),
            "price_gross": float(item.price_gross or 0),
            "unit_price": float(item.unit_price or 0),
            "total_price": float(item.total_price or 0),
            "discount_allowed": float(item.discount_allowed or 0),
            "partner_discount": float(item.partner_discount or 0),
            "partner_situation": item.partner_situation,
            "situation_detail": item.situation_detail,
            "consigned_balance": int(getattr(item, "consigned_balance", 0) or 0),
            "has_erp_registration": getattr(item, "has_erp_registration", True),
            "sit_manual_change": item.sit_manual_change,
            "analysed_at": now.isoformat()
        })

    local_order.validated_items_erp = True
    local_order.updated_at = now

    log_entry = OrderLog(
        order_id   = local_order.id,
        old_status = local_order.status,
        new_status = local_order.status,
        note       = f"Análise Pós-Conferência Horus executada: {len(results)} itens confrontados com o faturamento do ERP."
    )
    db.add(log_entry)
    db.commit()

    return {
        "error": False,
        "analysed": len(results),
        "message": "Análise pós-conferência concluída com sucesso.",
        "order_id": order_id,
        "horus_pedido_venda": local_order.horus_pedido_venda,
        "summary": summary,
        "items": results
    }


@router.get("/orders/{order_id}/suggestions")
async def get_order_suggestions(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Retorna sugestões inteligentes de títulos (lançamentos e produtos com boa saída)
    que o cliente ainda não incluiu no pedido atual e tem potencial de compra/consignação.
    """
    from app.models.product import Product

    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    local_order = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.external_id == order_id,
        Order.origin == "bookinfo"
    ).first()

    if not local_order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    existing_isbns = {i.ean_isbn for i in local_order.items if i.ean_isbn}

    suggestions = []

    # 1. Busca produtos locais destacados e novidades do catálogo Cronuz
    local_products = db.query(Product).filter(
        Product.company_id == current_user.company_id,
        Product.is_active == True,
        Product.stock_balance > 0
    ).order_by(
        Product.is_featured.desc(),
        Product.created_at.desc(),
        Product.stock_balance.desc()
    ).limit(30).all()

    for p in local_products:
        isbn = p.isbn or p.ean or p.sku or ""
        if isbn and isbn in existing_isbns:
            continue

        reason = "Lançamento recente com estoque disponível" if p.is_featured else "Produto com boa saída no catálogo"
        suggestions.append({
            "product_id": p.id,
            "isbn": isbn,
            "title": p.name,
            "brand": p.brand or "Editora",
            "cover_url": p.cover_url or None,
            "price": float(p.price or 0.0),
            "stock_balance": int(p.stock_balance or 0),
            "reason": reason
        })

        if len(suggestions) >= 8:
            break

    return {
        "error": False,
        "order_id": order_id,
        "total_suggestions": len(suggestions),
        "suggestions": suggestions
    }


import os
from fastapi import Header


@router.post("/jobs/sync-new-orders")
async def job_sync_new_orders(
    authorization: str = Header(None),
    db: Session = Depends(get_db)
):
    """
    Called periodically by a CRON daemon (e.g. VPS Crontab).
    Fetches all active Bookinfo integrations, gets NEW orders, and acknowledges them as RECEBIDO.
    """
    CRON_SECRET = os.getenv("CRON_JOB_SECRET", "cronuz_secure_job_trigger_123")
    
    if not authorization or authorization != f"Bearer {CRON_SECRET}":
        raise HTTPException(status_code=401, detail="Unauthorized Job Trigger")
        
    from app.models.integrator import Integrator
    import json
    
    # 1. Get all active Bookinfo configs
    configs = db.query(Integrator).filter(
        Integrator.platform == "BOOKINFO",
        Integrator.active == True
    ).all()
    
    results = []
    
    for config in configs:
        company_id = config.company_id
        
        try:
            creds = json.loads(config.credentials) if isinstance(config.credentials, str) else (config.credentials or {})
        except Exception:
            creds = {}
            
        env = creds.get("Ambiente", "PROD")
        token = creds.get("Token", "")
        
        if not token:
            continue
            
        base_url = "https://bookhub-api.bookinfo.com.br" if env == "PROD" else "https://bookhub-api-hml.bookinfo.com.br"
        
        async with httpx.AsyncClient(
            base_url=base_url, 
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=15.0,
            verify=False
        ) as client:
            try:
                # 2. Fetch new orders
                resp = await client.get("/pedido?status=NOVO&tamanho=50&pagina=0")
                resp.raise_for_status()
                data = resp.json()
                new_orders = data.get("itens", [])
                
                processed_count = 0
                for order in new_orders:
                    order_id = order.get("id")
                    cnpj = order.get("cnpjComprador")
                    
                    if not order_id or not cnpj:
                        continue
                        
                    # 3. Check Customer existence
                    cnpj_clean = "".join(filter(str.isdigit, str(cnpj)))
                    customer = db.query(User).filter(
                        User.company_id == company_id,
                        User.document == cnpj_clean,
                        User.type == UserRole.CUSTOMER
                    ).first()
                    
                    # 4. Prevent duplicate local mirroring
                    existing_order = db.query(Order).filter(
                        Order.company_id == company_id,
                        Order.external_id == order_id,
                        Order.origin == "bookinfo"
                    ).first()
                    
                    if existing_order:
                        continue
                        
                    if not customer:
                        name = order.get("nomeComprador") or f"Cliente {cnpj_clean}"
                        razao = name
                        email = f"{cnpj_clean}@placeholder.com"
                        
                        customer_user = User(
                            company_id=company_id,
                            type=UserRole.CUSTOMER,
                            name=name,
                            document=cnpj_clean,
                            email=email,
                            password_hash=get_password_hash(cnpj_clean),
                            active=True
                        )
                        db.add(customer_user)
                        db.commit()
                        db.refresh(customer_user)
                        
                        id_guid = ""
                        try:
                            from app.integrators.horus_customers import HorusClients
                            from app.models.company import Company
                            company = db.query(Company).filter(Company.id == company_id).first()
                            if company:
                                h_client = HorusClients(db, company_id)
                                res = await h_client.get_client(cnpj_destino=company.document, cnpj_cliente=cnpj_clean)
                                if not res.get("error"):
                                    h_data = res.get("data", {})
                                    id_guid = h_data.get("ID_GUID") or ""
                        except Exception:
                            pass
                            
                        customer_profile = Customer(
                            company_id=company_id,
                            name=name,
                            corporate_name=razao,
                            document=cnpj_clean,
                            email=email,
                            id_guid=id_guid
                        )
                        db.add(customer_profile)
                        db.commit()
                        db.refresh(customer_profile)
                        
                        customer_id = customer_profile.id
                    else:
                        existing_crm = db.query(Customer).filter(
                            Customer.company_id == company_id,
                            Customer.document == cnpj_clean
                        ).first()
                        
                        if existing_crm:
                            customer_id = existing_crm.id
                        else:
                            id_guid = ""
                            try:
                                from app.integrators.horus_customers import HorusClients
                                from app.models.company import Company
                                company = db.query(Company).filter(Company.id == company_id).first()
                                if company:
                                    h_client = HorusClients(db, company_id)
                                    res = await h_client.get_client(cnpj_destino=company.document, cnpj_cliente=cnpj_clean)
                                    if not res.get("error"):
                                        h_data = res.get("data", {})
                                        id_guid = h_data.get("ID_GUID") or ""
                            except Exception:
                                pass
                                
                            customer_profile = Customer(
                                company_id=company_id,
                                name=customer.name,
                                corporate_name=customer.name,
                                document=cnpj_clean,
                                email=customer.email,
                                id_guid=id_guid
                            )
                            db.add(customer_profile)
                            db.commit()
                            db.refresh(customer_profile)
                            customer_id = customer_profile.id
                        
                    try:
                        detail_resp = await client.get(f"/pedido/{order_id}")
                        if detail_resp.status_code == 200:
                            items_payload = detail_resp.json().get("itens", [])
                        else:
                            items_payload = []
                    except Exception:
                        items_payload = []
                        
                    total_price = float(order.get("valor") or 0.0)
                    # 5. Mirror locally as RECEIVED
                    new_order = Order(
                        company_id=company_id,
                        customer_id=customer_id,
                        status="RECEBIDO",
                        type_order="C" if order.get("compraConsignacao") == "S" else "V",
                        origin="bookinfo",
                        horus_pedido_venda=order.get("numeroPedidoERP") or order.get("nroPedido") or "",
                        external_id=order_id,
                        subtotal=total_price, discount=0, total=total_price
                    )
                    db.add(new_order)
                    db.commit()
                    db.refresh(new_order)
                    
                    # Persist physical Items
                    for dt_item in items_payload:
                        qty = int(dt_item.get("quantidade", 1))
                        unit = float(dt_item.get("precoEfetivo") or dt_item.get("precoCapa") or dt_item.get("precoVenda") or dt_item.get("valorOriginal") or 0.0)
                        isbn = str(dt_item.get("isbn13") or "")
                        t_name = dt_item.get("titulo") or dt_item.get("nome") or "Livro Genérico"
                        
                        oi = OrderItem(
                            order_id=new_order.id,
                            ean_isbn=isbn,
                            name=t_name,
                            quantity=qty,
                            quantity_requested=qty,
                            unit_price=unit,
                            total_price=(qty * unit)
                        )
                        db.add(oi)
                        
                    db.commit()
                    
                    # 6. Notify Bookinfo it was received
                    try:
                        put_resp = await client.put(f"/pedido/{order_id}/avaliacao/RECEBIDO", json={})
                        put_resp.raise_for_status()
                    except Exception as e:
                        pass # Ignore remote failure, retry logic could be added later
                        
                    processed_count += 1
                
                results.append({"company_id": company_id, "processed": processed_count, "status": "success"})
            except Exception as e:
                results.append({"company_id": company_id, "error": str(e), "status": "failed"})
                
    return {"status": "ok", "executions": results}

class ImportedOrderMapping(BaseModel):
    bookinfo_id: str
    reference: Optional[str] = None
    horus_id: str

class ImportSpreadsheetRequest(BaseModel):
    company_id: Optional[int] = None
    mappings: List[ImportedOrderMapping]
    update_target: Optional[str] = "horus_id" # "horus_id" ou "bookinfo_id"

@router.post("/validate-horus-orders")
async def validate_horus_orders(
    payload: ImportSpreadsheetRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Realiza validação (preview) dos mapeamentos do Bookinfo antes de importar.
    Retorna a lista enriquecida com a flag 'found'.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    import_target = payload.update_target or "horus_id"
    from sqlalchemy import func

    # Definição do company_id alvo (MASTER pode escolher outra empresa, SELLER usa a sua própria)
    target_company_id = payload.company_id if payload.company_id and current_user.type == "MASTER" else current_user.company_id
    
    if import_target == "horus_id":
        bookinfo_ids = [str(m.bookinfo_id).strip() for m in payload.mappings if str(m.bookinfo_id).strip()]
        if not bookinfo_ids:
            return {"updated": 0, "not_found": 0, "results": []}
            
        orders = db.query(Order).filter(
            Order.company_id == target_company_id,
            func.lower(Order.origin) == "bookinfo",
            func.lower(Order.external_id).in_([bid.lower() for bid in bookinfo_ids])
        ).all()
        
    elif import_target == "bookinfo_id":
        horus_ids = [str(m.horus_id).strip() for m in payload.mappings if str(m.horus_id).strip()]
        if not horus_ids:
            return {"updated": 0, "not_found": 0, "results": []}

        orders = db.query(Order).filter(
            Order.company_id == target_company_id,
            func.lower(Order.origin) == "bookinfo",
            func.lower(Order.horus_pedido_venda).in_([hid.lower() for hid in horus_ids])
        ).all()
    
    results = []
    found_count = 0
    not_found_count = 0
    
    for mapping in payload.mappings:
        b_id = str(mapping.bookinfo_id).strip().lower()
        h_id = str(mapping.horus_id).strip().lower()
        
        if not b_id or not h_id:
            continue
            
        found = False
        if import_target == "horus_id":
            matching = [o for o in orders if str(o.external_id or "").strip().lower() == b_id]
            found = len(matching) > 0
        else:
            matching = [o for o in orders if str(o.horus_pedido_venda or "").strip().lower() == h_id]
            found = len(matching) > 0
            
        if found:
            found_count += 1
        else:
            not_found_count += 1
            
        results.append({
            "bookinfo_id": b_id,
            "horus_id": h_id,
            "reference": mapping.reference,
            "found": found
        })
            
    return {
        "updated": found_count, 
        "not_found": not_found_count, 
        "results": results
    }

@router.post("/import-horus-orders")
async def import_horus_orders(
    payload: ImportSpreadsheetRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Importa um de/para de pedidos Bookinfo para alimentar o número de pedido Horus localmente.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    updated_count = 0
    not_found = 0
    
    import_target = payload.update_target or "horus_id"
    from sqlalchemy import func

    target_company_id = payload.company_id if payload.company_id and current_user.type == "MASTER" else current_user.company_id

    if import_target == "horus_id":
        bookinfo_ids = [str(m.bookinfo_id).strip() for m in payload.mappings if str(m.bookinfo_id).strip()]
        if not bookinfo_ids:
            return {"updated": 0, "not_found": 0, "message": "Nenhum ID Bookinfo fornecido na planilha."}
            
        orders = db.query(Order).filter(
            Order.company_id == target_company_id,
            func.lower(Order.origin) == "bookinfo",
            func.lower(Order.external_id).in_([bid.lower() for bid in bookinfo_ids])
        ).all()
        
    elif import_target == "bookinfo_id":
        horus_ids = [str(m.horus_id).strip() for m in payload.mappings if str(m.horus_id).strip()]
        if not horus_ids:
            return {"updated": 0, "not_found": 0, "message": "Nenhum ID Horus fornecido na planilha."}
            
        orders = db.query(Order).filter(
            Order.company_id == target_company_id,
            func.lower(Order.origin) == "bookinfo",
            func.lower(Order.horus_pedido_venda).in_([hid.lower() for hid in horus_ids])
        ).all()
        
    for mapping in payload.mappings:
        b_id = str(mapping.bookinfo_id).strip()
        h_id = str(mapping.horus_id).strip()
        
        if not b_id or not h_id:
            continue
            
        if import_target == "horus_id":
            matching = [o for o in orders if str(o.external_id or "").strip().lower() == b_id.lower()]
            if matching:
                for order in matching:
                    if order.horus_pedido_venda != h_id or order.partner_reference != mapping.reference:
                        order.horus_pedido_venda = h_id
                        order.partner_reference = mapping.reference
                        updated_count += 1
            else:
                not_found += 1
        elif import_target == "bookinfo_id":
            matching = [o for o in orders if str(o.horus_pedido_venda or "").strip().lower() == h_id.lower()]
            if matching:
                for order in matching:
                    if order.external_id != b_id or order.partner_reference != mapping.reference:
                        order.external_id = b_id
                        order.partner_reference = mapping.reference
                        updated_count += 1
            else:
                not_found += 1
            
    if updated_count > 0:
        db.commit()
        
    return {
        "updated": updated_count, 
        "not_found": not_found, 
        "message": f"{updated_count} pedidos identificados e atualizados."
    }

# -----------------------------------------------------------------------------
# QUEUE MANAGEMENT ENDPOINTS (MASTER ONLY)
# -----------------------------------------------------------------------------

@router.get("/queue")
async def get_bookinfo_queue(
    company_id: int,
    skip: int = 0,
    limit: int = 50,
    bookinfo_id: str = None,
    horus_id: str = None,
    status: str = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != UserRole.MASTER:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    from sqlalchemy import func
    from sqlalchemy.orm import joinedload
    
    query = db.query(Order).options(joinedload(Order.customer)).filter(
        Order.company_id == company_id,
        func.lower(Order.origin) == "bookinfo"
    )
    
    if bookinfo_id:
        query = query.filter(Order.external_id.ilike(f"%{bookinfo_id}%"))
    if horus_id:
        query = query.filter(Order.horus_pedido_venda.ilike(f"%{horus_id}%"))
        
    if status:
        query = query.filter(Order.status == status)
    elif not bookinfo_id and not horus_id:
        query = query.filter(
            Order.status != "CONCLUIDO",
            Order.status != "CANCELLED"
        )
    
    total = query.count()
    orders = query.order_by(Order.id.desc()).offset(skip).limit(limit).all()
    
    results = []
    for o in orders:
        results.append({
            "id": o.id,
            "tracking_code": o.tracking_code,
            "external_id": o.external_id,
            "horus_pedido_venda": o.horus_pedido_venda,
            "partner_reference": getattr(o, 'partner_reference', None),
            "status": o.status,
            "total": float(o.total),
            "created_at": o.created_at,
            "customer_name": o.customer.name if o.customer else o.customer.corporate_name if o.customer else "Desconhecido",
            "invoice_key": o.invoice_key,
            "bookinfo_nfe_sent": o.bookinfo_nfe_sent
        })
        
    return {"items": results, "total": total}

@router.delete("/queue/{order_id}")
async def delete_bookinfo_queue_item(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != UserRole.MASTER:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    order = db.query(Order).filter(Order.id == order_id, Order.origin == "bookinfo").first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado ou não tem origem Bookinfo.")
        
    db.delete(order)
    db.commit()
    return {"status": "success", "message": "Pedido excluído da fila permanentemente."}

@router.post("/queue/{order_id}/sync")
async def sync_bookinfo_queue_item(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != UserRole.MASTER:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    from app.models.customer import Customer
    from app.models.company_settings import CompanySettings
    from app.models.company import Company
    
    order = db.query(Order).filter(Order.id == order_id, Order.origin == "bookinfo").first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
        
    if not order.horus_pedido_venda:
        raise HTTPException(status_code=400, detail="Pedido não tem o número do Horus vinculado. Atualize o pedido com CSV.")
        
    customer = db.query(Customer).filter(Customer.id == order.customer_id).first()
    company = db.query(Company).filter(Company.id == order.company_id).first()
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == order.company_id).first()
    
    if not settings or not getattr(settings, 'horus_enabled', False):
        raise HTTPException(status_code=400, detail="Integração Horus desativada para a empresa do pedido.")
        
    # 1. Fetch from Horus
    from app.integrators.horus_orders import HorusOrders
    horus_client = HorusOrders(db, order.company_id)
    
    horus_data = None
    try:
        raw_horus_data = await horus_client.get_order(
            id_doc=customer.document if customer else None,
            id_guid=customer.id_guid if customer else None,
            cnpj_destino=company.document if company else None,
            cod_pedido_origem=None,
            cod_ped_venda=order.horus_pedido_venda,
            ignore_customer_context=True
        )
        if raw_horus_data and isinstance(raw_horus_data, list) and len(raw_horus_data) > 0:
            horus_data = raw_horus_data[0]
        else:
            horus_data = raw_horus_data
    except Exception as e:
        await horus_client.close()
        raise HTTPException(status_code=500, detail=f"Erro ao consultar Horus: {str(e)}")
    finally:
        await horus_client.close()
        
    if not horus_data:
        raise HTTPException(status_code=404, detail=f"Pedido {order.horus_pedido_venda} não encontrado na API do Horus.")
        
    status_venda = horus_data.get("STATUS_PEDIDO_VENDA", "") if isinstance(horus_data, dict) else ""
    if status_venda != "FAT":
        return {"status": "pending", "message": f"Pedido ainda não está faturado no Horus. (Status atual: {status_venda})"}
        
    nf = horus_data.get("NOTA_FISCAL")
    if not nf or not isinstance(nf, dict):
        return {"status": "pending", "message": "Pedido está FAT, porém a tag NOTA_FISCAL não foi retornada pelo Horus."}
        
    xml_base64 = nf.get("XML_Base64")
    nro_nf = nf.get("NRO_NOTA_FISCAL")
    chave_nfe = nf.get("CHAVE_ACESSO_NFE")
    
    if not xml_base64:
        raise HTTPException(status_code=400, detail="XML da NF não disponível no retorno do Horus.")
        
    # Update localized Cronuz record
    order.invoice_xml = xml_base64
    order.invoice_number = nro_nf
    order.invoice_key = chave_nfe
    order.status = "INVOICED"
    db.commit()
    db.refresh(order)
    
    # 2. Push to Bookinfo
    import httpx, json
    from app.models.integrator import Integrator
    
    config = db.query(Integrator).filter(
        Integrator.company_id == order.company_id,
        Integrator.platform == "BOOKINFO",
        Integrator.active == True
    ).first()
    
    if not config or not config.credentials:
        # Mark as invoiced locally, but bookinfo push failed. Let user know so they can re-trigger.
        return {"status": "partial", "message": "Faturado localmente, porém Bookinfo não configurado para essa empresa."}
        
    try:
        creds = json.loads(config.credentials) if isinstance(config.credentials, str) else config.credentials
    except Exception:
        return {"status": "partial", "message": "Faturado localmente. Erro ao ler credenciais Bookinfo."}
        
    env = creds.get("Ambiente", "PROD")
    token = creds.get("Token", "")
    
    if not token:
        return {"status": "partial", "message": "Faturado localmente. Token da Bookinfo ausente."}
        
    base_url = "https://bookhub-api.bookinfo.com.br" if env == "PROD" else "https://bookhub-api-hml.bookinfo.com.br"
    bookinfo_pedido_id = order.tracking_code or order.external_id
    
    payload = {
        "base64": order.invoice_xml,
        "tipo_arquivo": "application/xml",
        "nome_arquivo": f"NFe_{order.invoice_number or 'Autorizada'}.xml"
    }
    
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }
    
    endpoint = f"{base_url}/pedido/{bookinfo_pedido_id}/nota-fiscal/base64"
    
    try:
        async with httpx.AsyncClient(verify=False) as client:
            response = await client.post(endpoint, headers=headers, json=payload, timeout=20.0)
            if response.status_code in [200, 201, 204]:
                order.bookinfo_nfe_sent = True
                db.commit()
                return {"status": "success", "message": f"Faturado! NFe {nro_nf} enviada para Bookinfo com sucesso."}
            else:
                return {"status": "partial", "message": f"Faturado local. Erro ao enviar NF p/ Bookinfo: {response.text}"}
    except Exception as e:
        return {"status": "partial", "message": f"Faturado local. Erro de requisição para Bookinfo: {str(e)}"}

@router.get("/manual-sync/preview")
async def preview_manual_sync_bookinfo_orders(
    company_id: int,
    status: str,
    page: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != UserRole.MASTER:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    import httpx, json
    from app.models.integrator import Integrator
    
    config = db.query(Integrator).filter(
        Integrator.company_id == company_id,
        Integrator.platform == "BOOKINFO",
        Integrator.active == True
    ).first()
    
    if not config or not config.credentials:
        raise HTTPException(status_code=400, detail="Integração Bookinfo não configurada para esta empresa.")
        
    try:
        creds = json.loads(config.credentials) if isinstance(config.credentials, str) else config.credentials
    except Exception:
        raise HTTPException(status_code=400, detail="Credenciais inválidas.")
        
    env = creds.get("Ambiente", "PROD")
    token = creds.get("Token", "")
    
    if not token:
        raise HTTPException(status_code=400, detail="Sem token configurado.")
        
    base_url = "https://bookhub-api.bookinfo.com.br" if env == "PROD" else "https://bookhub-api-hml.bookinfo.com.br"
    
    async with httpx.AsyncClient(
        base_url=base_url, 
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        timeout=20.0,
        verify=False
    ) as client:
        try:
            resp = await client.get(f"/pedido?status={status}&tamanho=50&pagina={page}")
            resp.raise_for_status()
            data = resp.json()
            new_orders = data.get("itens", [])
            
            preview_results = []
            for order in new_orders:
                order_id = order.get("id")
                cnpj = order.get("cnpjComprador")
                
                if not order_id or not cnpj:
                    continue
                    
                cnpj_clean = "".join(filter(str.isdigit, str(cnpj)))
                from app.models.user import User as UserModel, UserRole as UserModelRole
                customer = db.query(UserModel).filter(
                    UserModel.company_id == company_id,
                    UserModel.document == cnpj_clean,
                    UserModel.type == UserModelRole.CUSTOMER
                ).first()
                
                existing_order = db.query(Order).filter(
                    Order.company_id == company_id,
                    Order.external_id == order_id,
                    Order.origin == "bookinfo"
                ).first()
                
                total_price = float(order.get("valor") or 0.0)

                preview_results.append({
                    "id": order_id,
                    "customer_name": order.get("nomeComprador", "Desconhecido"),
                    "customer_cnpj": cnpj_clean,
                    "customer_found_locally": customer is not None,
                    "status_bookinfo": order.get("status"),
                    "total": total_price,
                    "already_imported": existing_order is not None,
                    "raw_payload": order
                })
                
            return {"status": "success", "results": preview_results}
        except httpx.HTTPError as e:
            raise HTTPException(status_code=502, detail=f"Falha de comunicação: {str(e)}")

class ManualSyncImportRequest(BaseModel):
    company_id: int
    target_status: str
    orders: List[Dict[str, Any]]

@router.post("/manual-sync/import")
async def run_manual_sync_import_bookinfo(
    req: ManualSyncImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != UserRole.MASTER:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    import json
    from app.models.user import User as UserModel, UserRole as UserModelRole
    
    processed_count = 0
    for order_data in req.orders:
        raw_order = order_data.get("raw_payload", {})
        order_id = raw_order.get("id")
        cnpj = raw_order.get("cnpjComprador")
        
        if not order_id or not cnpj:
            continue
            
        cnpj_clean = "".join(filter(str.isdigit, str(cnpj)))
        customer = db.query(UserModel).filter(
            UserModel.company_id == req.company_id,
            UserModel.document == cnpj_clean,
            UserModel.type == UserModelRole.CUSTOMER
        ).first()
        
        if not customer:
            name = raw_order.get("nomeComprador") or f"Cliente {cnpj_clean}"
            razao = name
            email = f"{cnpj_clean}@placeholder.com"
            
            customer_user = UserModel(
                company_id=req.company_id,
                type=UserModelRole.CUSTOMER,
                name=name,
                document=cnpj_clean,
                email=email,
                password_hash=get_password_hash(cnpj_clean),
                active=True
            )
            db.add(customer_user)
            db.commit()
            db.refresh(customer_user)
            
            id_guid = ""
            try:
                from app.integrators.horus_customers import HorusClients
                from app.models.company import Company
                company = db.query(Company).filter(Company.id == req.company_id).first()
                if company:
                    h_client = HorusClients(db, req.company_id)
                    res = await h_client.get_client(cnpj_destino=company.document, cnpj_cliente=cnpj_clean)
                    if not res.get("error"):
                        h_data = res.get("data", {})
                        id_guid = h_data.get("ID_GUID") or ""
            except Exception:
                pass
                
            from app.models.customer import Customer
            customer_profile = Customer(
                company_id=req.company_id,
                name=name,
                corporate_name=razao,
                document=cnpj_clean,
                email=email,
                id_guid=id_guid
            )
            db.add(customer_profile)
            db.commit()
            db.refresh(customer_profile)
            
            customer_id = customer_profile.id
        else:
            from app.models.customer import Customer
            existing_crm = db.query(Customer).filter(
                Customer.company_id == req.company_id,
                Customer.document == cnpj_clean
            ).first()
            if existing_crm:
                customer_id = existing_crm.id
            else:
                id_guid = ""
                try:
                    from app.integrators.horus_customers import HorusClients
                    from app.models.company import Company
                    company = db.query(Company).filter(Company.id == req.company_id).first()
                    if company:
                        h_client = HorusClients(db, req.company_id)
                        res = await h_client.get_client(cnpj_destino=company.document, cnpj_cliente=cnpj_clean)
                        if not res.get("error"):
                            h_data = res.get("data", {})
                            id_guid = h_data.get("ID_GUID") or ""
                except Exception:
                    pass
                    
                customer_profile = Customer(
                    company_id=req.company_id,
                    name=customer.name,
                    corporate_name=customer.name,
                    document=cnpj_clean,
                    email=customer.email,
                    id_guid=id_guid
                )
                db.add(customer_profile)
                db.commit()
                db.refresh(customer_profile)
                customer_id = customer_profile.id
            
        existing_order = db.query(Order).filter(
            Order.company_id == req.company_id,
            Order.external_id == order_id,
            Order.origin == "bookinfo"
        ).first()
        
        if existing_order:
            continue
            
        total_price = float(raw_order.get("valor") or 0.0)
        
        new_order = Order(
            company_id=req.company_id,
            customer_id=customer_id,
            status=req.target_status,
            type_order="C" if raw_order.get("compraConsignacao") == "S" else "V",
            origin="bookinfo",
            horus_pedido_venda=raw_order.get("numeroPedidoERP") or raw_order.get("nroPedido") or "",
            external_id=order_id,
            subtotal=total_price, discount=0, total=total_price
        )
        db.add(new_order)
        db.commit()
        db.refresh(new_order)
        
        try:
            import httpx
            with httpx.Client(base_url="https://bookhub-api.bookinfo.com.br", verify=False) as client:
                detail_resp = client.get(f"/pedido/{order_id}", headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
                if detail_resp.status_code == 200:
                    items_payload = detail_resp.json().get("itens", [])
                else:
                    items_payload = []
        except Exception:
            items_payload = []
            
        for dt_item in items_payload:
            qty = int(dt_item.get("quantidade", 1))
            unit = float(dt_item.get("precoEfetivo") or dt_item.get("precoCapa") or dt_item.get("precoVenda") or dt_item.get("valorOriginal") or 0.0)
            isbn = str(dt_item.get("isbn13") or "")
            t_name = dt_item.get("titulo") or dt_item.get("nome") or "Livro Genérico"
            
            oi = OrderItem(
                order_id=new_order.id,
                ean_isbn=isbn,
                name=t_name,
                quantity=qty,
                quantity_requested=qty,
                unit_price=unit,
                total_price=(qty * unit)
            )
            db.add(oi)
            
        processed_count += 1
        
    db.commit()
    return {"status": "success", "message": f"{processed_count} pedidos importados."}


@router.post("/queue/{order_id}/complete")
async def manual_complete_bookinfo_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != UserRole.MASTER:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    order = db.query(Order).filter(Order.id == order_id, Order.origin == "bookinfo").first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
    
    # 1. Enviar Nota se possível
    # We call our sync function but don't fail hard if it doesn't send (maybe already sent manually).
    # Wait, instead of calling it, let's just make the PUT avaliacao request.
    
    import httpx, json
    from app.models.integrator import Integrator
    
    config = db.query(Integrator).filter(
        Integrator.company_id == order.company_id,
        Integrator.platform == "BOOKINFO",
        Integrator.active == True
    ).first()
    
    if not config or not config.credentials:
        raise HTTPException(status_code=400, detail="Bookinfo não configurada.")
        
    try:
        creds = json.loads(config.credentials) if isinstance(config.credentials, str) else config.credentials
    except Exception:
        raise HTTPException(status_code=400, detail="Credenciais com erro.")
        
    env = creds.get("Ambiente", "PROD")
    token = creds.get("Token", "")
    base_url = "https://bookhub-api.bookinfo.com.br" if env == "PROD" else "https://bookhub-api-hml.bookinfo.com.br"
    
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    bookinfo_pedido_id = order.external_id
    
    async with httpx.AsyncClient(verify=False) as client:
        # 1. Validate if it's FATURADO on Bookinfo
        get_resp = await client.get(f"{base_url}/pedido/{bookinfo_pedido_id}", headers=headers, timeout=15.0)
        if get_resp.status_code == 200:
            b_data = get_resp.json()
            if b_data.get("status") not in ["FATURADO", "CONCLUIDO"]:
                raise HTTPException(status_code=400, detail=f"O pedido precisa estar FATURADO na Bookinfo para ser concluído. Status atual lá: {b_data.get('status')}")
                
        # 2. Puxa PUT
        resp = await client.put(f"{base_url}/pedido/{bookinfo_pedido_id}/avaliacao/CONCLUIDO", headers=headers, timeout=15.0)
        
        # We process response
        if resp.status_code in [200, 201, 204]:
            order.status = "CONCLUIDO"
            db.commit()
            return {"status": "success", "message": "Pedido foi marcado como CONCLUÍDO na Bookinfo!"}
        else:
            raise HTTPException(status_code=502, detail=f"Erro da Bookinfo: {resp.text}")

@router.get("/queue/{order_id}/details")
async def get_bookinfo_order_details(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != UserRole.MASTER:
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    order = db.query(Order).filter(Order.id == order_id, Order.origin == "bookinfo").first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
    
    # 1. Fetch Order Logs for Timeline
    from app.models.order_log import OrderLog
    logs_q = db.query(OrderLog).filter(OrderLog.order_id == order_id).order_by(OrderLog.created_at.asc()).all()
    timeline = [
        {
            "id": l.id,
            "old_status": l.old_status,
            "new_status": l.new_status,
            "created_at": l.created_at.isoformat() if l.created_at else None
        }
        for l in logs_q
    ]
    
    # 2. Add an artificial initial log if empty (from order creation)
    if not timeline:
        timeline.insert(0, {
            "id": 0,
            "old_status": None,
            "new_status": order.status,
            "created_at": order.created_at.isoformat() if order.created_at else None
        })

    # 3. Connect to API
    import httpx, json
    from app.models.integrator import Integrator
    config = db.query(Integrator).filter(
        Integrator.company_id == order.company_id,
        Integrator.platform == "BOOKINFO",
        Integrator.active == True
    ).first()
    
    bookinfo_data = None
    if config and config.credentials:
        try:
            creds = json.loads(config.credentials) if isinstance(config.credentials, str) else config.credentials
            env = creds.get("Ambiente", "PROD")
            token = creds.get("Token", "")
            base_url = "https://bookhub-api.bookinfo.com.br" if env == "PROD" else "https://bookhub-api-hml.bookinfo.com.br"
            headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
            bookinfo_pedido_id = order.external_id
            
            async with httpx.AsyncClient(verify=False) as client:
                resp = await client.get(f"{base_url}/pedido/{bookinfo_pedido_id}", headers=headers, timeout=15.0)
                if resp.status_code == 200:
                    bookinfo_data = resp.json()
        except Exception as e:
            bookinfo_data = {"error": str(e)}

    from app.models.customer import Customer
    from app.models.company import Company
    
    customer = db.query(Customer).filter(Customer.id == order.customer_id).first() if order.customer_id else None
    company = db.query(Company).filter(Company.id == order.company_id).first() if order.company_id else None

    customer_data = None
    if customer:
        customer_data = {
            "name": customer.name or customer.corporate_name,
            "document": customer.document,
            "credit_limit": customer.credit_limit,
            "open_debts": customer.open_debts,
            "consignment_status": customer.consignment_status
        }
        
    company_data = None
    if company:
        company_data = {
            "name": company.name,
            "document": company.document
        }

    return {
        "order_internal": {
            "id": order.id,
            "status": order.status,
            "tracking_code": order.tracking_code,
            "horus_pedido_venda": order.horus_pedido_venda,
            "created_at": order.created_at.isoformat() if order.created_at else None,
            "bookinfo_nfe_sent": order.bookinfo_nfe_sent
        },
        "customer": customer_data,
        "company": company_data,
        "timeline": timeline,
        "bookinfo_api": bookinfo_data,
        "bookinfo_payload": None
    }


# ══════════════════════════════════════════════════════════════════════
# MOTOR UNIFICADO DE AUTOMAÇÃO DE PEDIDOS BOOKINFO (AUTO-STEP)
# ══════════════════════════════════════════════════════════════════════

async def _auto_analyse_items(order: Order, settings: CompanySettings, db: Session) -> int:
    """
    Executa a análise de itens do pedido no ERP Hórus aplicando as regras comerciais
    (buffer de estoque, bloqueio de consignação crítica, desconto autorizado e saldo consignado).
    """
    from datetime import datetime as dt
    # 1. Busca dados do pedido na Bookinfo
    async with get_bookinfo_client(order.company_id, db) as client:
        resp = await client.get(f"/pedido/{order.external_id}")
        resp.raise_for_status()
        bk_order = resp.json()

    items = bk_order.get("itens", [])
    if not items:
        return 0

    # 2. Contexto do cliente no Horus
    cnpj = bk_order.get("cnpjComprador", "0")
    id_doc, id_guid = await _get_horus_customer_context(db, order.company_id, cnpj, settings)
    if not id_guid:
        raise HTTPException(
            status_code=400,
            detail=f"Cliente CNPJ {cnpj} não possui ID GUID no Hórus para consultar acervo."
        )

    isbns_payload = [{"BARRAS_ISBN": item.get("isbn13")} for item in items if item.get("isbn13")]
    horus_client = HorusProducts(db=db, company_id=order.company_id)
    horus_res = await horus_client.busca_acervo_b2b(
        id_doc=id_doc,
        id_guid=id_guid,
        isbns=isbns_payload,
        limit=5000
    )
    horus_items = horus_res if isinstance(horus_res, list) else []
    if isinstance(horus_res, dict):
        if "itens" in horus_res:
            horus_items = horus_res["itens"]
        elif "COD_ITEM" in horus_res:
            horus_items = [horus_res]

    horus_map = {}
    for hi in horus_items:
        isbn_key = str(hi.get("COD_BARRA_ITEM") or hi.get("BARRAS_ISBN") or "")
        if isbn_key:
            horus_map[isbn_key] = hi

    # 3. Aplica regras comerciais e upsert em ord_order_item
    min_buffer = getattr(settings, "bookinfo_min_stock_buffer", 0) or 0
    block_consign_low = getattr(settings, "bookinfo_block_consign_low_stock", False)
    consign_threshold = getattr(settings, "bookinfo_consign_low_stock_threshold", 5) or 5
    allow_partial = getattr(settings, "bookinfo_allow_partial_fulfill", True)
    is_consign = (order.type_order == "C")
    now = dt.utcnow()

    analysed_count = 0
    for req_item in items:
        isbn = str(req_item.get("isbn13", "") or "")
        if not isbn:
            continue

        req_qty = int(req_item.get("quantidade", 0))
        req_discount = float(req_item.get("descontoProposto", 0.0))
        partner_item_id = str(req_item.get("id") or "")
        hr = horus_map.get(isbn)

        if hr is None:
            auto_situation = "sem_cadastro_erp"
            detail = "Item não localizado no catálogo do ERP Hórus"
            avail_qty = 0
            price_gross = 0.0
            disc_allowed = 0.0
            has_erp_reg = False
        else:
            has_erp_reg = True
            avail_qty = int(hr.get("SALDO_DISPONIVEL", 0) or 0)
            price_gross = float(str(hr.get("VLR_CAPA", 0) or 0).replace(",", "."))
            disc_allowed = float(str(hr.get("VLR_DESC_CLI", 0) or 0).replace(",", "."))
            sit_item = hr.get("SITUACAO_ITEM", "")

            if sit_item == "FE":
                auto_situation = "esgotado"
                detail = "esgotado"
            elif sit_item == "FC":
                auto_situation = "fora_catalogo"
                detail = "fora de catálogo"
            else:
                details_list = []
                if min_buffer > 0:
                    details_list.append(f"buffer mín {min_buffer}")
                if req_discount > disc_allowed:
                    details_list.append("divergência de desconto")

                effective_stock = max(0, avail_qty - min_buffer)
                if req_qty <= 0:
                    auto_situation = "sem_estoque"
                    details_list.append("quantidade pedida zerada (0 un)")
                elif is_consign and block_consign_low and avail_qty <= consign_threshold:
                    auto_situation = "sem_estoque"
                    details_list.append(f"consignação retida (estoque crítico {avail_qty} un)")
                elif effective_stock >= req_qty:
                    auto_situation = "reservado_total"
                    details_list.append("disponível")
                elif effective_stock > 0 and allow_partial:
                    auto_situation = "atendimento_parcial_sem_reserva"
                    details_list.append(f"atendimento parcial ({effective_stock}/{req_qty})")
                else:
                    auto_situation = "sem_estoque"
                    details_list.append("sem estoque livre")
                detail = "; ".join(details_list)

        try:
            remessa_raw = hr.get("REMESSA") if hr else None
            consigned_bal = int(float(str(remessa_raw).replace(',', '.'))) if remessa_raw else 0
        except (ValueError, TypeError):
            consigned_bal = 0

        existing_item = db.query(OrderItem).filter(
            OrderItem.order_id == order.id,
            OrderItem.ean_isbn == isbn
        ).first()

        if existing_item:
            if not existing_item.sit_manual_change:
                existing_item.partner_situation = auto_situation
                existing_item.situation_detail = detail
            existing_item.available_qty = avail_qty
            existing_item.price_gross = price_gross
            existing_item.discount_allowed = disc_allowed
            existing_item.partner_discount = req_discount
            existing_item.partner_item_id = partner_item_id
            existing_item.consigned_balance = consigned_bal
            existing_item.has_erp_registration = has_erp_reg
            existing_item.analysed_at = now
            existing_item.quantity_requested = req_qty
            if hr:
                existing_item.name = hr.get("NOM_ITEM") or existing_item.name
                existing_item.brand = hr.get("NOM_EDITORA") or existing_item.brand
        else:
            title = (hr.get("NOM_ITEM") if hr else None) or req_item.get("titulo") or "ND"
            brand = (hr.get("NOM_EDITORA") if hr else None) or "ND"
            existing_item = OrderItem(
                order_id=order.id,
                ean_isbn=isbn,
                name=title,
                brand=brand,
                quantity=req_qty,
                quantity_requested=req_qty,
                quantity_fulfilled=0,
                unit_price=0.0,
                total_price=0.0,
                partner_situation=auto_situation,
                situation_detail=detail,
                available_qty=avail_qty,
                price_gross=price_gross,
                discount_allowed=disc_allowed,
                partner_discount=req_discount,
                sit_manual_change=False,
                has_erp_registration=has_erp_reg,
                partner_item_id=partner_item_id,
                consigned_balance=consigned_bal,
                analysed_at=now,
            )
            db.add(existing_item)
        analysed_count += 1

    order.validated_items_erp = True
    order.updated_at = now
    db.commit()
    return analysed_count


async def _auto_submit_bookinfo_evaluation(order: Order, db: Session):
    """
    Monta a avaliação com base nos itens analisados e submete para POST /pedido/{id}/avaliacao na Bookinfo.
    """
    items_db = db.query(OrderItem).filter(OrderItem.order_id == order.id).all()
    if not items_db:
        raise HTTPException(status_code=400, detail="Pedido não possui itens analisados para submissão.")

    payload_items = []
    for it in items_db:
        sit = str(it.partner_situation or "sem_estoque").upper()
        if sit in ["SEM_CADASTRO_ERP", "ITEM_REJEITADO", "ESGOTADO", "FORA_CATALOGO", "ITEM_NAO_COMERCIALIZADO", "SEM_ESTOQUE"]:
            effective_qty = 0
            send_status = "ITEM_NAO_COMERCIALIZADO" if sit == "SEM_CADASTRO_ERP" else sit
        else:
            effective_qty = it.quantity_fulfilled if (it.quantity_fulfilled and it.quantity_fulfilled > 0) else max(0, min(it.quantity_requested, it.available_qty or it.quantity_requested))
            send_status = sit

        payload_items.append({
            "isbn13": it.ean_isbn or it.sku,
            "quantidadeEfetiva": effective_qty,
            "status": send_status,
            "descontoEfetivo": float(it.partner_discount or 0),
            "precoCapa": float(it.price_gross or 0)
        })

    async with get_bookinfo_client(order.company_id, db) as client:
        resp = await client.post(f"/pedido/{order.external_id}/avaliacao", json=payload_items)
        resp.raise_for_status()

    order.validated_items_partner = True
    order.status = "EVALUATED"
    db.commit()


async def _auto_confront_and_submit_post_conference(order: Order, settings: CompanySettings, db: Session):
    """
    Para Pós-Conferência: confronta itens faturados no Hórus e envia a avaliação à Bookinfo.
    """
    from datetime import datetime as dt
    from app.integrators.horus_orders import HorusOrders

    # Garante que os itens tenham a pré-análise de catálogo (preços, descontos e classificações originais como fora_catalogo/esgotado)
    if not order.items or any(it.partner_situation is None or float(it.price_gross or 0) == 0 for it in order.items):
        try:
            await _auto_analyse_items(order, settings, db)
            db.refresh(order)
        except Exception as _pre_err:
            print(f"[_auto_confront_and_submit_post_conference] Aviso ao pré-analisar itens: {_pre_err}")

    horus_orders = HorusOrders(db=db, company_id=order.company_id)
    raw_items = await horus_orders.get_order_items(order.horus_pedido_venda, limit=5000)
    await horus_orders.close()

    horus_items_map = {}
    if raw_items and isinstance(raw_items, list):
        for h_it in raw_items:
            if not isinstance(h_it, dict) or h_it.get("Falha"):
                continue
            for key_field in ("BARRAS_ISBN", "COD_BARRA_ITEM", "COD_BARRA_ITEM_ALT", "COD_ISBN_ITEM"):
                k = str(h_it.get(key_field) or "").strip()
                if k and k not in ("0", "0000000000", "None"):
                    horus_items_map[k] = h_it

    now = dt.utcnow()
    non_stock_cut_situations = {
        "fora_catalogo",
        "esgotado",
        "item_nao_comercializado",
        "sem_cadastro_erp",
        "item_rejeitado",
        "sem_estoque",
    }
    items_db = db.query(OrderItem).filter(OrderItem.order_id == order.id).all()
    for item in items_db:
        isbn = (item.ean_isbn or item.sku or "").strip()
        h_match = horus_items_map.get(isbn)
        req_qty = int(item.quantity_requested or item.quantity or 0)
        prev_sit = (item.partner_situation or "").strip().lower()

        if h_match:
            item.has_erp_registration = True
            raw_atendida = h_match.get("QTD_ATENDIDA")
            if raw_atendida is None:
                raw_atendida = h_match.get("QTD_FATURADA")
            try:
                fulfilled_qty = int(float(str(raw_atendida if raw_atendida is not None else 0).replace(",", ".")))
            except (ValueError, TypeError):
                fulfilled_qty = 0
        else:
            fulfilled_qty = 0

        item.quantity_fulfilled = fulfilled_qty
        item.quantity = fulfilled_qty

        if not item.sit_manual_change:
            if fulfilled_qty > 0 and req_qty > 0:
                if fulfilled_qty >= req_qty:
                    item.partner_situation = "reservado_total"
                    item.situation_detail = f"Faturado e conferido integralmente ({fulfilled_qty} un)"
                else:
                    item.partner_situation = "atendimento_parcial_sem_reserva"
                    item.situation_detail = f"Conferido e faturado parcialmente ({fulfilled_qty}/{req_qty} un)"
            else:
                if prev_sit in non_stock_cut_situations:
                    item.partner_situation = prev_sit
                    if prev_sit == "fora_catalogo":
                        item.situation_detail = "Fora de catálogo (não atendido na conferência)"
                    elif prev_sit == "esgotado":
                        item.situation_detail = "Esgotado (não atendido na conferência)"
                    elif prev_sit == "sem_cadastro_erp":
                        item.situation_detail = "Item não localizado no catálogo do ERP Hórus"
                    elif prev_sit == "item_nao_comercializado":
                        item.situation_detail = "Item não comercializado (não atendido na conferência)"
                    elif prev_sit == "sem_estoque":
                        item.situation_detail = "Sem estoque / não atendido na conferência física"
                elif not getattr(item, "has_erp_registration", True) and not h_match:
                    item.partner_situation = "sem_cadastro_erp"
                    item.situation_detail = "Item não localizado no faturamento do ERP"
                else:
                    item.partner_situation = "sem_estoque"
                    item.situation_detail = "Item cortado na conferência física do ERP"
        item.analysed_at = now

    order.validated_items_erp = True
    db.commit()

    # Envia avaliação pós-conferência à Bookinfo
    await _auto_submit_bookinfo_evaluation(order, db)


async def _auto_sync_nfe_and_complete(order: Order, h_data: dict, db: Session) -> dict:
    """
    Para pedidos faturados (FAT): envia XML da NFe para a Bookinfo e finaliza com CONCLUIDO.
    """
    import json
    from app.models.integrator import Integrator

    # 1. Envia NFe se ainda pendente
    if not order.bookinfo_nfe_sent:
        nf = h_data.get("NOTA_FISCAL")
        if not nf or not isinstance(nf, dict):
            return {"status": "partial", "message": "Pedido está FAT, porém tag NOTA_FISCAL não retornada pelo Hórus."}

        xml_base64 = nf.get("XML_Base64")
        nro_nf = nf.get("NRO_NOTA_FISCAL")
        chave_nfe = nf.get("CHAVE_ACESSO_NFE")

        if not xml_base64:
            return {"status": "partial", "message": "XML da NF não disponível no retorno do Hórus."}

        order.invoice_xml = xml_base64
        order.invoice_number = nro_nf
        order.invoice_key = chave_nfe
        order.status = "INVOICED"
        db.commit()

        config = db.query(Integrator).filter(
            Integrator.company_id == order.company_id,
            Integrator.platform == "BOOKINFO",
            Integrator.active == True
        ).first()

        if config and config.credentials:
            creds = json.loads(config.credentials) if isinstance(config.credentials, str) else config.credentials
            env = creds.get("Ambiente", "PROD")
            token = creds.get("Token", "")
            base_url = "https://bookhub-api.bookinfo.com.br" if env == "PROD" else "https://bookhub-api-hml.bookinfo.com.br"
            bookinfo_pedido_id = order.tracking_code or order.external_id

            payload = {
                "base64": order.invoice_xml,
                "tipo_arquivo": "application/xml",
                "nome_arquivo": f"NFe_{order.invoice_number or 'Autorizada'}.xml"
            }
            headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
            async with httpx.AsyncClient(verify=False) as client:
                res_xml = await client.post(f"{base_url}/pedido/{bookinfo_pedido_id}/nota-fiscal/base64", headers=headers, json=payload, timeout=20.0)
                if res_xml.status_code in [200, 201, 204]:
                    order.bookinfo_nfe_sent = True
                    db.commit()

    # 2. Conclusão do Pedido na Bookinfo
    config = db.query(Integrator).filter(
        Integrator.company_id == order.company_id,
        Integrator.platform == "BOOKINFO",
        Integrator.active == True
    ).first()
    if config and config.credentials:
        creds = json.loads(config.credentials) if isinstance(config.credentials, str) else config.credentials
        env = creds.get("Ambiente", "PROD")
        token = creds.get("Token", "")
        base_url = "https://bookhub-api.bookinfo.com.br" if env == "PROD" else "https://bookhub-api-hml.bookinfo.com.br"
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

        async with httpx.AsyncClient(verify=False) as client:
            resp = await client.put(f"{base_url}/pedido/{order.external_id}/avaliacao/CONCLUIDO", headers=headers, timeout=15.0)
            if resp.status_code in [200, 201, 204]:
                order.status = "CONCLUIDO"
                db.commit()
                return {"status": "success", "message": f"NFe transmitida e pedido #{order.horus_pedido_venda} marcado como CONCLUÍDO na Bookinfo!"}

    order.status = "CONCLUIDO"
    db.commit()
    return {"status": "success", "message": f"Pedido #{order.horus_pedido_venda} finalizado no Cronuz."}


@router.post("/queue/{order_id}/auto-step")
async def advance_bookinfo_order_auto(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Executa autonomamente o próximo passo do ciclo de vida do pedido Bookinfo,
    respeitando rigorosamente a configuração da empresa (Pré vs Pós Conferência)
    e as políticas comerciais de estoque, buffer, consignação e faturamento.
    """
    if current_user.type not in [UserRole.MASTER, UserRole.SELLER]:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

    order = db.query(Order).filter(Order.id == order_id, Order.origin == "bookinfo").first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    if current_user.type == UserRole.SELLER and order.company_id != current_user.company_id:
        raise HTTPException(status_code=403, detail="Acesso não autorizado para esta empresa.")

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == order.company_id).first()
    if not settings or not settings.horus_url:
        raise HTTPException(status_code=400, detail="ERP Hórus não configurado para a empresa do pedido.")

    is_after_conference = (getattr(settings, "bookinfo_analysis_timing", "BEFORE_CONFERENCE") == "AFTER_CONFERENCE")
    company = db.query(Company).filter(Company.id == order.company_id).first()
    customer = db.query(Customer).filter(Customer.id == order.customer_id).first()

    # ──────────────────────────────────────────────────────────────────
    # ESTÁGIO 0: Pedido já concluído
    # ──────────────────────────────────────────────────────────────────
    if order.status == "CONCLUIDO":
        return {
            "step": "ALREADY_COMPLETED",
            "status": order.status,
            "message": "Pedido já está 100% concluído e faturado na Bookinfo.",
            "order_id": order.id,
            "horus_pedido_venda": order.horus_pedido_venda,
            "can_advance": False
        }

    from app.integrators.horus_orders import HorusOrders
    from app.api.orders import send_order_to_horus

    # ──────────────────────────────────────────────────────────────────
    # ESTÁGIO 1: Pedido Novo (sem vínculo com Horus ERP)
    # ──────────────────────────────────────────────────────────────────
    if not order.horus_pedido_venda:
        # Se for PÓS-CONFERÊNCIA:
        # Executa pré-análise de catálogo (para registrar classificações iniciais de fora_catalogo/esgotado/etc.)
        # e transmite TODOS os itens integralmente ao Horus para separação no depósito.
        if is_after_conference:
            if not order.items or not any(it.partner_situation for it in order.items):
                try:
                    await _auto_analyse_items(order, settings, db)
                except Exception as _an_err:
                    print(f"[advance_bookinfo_order_auto] Aviso pré-análise: {_an_err}")
            res_horus = await send_order_to_horus(order, db)
            if not res_horus.get("success"):
                raise HTTPException(
                    status_code=400,
                    detail=f"Falha ao enviar pedido ao Hórus para conferência: {res_horus.get('detail')}"
                )
            order.status = "SENT_TO_HORUS"
            db.commit()
            return {
                "step": "SENT_TO_HORUS",
                "status": order.status,
                "message": f"Pedido enviado na íntegra ao Hórus (#{order.horus_pedido_venda}) para separação e conferência física no depósito.",
                "order_id": order.id,
                "horus_pedido_venda": order.horus_pedido_venda,
                "can_advance": True
            }

        # Se for PRÉ-CONFERÊNCIA:
        # 1.1 Análise comercial de acervo e estoques no Horus
        if not order.validated_items_erp or not order.items:
            await _auto_analyse_items(order, settings, db)

        # 1.2 Submete avaliação para a Bookinfo se ainda pendente
        if not order.validated_items_partner:
            await _auto_submit_bookinfo_evaluation(order, db)

        # 1.3 Envia pedido aprovado ao Horus
        res_horus = await send_order_to_horus(order, db)
        if not res_horus.get("success"):
            raise HTTPException(
                status_code=400,
                detail=f"Avaliação enviada à Bookinfo, mas falhou ao enviar ao Hórus: {res_horus.get('detail')}"
            )
        order.status = "SENT_TO_HORUS"
        db.commit()
        return {
            "step": "PROCESSED_AND_SENT",
            "status": order.status,
            "message": f"Itens analisados e aprovados na Bookinfo; pedido gerado no Hórus (#{order.horus_pedido_venda}).",
            "order_id": order.id,
            "horus_pedido_venda": order.horus_pedido_venda,
            "can_advance": True
        }

    # ──────────────────────────────────────────────────────────────────
    # ESTÁGIO 2: Pedido no Horus, Avaliação Bookinfo Pendente (PÓS-CONFERÊNCIA)
    # ──────────────────────────────────────────────────────────────────
    if is_after_conference and not order.validated_items_partner:
        horus_orders = HorusOrders(db=db, company_id=order.company_id)
        raw_h_order = await horus_orders.get_order(
            id_doc=customer.document if customer else None,
            id_guid=customer.id_guid if customer else None,
            cnpj_destino=company.document if company else None,
            cod_pedido_origem=None,
            cod_ped_venda=order.horus_pedido_venda,
            ignore_customer_context=True
        )
        await horus_orders.close()

        h_data = raw_h_order[0] if (raw_h_order and isinstance(raw_h_order, list)) else (raw_h_order or {})
        horus_status = (h_data.get("STATUS_PEDIDO_VENDA") or h_data.get("STATUS_PEDIDO") or "").strip().upper()

        if horus_status not in ["LFT", "FAT"]:
            status_label = horus_status if horus_status else "Em Digitação/Expedição"
            return {
                "step": "WAITING_CONFERENCE",
                "status": order.status,
                "horus_status": horus_status,
                "message": f"Pedido #{order.horus_pedido_venda} aguardando conferência física no depósito (Status Hórus: '{status_label}').",
                "order_id": order.id,
                "horus_pedido_venda": order.horus_pedido_venda,
                "can_advance": False
            }

        # Status LFT ou FAT: Confronta itens com o faturamento do ERP e despacha para a Bookinfo
        await _auto_confront_and_submit_post_conference(order, settings, db)
        return {
            "step": "CONFERENCE_EVALUATED",
            "status": order.status,
            "horus_status": horus_status,
            "message": f"Conferência física confirmada ({horus_status})! Itens confrontados e avaliação enviada à Bookinfo.",
            "order_id": order.id,
            "horus_pedido_venda": order.horus_pedido_venda,
            "can_advance": True
        }

    # ──────────────────────────────────────────────────────────────────
    # ESTÁGIO 3: Avaliado na Bookinfo, Aguardando NFe e Conclusão
    # ──────────────────────────────────────────────────────────────────
    horus_orders = HorusOrders(db=db, company_id=order.company_id)
    raw_h_order = await horus_orders.get_order(
        id_doc=customer.document if customer else None,
        id_guid=customer.id_guid if customer else None,
        cnpj_destino=company.document if company else None,
        cod_pedido_origem=None,
        cod_ped_venda=order.horus_pedido_venda,
        ignore_customer_context=True
    )
    await horus_orders.close()

    h_data = raw_h_order[0] if (raw_h_order and isinstance(raw_h_order, list)) else (raw_h_order or {})
    horus_status = (h_data.get("STATUS_PEDIDO_VENDA") or h_data.get("STATUS_PEDIDO") or "").strip().upper()

    if horus_status != "FAT":
        status_label = horus_status if horus_status else "Aguardando Faturamento"
        return {
            "step": "WAITING_INVOICE",
            "status": order.status,
            "horus_status": horus_status,
            "message": f"Pedido aprovado na Bookinfo; aguardando emissão da NFe no Hórus (Status Hórus: '{status_label}').",
            "order_id": order.id,
            "horus_pedido_venda": order.horus_pedido_venda,
            "can_advance": False
        }

    # Horus está FAT: Executa transmissão da NFe e conclusão
    res_nfe = await _auto_sync_nfe_and_complete(order, h_data, db)
    return {
        "step": "COMPLETED",
        "status": order.status,
        "horus_status": horus_status,
        "message": res_nfe.get("message", "NFe transmitida e pedido CONCLUÍDO na Bookinfo com sucesso!"),
        "order_id": order.id,
        "horus_pedido_venda": order.horus_pedido_venda,
        "can_advance": False
    }

