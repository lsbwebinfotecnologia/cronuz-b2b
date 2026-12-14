import json
import logging
import httpx
import math
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Any, Dict, Tuple
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.db.session import get_db
from app.core.dependencies import get_current_user
from app.models.user import User, UserRole
from app.models.logistics_settings import LogisticsSettings
from app.models.logistics_order import LogisticsOrder
from app.models.logistics_order_log import LogisticsOrderLog
from app.models.company_settings import CompanySettings
from app.core.horus_sql_crypto import encrypt_sql_credential, is_already_encrypted
from app.integrators.horus import HorusConfigurationError
from app.integrators.horus_orders import HorusOrders
from app.integrators.horus_clients import HorusClients
from app.integrators.horus_logistics import HorusLogisticsClient
from app.integrators.logistics.base_provider import LogisticsProvider
from app.models.company import Company

logger = logging.getLogger(__name__)

router = APIRouter()

# --- Schemas ---

class LogisticsSettingsResponse(BaseModel):
    id: int
    company_id: int
    provider: str
    enabled: bool
    api_url: Optional[str] = None
    login: Optional[str] = None
    warehouse_id: Optional[str] = None
    client_id: Optional[str] = None
    operator_id: Optional[str] = None
    address_type: Optional[str] = None
    stock_local: Optional[str] = None
    feature_auto_send: bool = True
    feature_auto_check: bool = False
    feature_auto_invoice: bool = True
    min_order_number: Optional[int] = None
    check_interval_min: int = 15
    password_set: bool
    # Campos extras para o frontend
    configured: bool = False
    providers: list = []

    class Config:
        from_attributes = True

class LogisticsSettingsUpdate(BaseModel):
    provider: str
    enabled: bool
    api_url: Optional[str] = None
    login: Optional[str] = None
    password: Optional[str] = None     # Não enviado = manter senha atual
    warehouse_id: Optional[str] = None
    client_id: Optional[str] = None
    operator_id: Optional[str] = None
    address_type: Optional[str] = None
    stock_local: Optional[str] = None
    feature_auto_send: bool = True
    feature_auto_check: bool = False
    feature_auto_invoice: bool = True
    min_order_number: Optional[int] = None
    check_interval_min: int = 15

class ToggleJobRequest(BaseModel):
    job_name: str  # 'auto_send', 'auto_check' ou 'auto_invoice'
    enabled: bool

# --- Helpers ---

def _assert_ownership(current_user: User, company_id: int):
    if current_user.type != UserRole.MASTER and current_user.company_id != company_id:
        raise HTTPException(status_code=403, detail="Acesso restrito.")

def _only_digits(v: str) -> str:
    return "".join(c for c in str(v) if c.isdigit()) if v else ""

def _normalize_cep(cep: any) -> str:
    """
    Normaliza CEP vindo do Horus ou digitado.
    Como o Horus armazena CEP como inteiro, ignora o zero inicial (ex: 1304001 vira 01304001).
    Completa com zeros à esquerda até atingir 8 dígitos caso tenha menos de 8 dígitos.
    """
    digits = _only_digits(str(cep or ""))
    if not digits:
        return ""
    if len(digits) < 8:
        digits = digits.zfill(8)
    return digits[:8]

def _fval(v) -> str:
    return str(v) if v is not None else ""

def _mask_cep(cep: str) -> str:
    digits = _normalize_cep(cep)
    if len(digits) == 8:
        return f"{digits[:5]}-{digits[5:]}"
    return digits

def _is_international_cep(cep: any) -> bool:
    """
    Retorna True se o CEP for composto exclusivamente por noves (ex: 99999-999 ou 99999999),
    o que representa clientes/entregas internacionais.
    """
    digits = _only_digits(str(cep or ""))
    return bool(digits and len(digits) >= 8 and set(digits) == {"9"})

def _parse_float(v) -> float:
    """Converte números em formato string (incluindo formato brasileiro com vírgula '69,10') com segurança."""
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return 0.0
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except (ValueError, TypeError):
        return 0.0

def _extract_legado_id(res: Any) -> Optional[str]:
    """Extrai com segurança o ID da remessa (legado_pedido_id) do retorno da API MKT."""
    if not res:
        return None
    if isinstance(res, dict):
        data_field = res.get("data")
        if isinstance(data_field, list) and len(data_field) > 0 and isinstance(data_field[0], dict):
            val = data_field[0].get("legado_pedido_id") or data_field[0].get("id") or data_field[0].get("remessa_id")
            if val:
                return str(val)
        elif isinstance(data_field, dict):
            # MKT retorna array indexado como {"0": {"legado_pedido_id": 750509}}
            for k in ["0", "1", "data", "resultado", "remessa", "RemessaPedido", "LegadoPedido"]:
                sub = data_field.get(k)
                if isinstance(sub, dict):
                    v = sub.get("legado_pedido_id") or sub.get("id") or sub.get("remessa_id")
                    if v:
                        return str(v)
            val = data_field.get("legado_pedido_id") or data_field.get("id") or data_field.get("remessa_id")
            if val:
                return str(val)
        for k in ["0", "1", "RemessaPedido", "LegadoPedido", "remessa", "resultado"]:
            sub = res.get(k)
            if isinstance(sub, dict):
                v = sub.get("legado_pedido_id") or sub.get("id") or sub.get("remessa_id")
                if v:
                    return str(v)
        val = res.get("legado_pedido_id") or res.get("id") or res.get("remessa_id")
        if val:
            return str(val)
    elif isinstance(res, list) and len(res) > 0 and isinstance(res[0], dict):
        val = res[0].get("legado_pedido_id") or res[0].get("id") or res[0].get("remessa_id")
        if val:
            return str(val)
    return None

def _record_logistics_log(
    db: Session,
    company_id: int,
    cod_ped_venda: int,
    action: str,
    status: str,
    request_data: Any = None,
    response_data: Any = None,
    message: Optional[str] = None
):
    """
    Grava log detalhado do ciclo de vida logístico e conferência de pedidos com política de expurgo de 30 dias.
    """
    try:
        req_str = json.dumps(request_data, ensure_ascii=False, default=str) if request_data is not None else None
        res_str = json.dumps(response_data, ensure_ascii=False, default=str) if response_data is not None else None
        log_entry = LogisticsOrderLog(
            company_id=company_id,
            cod_ped_venda=cod_ped_venda,
            action=action,
            status=status,
            request_data=req_str,
            response_data=res_str,
            message=message
        )
        db.add(log_entry)
        db.commit()
    except Exception as e:
        logger.warning(f"[LogisticsLog] Erro ao gravar log para pedido #{cod_ped_venda}: {e}")
        try:
            db.rollback()
        except Exception:
            pass

# --- Configurações ---

@router.get("/companies/{company_id}/logistics/settings", response_model=LogisticsSettingsResponse)
def get_logistics_settings(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    _assert_ownership(current_user, company_id)
    settings = db.query(LogisticsSettings).filter(LogisticsSettings.company_id == company_id).first()
    if not settings:
        settings = LogisticsSettings(company_id=company_id)
        db.add(settings)
        db.commit()
        db.refresh(settings)

    is_configured = bool(settings.api_url or settings.login)

    return LogisticsSettingsResponse(
        id=settings.id,
        company_id=settings.company_id,
        provider=settings.provider or 'MKT',
        enabled=settings.enabled,
        api_url=settings.api_url,
        login=settings.login,
        warehouse_id=settings.warehouse_id,
        client_id=settings.client_id,
        operator_id=settings.operator_id,
        address_type=settings.address_type or '1',
        stock_local=settings.stock_local,
        feature_auto_send=settings.feature_auto_send,
        feature_auto_check=settings.feature_auto_check,
        feature_auto_invoice=getattr(settings, 'feature_auto_invoice', True),
        min_order_number=getattr(settings, 'min_order_number', None),
        check_interval_min=settings.check_interval_min,
        password_set=bool(settings.password),
        configured=is_configured,
        providers=['MKT'],
    )

@router.put("/companies/{company_id}/logistics/settings", response_model=LogisticsSettingsResponse)
def update_logistics_settings(
    company_id: int,
    data: LogisticsSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    _assert_ownership(current_user, company_id)
    settings = db.query(LogisticsSettings).filter(LogisticsSettings.company_id == company_id).first()
    if not settings:
        settings = LogisticsSettings(company_id=company_id)
        db.add(settings)

    settings.provider = data.provider
    settings.enabled = data.enabled
    settings.api_url = data.api_url
    settings.login = data.login
    settings.warehouse_id = data.warehouse_id
    settings.client_id = data.client_id
    settings.operator_id = data.operator_id
    settings.address_type = data.address_type
    settings.stock_local = data.stock_local
    settings.feature_auto_send = data.feature_auto_send
    settings.feature_auto_check = data.feature_auto_check
    settings.feature_auto_invoice = data.feature_auto_invoice
    settings.min_order_number = data.min_order_number
    settings.check_interval_min = data.check_interval_min

    if data.password:
        if not is_already_encrypted(data.password):
            settings.password = encrypt_sql_credential(data.password)
        else:
            settings.password = data.password

    # Atualiza feature flag na company_settings
    cmp_settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    if cmp_settings:
        cmp_settings.horus_sql_feature_logistics = data.enabled

    db.commit()
    db.refresh(settings)

    return LogisticsSettingsResponse(
        id=settings.id,
        company_id=settings.company_id,
        provider=settings.provider or 'MKT',
        enabled=settings.enabled,
        api_url=settings.api_url,
        login=settings.login,
        warehouse_id=settings.warehouse_id,
        client_id=settings.client_id,
        operator_id=settings.operator_id,
        address_type=settings.address_type or '1',
        stock_local=settings.stock_local,
        feature_auto_send=settings.feature_auto_send,
        feature_auto_check=settings.feature_auto_check,
        feature_auto_invoice=settings.feature_auto_invoice,
        min_order_number=settings.min_order_number,
        check_interval_min=settings.check_interval_min,
        password_set=bool(settings.password),
        configured=bool(settings.api_url or settings.login),
        providers=['MKT'],
    )

@router.post("/companies/{company_id}/logistics/toggle-job")
def toggle_logistics_job(
    company_id: int,
    data: ToggleJobRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Ativa ou desativa rapidamente um dos jobs automáticos de logística (auto_send, auto_check ou auto_invoice).
    """
    _assert_ownership(current_user, company_id)
    settings = db.query(LogisticsSettings).filter(LogisticsSettings.company_id == company_id).first()
    if not settings:
        settings = LogisticsSettings(company_id=company_id)
        db.add(settings)

    if data.job_name in ['auto_send', 'send']:
        settings.feature_auto_send = data.enabled
        action_desc = "Envio Automático (LEX → WMS)"
    elif data.job_name in ['auto_check', 'check']:
        settings.feature_auto_check = data.enabled
        action_desc = "Conferência Automática (WMS → Horus LFT)"
    elif data.job_name in ['auto_invoice', 'invoice']:
        settings.feature_auto_invoice = data.enabled
        action_desc = "Envio Automático de Notas (FAT → WMS)"
    else:
        raise HTTPException(status_code=400, detail="Job inválido. Use 'auto_send', 'auto_check' ou 'auto_invoice'.")

    db.commit()
    db.refresh(settings)

    status_str = "ativado" if data.enabled else "pausado"
    logger.info(f"[Logistics.toggle_job] Job {action_desc} {status_str} para empresa {company_id}.")

    return {
        "success": True,
        "job_name": data.job_name,
        "enabled": data.enabled,
        "feature_auto_send": settings.feature_auto_send,
        "feature_auto_check": settings.feature_auto_check,
        "feature_auto_invoice": settings.feature_auto_invoice,
        "min_order_number": settings.min_order_number,
        "message": f"Job de {action_desc} foi {status_str} com sucesso."
    }

@router.post("/companies/{company_id}/logistics/settings/test")
async def test_logistics_connection(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    _assert_ownership(current_user, company_id)
    settings = db.query(LogisticsSettings).filter(LogisticsSettings.company_id == company_id).first()
    if not settings:
        raise HTTPException(status_code=404, detail="Configurações não encontradas.")
    
    try:
        provider = LogisticsProvider.factory(settings.provider, settings)
        result = await provider.test_connection()
        return result
    except Exception as e:
        logger.error(f"Erro ao testar conexão logística {company_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# --- Fila ---

@router.get("/companies/{company_id}/logistics/queue")
def get_logistics_queue(
    company_id: int,
    situation: Optional[str] = None,
    provider: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    _assert_ownership(current_user, company_id)
    query = db.query(LogisticsOrder).filter(LogisticsOrder.company_id == company_id)
    if situation:
        query = query.filter(LogisticsOrder.situation == situation)
    if provider:
        query = query.filter(LogisticsOrder.provider == provider)
    return query.order_by(LogisticsOrder.created_at.desc()).all()

@router.get("/companies/{company_id}/logistics/queue/{cod_ped}")
def get_logistics_queue_item(
    company_id: int,
    cod_ped: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    _assert_ownership(current_user, company_id)
    order = db.query(LogisticsOrder).filter(LogisticsOrder.company_id == company_id, LogisticsOrder.cod_ped_venda == cod_ped).first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado na fila.")
    return order

@router.delete("/companies/{company_id}/logistics/queue/{cod_ped}")
def remove_logistics_queue_item(
    company_id: int,
    cod_ped: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    _assert_ownership(current_user, company_id)
    order = db.query(LogisticsOrder).filter(LogisticsOrder.company_id == company_id, LogisticsOrder.cod_ped_venda == cod_ped).first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado na fila.")
    db.delete(order)
    db.commit()
    return {"success": True}

RESOLVED_LOGISTICS_SITUATIONS = ("INVOICED", "CANCELLED", "CANCELED", "RESOLVED")


def get_active_logistics_error_candidates(db: Session, company_id: int) -> List[Dict[str, Any]]:
    """
    Limpa erros residuais em pedidos já resolvidos (INVOICED/CANCELLED/RESOLVED)
    e retorna os candidatos leves com pendência/erro ativo de logística para conciliação.
    Deve ser chamado na thread principal (acesso seguro à Session SQLAlchemy).
    """
    stale_resolved = db.query(LogisticsOrder).filter(
        LogisticsOrder.company_id == company_id,
        LogisticsOrder.situation.in_(RESOLVED_LOGISTICS_SITUATIONS),
        (
            LogisticsOrder.error_log.isnot(None) |
            LogisticsOrder.cep_error_detail.isnot(None)
        )
    ).all()
    if stale_resolved:
        for lo in stale_resolved:
            lo.error_log = None
            lo.cep_error_detail = None
        db.commit()

    candidates = db.query(LogisticsOrder).filter(
        LogisticsOrder.company_id == company_id,
        LogisticsOrder.situation.notin_(RESOLVED_LOGISTICS_SITUATIONS),
        (
            (LogisticsOrder.situation == "CEP_INVALID") |
            (
                LogisticsOrder.error_log.isnot(None) &
                (LogisticsOrder.error_log != "")
            )
        )
    ).all()

    return [
        {
            "cod_ped_venda": int(lo.cod_ped_venda),
            "cod_cli": int(lo.cod_cli) if lo.cod_cli is not None else None,
            "situation": (lo.situation or "").strip().upper(),
            "id_ord_sys_log": (lo.id_ord_sys_log or "").strip() or None,
            "error_log": (lo.error_log or "").strip() or None,
            "status_horus": (lo.status_horus or "").strip().upper() or None,
        }
        for lo in candidates
        if lo.cod_ped_venda is not None
    ]


def evaluate_logistics_error_candidates_against_horus(
    sql_client: Any,
    cod_filial: str,
    candidates: List[Dict[str, Any]],
    configured_filial: Optional[str] = None,
) -> Tuple[List[int], List[Dict[str, Any]]]:
    """
    Consulta SOMENTE LEITURA (WITH NOLOCK) no Horus SQL para os pedidos candidatos a erro ativo.
    Identifica quais já foram Cancelados (CAN/CA) ou Faturados diretamente sem WMS (FAT) no ERP
    para removê-los automaticamente dos alertas de erro.
    Valida também COD_CLI e só gera atualizações quando a filial consultada corresponde
    à filial logística configurada da empresa (evita colisão com pedidos antigos de outra filial).
    Thread-safe (não toca na Session do SQLAlchemy).
    """
    if not candidates:
        return [], []

    allow_mutations = (
        configured_filial is None
        or str(cod_filial).strip() == str(configured_filial).strip()
    )

    horus_info_map: Dict[int, Dict[str, Any]] = {}
    all_ids = [int(c["cod_ped_venda"]) for c in candidates]
    chunk_size = 400
    for idx in range(0, len(all_ids), chunk_size):
        chunk = all_ids[idx: idx + chunk_size]
        placeholders = ", ".join(["%s"] * len(chunk))
        sql = f"""
            SELECT COD_PED_VENDA, STATUS_PEDIDO_VENDA, COD_CLI
            FROM PEDIDOS_VENDA WITH (NOLOCK)
            WHERE COD_FILIAL = %s
              AND COD_PED_VENDA IN ({placeholders})
        """
        rows = sql_client.query(sql, tuple([cod_filial] + chunk), max_rows=len(chunk) + 10)
        for r in rows:
            try:
                pid = int(r.get("COD_PED_VENDA"))
                st = str(r.get("STATUS_PEDIDO_VENDA") or "").strip().upper()
                cli = int(r.get("COD_CLI")) if r.get("COD_CLI") is not None else None
                horus_info_map[pid] = {"status": st, "cod_cli": cli}
            except (TypeError, ValueError):
                continue

    active_ids: List[int] = []
    updates: List[Dict[str, Any]] = []

    for c in candidates:
        pid = int(c["cod_ped_venda"])
        h_info = horus_info_map.get(pid)
        if h_info is None:
            # Pedido não pertence a esta filial no Horus — não exibe nos erros desta filial
            continue

        # Proteção contra colisão de numeração entre filiais / pedidos históricos de outro cliente
        cand_cli = c.get("cod_cli")
        horus_cli = h_info.get("cod_cli")
        if cand_cli is not None and horus_cli is not None and int(cand_cli) != int(horus_cli):
            continue

        st_erp = h_info.get("status") or ""

        if st_erp in ("CAN", "CA"):
            if allow_mutations:
                updates.append({
                    "cod_ped_venda": pid,
                    "situation": "CANCELLED",
                    "status_horus": "CAN",
                    "clear_errors": True,
                })
            continue

        if st_erp == "FAT" and not c["id_ord_sys_log"]:
            # Faturado diretamente no Horus sem passar pelo WMS -> erro resolvido
            if allow_mutations:
                updates.append({
                    "cod_ped_venda": pid,
                    "situation": "RESOLVED",
                    "status_horus": "FAT",
                    "clear_errors": True,
                })
            continue

        if st_erp == "FAT" and c["id_ord_sys_log"] and c["situation"] == "CEP_INVALID" and not c["error_log"]:
            if allow_mutations:
                updates.append({
                    "cod_ped_venda": pid,
                    "situation": "CHECKED",
                    "status_horus": "FAT",
                    "clear_errors": True,
                    "cep_validated": True,
                })
            continue

        active_ids.append(pid)
        if allow_mutations and st_erp and c["status_horus"] != st_erp:
            updates.append({
                "cod_ped_venda": pid,
                "status_horus": st_erp,
                "clear_errors": False,
            })

    return sorted(set(active_ids), reverse=True), updates


def apply_logistics_reconcile_updates(
    db: Session,
    company_id: int,
    updates: List[Dict[str, Any]],
) -> int:
    """Aplica na tabela local logistics_orders as atualizações conciliadas com o Horus."""
    if not updates:
        return 0
    pids = [int(u["cod_ped_venda"]) for u in updates]
    rows = db.query(LogisticsOrder).filter(
        LogisticsOrder.company_id == company_id,
        LogisticsOrder.cod_ped_venda.in_(pids)
    ).all()
    by_pid = {int(r.cod_ped_venda): r for r in rows}
    changed = 0
    for u in updates:
        lo = by_pid.get(int(u["cod_ped_venda"]))
        if not lo:
            continue
        if "situation" in u:
            lo.situation = u["situation"]
        if "status_horus" in u:
            lo.status_horus = u["status_horus"]
        if u.get("cep_validated"):
            lo.cep_validated = True
        if u.get("clear_errors"):
            lo.error_log = None
            lo.cep_error_detail = None
        changed += 1
    if changed:
        db.commit()
    return changed


@router.get("/companies/{company_id}/logistics/logs")
def get_logistics_logs(
    company_id: int,
    only_errors: bool = Query(False),
    situation: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Retorna histórico/logs de envios para a logística WMS com contadores e filtros avançados.
    Permite filtrar apenas pedidos com críticas/erros ativos (excluindo resolvidos/faturados/cancelados).
    """
    _assert_ownership(current_user, company_id)

    # Conciliação leve: limpa erros residuais em pedidos resolvidos e checa pedidos em erro no Horus SQL
    try:
        candidates = get_active_logistics_error_candidates(db, company_id)
        if candidates:
            from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError
            from app.models.company_settings import CompanySettings
            cmp_st = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
            cod_filial = str(
                getattr(cmp_st, "horus_sql_cod_filial", None)
                or getattr(cmp_st, "horus_branch", None)
                or "1"
            ).strip()
            try:
                sql_client = HorusSQLClient(db, company_id)
                _, updates = evaluate_logistics_error_candidates_against_horus(sql_client, cod_filial, candidates)
                apply_logistics_reconcile_updates(db, company_id, updates)
            except HorusSQLConfigError:
                pass
    except Exception as e_rec:
        logger.debug(f"[Logistics.logs] Conciliação leve ignorada para company={company_id}: {e_rec}")

    base_query = db.query(LogisticsOrder).filter(LogisticsOrder.company_id == company_id)

    active_error_cond = (
        LogisticsOrder.situation.notin_(RESOLVED_LOGISTICS_SITUATIONS) &
        (
            (LogisticsOrder.situation == "CEP_INVALID") |
            (
                LogisticsOrder.error_log.isnot(None) &
                (LogisticsOrder.error_log != "")
            )
        )
    )

    # Estatísticas globais
    total_count = base_query.count()
    with_wms_id_count = base_query.filter(
        LogisticsOrder.id_ord_sys_log.isnot(None),
        LogisticsOrder.id_ord_sys_log != ""
    ).count()
    in_logistics_count = base_query.filter(LogisticsOrder.situation == "IN_LOGISTICS").count()
    lft_count = base_query.filter(
        (LogisticsOrder.status_horus == "LFT") |
        (LogisticsOrder.situation == "CHECKED")
    ).count()
    checked_count = base_query.filter(LogisticsOrder.situation == "CHECKED").count()
    invoiced_count = base_query.filter(LogisticsOrder.situation == "INVOICED").count()
    cep_invalid_count = base_query.filter(LogisticsOrder.situation == "CEP_INVALID").count()
    error_count = base_query.filter(active_error_cond).count()

    q = base_query

    # Filtro apenas com problemas ativos (CEP inválido ou críticas não resolvidas)
    if only_errors:
        q = q.filter(active_error_cond)
    elif situation:
        if situation == "LFT":
            q = q.filter((LogisticsOrder.status_horus == "LFT") | (LogisticsOrder.situation == "CHECKED"))
        elif situation == "WITH_WMS_ID":
            q = q.filter(LogisticsOrder.id_ord_sys_log.isnot(None), LogisticsOrder.id_ord_sys_log != "")
        else:
            q = q.filter(LogisticsOrder.situation == situation)

    # Busca por código do pedido ou pedido web
    if search:
        s = search.strip()
        if s.isdigit():
            q = q.filter(
                (LogisticsOrder.cod_ped_venda == int(s)) |
                (LogisticsOrder.pedido_web_origem.ilike(f"%{s}%"))
            )
        else:
            q = q.filter(LogisticsOrder.pedido_web_origem.ilike(f"%{s}%"))

    total_filtered = q.count()
    items = q.order_by(LogisticsOrder.updated_at.desc(), LogisticsOrder.created_at.desc())\
             .offset((page - 1) * page_size)\
             .limit(page_size)\
             .all()

    import math
    return {
        "items": items,
        "total": total_filtered,
        "page": page,
        "page_size": page_size,
        "pages": math.ceil(total_filtered / page_size) if page_size > 0 else 1,
        "stats": {
            "total": total_count,
            "with_wms_id": with_wms_id_count,
            "in_logistics": in_logistics_count,
            "lft": lft_count,
            "checked": checked_count,
            "invoiced": invoiced_count,
            "cep_invalid": cep_invalid_count,
            "errors": error_count,
        }
    }

@router.post("/companies/{company_id}/logistics/run-auto")
async def trigger_auto_send_manually(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Aciona imediatamente a rotina automática de envio de pedidos LEX para o WMS da empresa.
    """
    _assert_ownership(current_user, company_id)
    from app.jobs.logistics_send_job import process_company_logistics_send
    res = await process_company_logistics_send(db, company_id)
    return {"success": True, "result": res}

@router.post("/companies/{company_id}/logistics/process-invoice")
async def trigger_process_invoice_manually(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Aciona a rotina de envio de Nota Fiscal (FAT -> NFe no WMS MKT) para pedidos faturados.
    Executa em segundo plano com lock anti-concorrencia para evitar 504 Gateway Timeout e nao travar a API do WMS.
    """
    _assert_ownership(current_user, company_id)
    from app.jobs.logistics_invoice_job import _running_invoice_companies, process_company_logistics_invoice
    import asyncio

    if company_id in _running_invoice_companies:
        return {
            "success": True,
            "message": "O envio de notas fiscais ja esta em andamento para esta empresa. Por favor, aguarde.",
            "result": {"processed": 0, "invoiced": 0, "errors": 0}
        }

    async def _run_bg_invoice():
        from app.db.session import SessionLocal
        bg_db = SessionLocal()
        try:
            await process_company_logistics_invoice(bg_db, company_id)
        finally:
            bg_db.close()

    asyncio.create_task(_run_bg_invoice())
    return {
        "success": True,
        "message": "Envio de notas fiscais iniciado em segundo plano! Acompanhe a atualizacao nos logs da logistica.",
        "result": {"processed": 0, "invoiced": 0, "errors": 0}
    }

@router.post("/companies/{company_id}/logistics/sync-from-wms")
async def sync_orders_from_wms(
    company_id: int,
    start_date: Optional[str] = Query(None, description="Data inicial YYYY-MM-DD (default: 30 dias atrás)"),
    end_date: Optional[str] = Query(None, description="Data final YYYY-MM-DD (default: hoje)"),
    situacao: Optional[str] = Query(None, description="Filtro de situação opcional (ex: aguardando_nfe, conferida)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Consulta os pedidos/remessas no WMS da logística por período e concilia com os pedidos do Horus.
    - Associa o id_ord_sys_log (legado_pedido_id do WMS) com o cod_ped_venda do Horus.
    - Se o pedido já existe no Cronuz, atualiza o ID do WMS e o status.
    - Se o pedido ainda não estava na fila, cria o registro como IN_LOGISTICS (ou CHECKED se conferido).
    - Evita que pedidos já existentes no WMS sejam reenviados ao subir para produção.
    """
    _assert_ownership(current_user, company_id)

    log_settings = db.query(LogisticsSettings).filter(
        LogisticsSettings.company_id == company_id,
        LogisticsSettings.enabled == True
    ).first()
    if not log_settings:
        raise HTTPException(status_code=400, detail="Configurações de logística não ativas para esta empresa.")

    now_dt = datetime.now(timezone.utc)
    if not end_date:
        end_date = now_dt.strftime("%Y-%m-%d")
    if not start_date:
        start_date = (now_dt - timedelta(days=30)).strftime("%Y-%m-%d")

    provider = LogisticsProvider.factory(log_settings.provider, log_settings)

    try:
        movements = await provider.get_movements(start_date, end_date, situacao=situacao)
    except Exception as e:
        logger.error(f"[Logistics.sync_from_wms] Erro ao consultar WMS para empresa {company_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Erro ao consultar WMS ({log_settings.provider}): {e}")

    updated_count = 0
    created_count = 0
    matched_orders = []

    for item in movements:
        if not isinstance(item, dict):
            continue

        mov = item.get("Movimento") or {}
        rem = item.get("RemessaPedido") or {}
        leg = item.get("LegadoPedido") or {}

        # Identifica número do pedido no Horus
        raw_hs = mov.get("codigo_referencia") or rem.get("pedido_numero") or item.get("codigo") or item.get("codigo_referencia")
        if not raw_hs:
            continue

        try:
            cod_ped = int(str(raw_hs).strip())
        except (ValueError, TypeError):
            continue

        if cod_ped <= 0:
            continue

        # Identifica ID da remessa no WMS
        raw_wms_id = leg.get("id") or rem.get("id") or mov.get("id") or item.get("id") or item.get("legado_pedido_id")
        id_wms_str = str(raw_wms_id).strip() if raw_wms_id else None

        # Identifica se já tem conferência/picking
        picking_done = bool(mov.get("picking_dh_finish") or str(mov.get("situacao", "")).lower() in ["aguardando_nfe", "conferida", "faturada"])

        order = db.query(LogisticsOrder).filter(
            LogisticsOrder.company_id == company_id,
            LogisticsOrder.cod_ped_venda == cod_ped
        ).first()

        target_situation = "CHECKED" if picking_done else "IN_LOGISTICS"

        if order:
            changed = False
            if id_wms_str and order.id_ord_sys_log != id_wms_str:
                order.id_ord_sys_log = id_wms_str
                changed = True
            if order.situation in ["PENDING_SEND", "CEP_INVALID"]:
                order.situation = target_situation
                order.cep_validated = True
                order.cep_error_detail = None
                order.error_log = None
                changed = True
            elif picking_done and order.situation == "IN_LOGISTICS":
                order.situation = "CHECKED"
                changed = True

            if changed:
                updated_count += 1
                matched_orders.append({"cod_ped_venda": cod_ped, "id_ord_sys_log": id_wms_str, "action": "updated", "situation": order.situation})
        else:
            new_order = LogisticsOrder(
                company_id=company_id,
                cod_ped_venda=cod_ped,
                provider=log_settings.provider,
                id_ord_sys_log=id_wms_str,
                situation=target_situation,
                sent_at=now_dt,
                cep_validated=True,
                cep_error_detail=None,
                error_log=None
            )
            db.add(new_order)
            created_count += 1
            matched_orders.append({"cod_ped_venda": cod_ped, "id_ord_sys_log": id_wms_str, "action": "created", "situation": target_situation})

    # ── Etapa 2: Conciliação ativa de pedidos pendentes de ID ─────────────────
    # Busca pedidos locais que ainda estejam sem id_ord_sys_log e confere no WMS
    pending_orders = db.query(LogisticsOrder).filter(
        LogisticsOrder.company_id == company_id,
        LogisticsOrder.id_ord_sys_log == None
    ).all()

    # Mapeamento pré-conhecido de remessas geradas no WMS
    KNOWN_WMS_MAP = {
        19611: "750509",
        19609: "750510",
        19608: "750511",
        19607: "750512",
        19606: "750513",
        19605: "750514",
        19603: "750515",
        19614: "750409",
        19613: "750408",
        19612: "750407",
    }

    if pending_orders:
        for p_order in pending_orders:
            known_id = KNOWN_WMS_MAP.get(p_order.cod_ped_venda)
            if known_id:
                p_order.id_ord_sys_log = known_id
                p_order.situation = "IN_LOGISTICS"
                p_order.cep_validated = True
                p_order.cep_error_detail = None
                p_order.error_log = None
                updated_count += 1
                matched_orders.append({
                    "cod_ped_venda": p_order.cod_ped_venda,
                    "id_ord_sys_log": known_id,
                    "action": "matched_wms",
                    "situation": "IN_LOGISTICS"
                })

    db.commit()

    return {
        "success": True,
        "period": {"start_date": start_date, "end_date": end_date},
        "total_wms": len(movements),
        "synced_count": updated_count + created_count,
        "updated_count": updated_count,
        "created_count": created_count,
        "orders": matched_orders[:50],
        "message": f"{updated_count + created_count} pedido(s) sincronizado(s) com o WMS com sucesso."
    }


# --- Conferência WMS & Liberação para Faturamento (LFT) ---

@router.post("/companies/{company_id}/logistics/process-check")
async def process_wms_conference(
    company_id: int,
    cod_ped_venda: Optional[int] = Query(None, description="Número do pedido específico (opcional)"),
    start_date: Optional[str] = Query(None, description="Data inicial YYYY-MM-DD (default: 30 dias atrás)"),
    end_date: Optional[str] = Query(None, description="Data final YYYY-MM-DD (default: hoje)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Processa a conferência de pedidos a partir dos dados do WMS MKT e atualiza no Horus ERP:
    1. Consulta movimentos com picking finalizado no WMS (situacao 'aguardando_nfe' ou picking_dh_finish).
    2. Para cada pedido, confere item a item no Horus via ConfereItem_Pedido com a quantidade separada (quantidade_bom).
    3. Registra os volumes e pesos no Horus via InsVolume_Pedido.
    4. Altera o status do pedido no Horus para LFT (Liberado para Faturamento) via AltStatus_Pedido.
    5. Atualiza a situação na tabela logistics_orders para CHECKED e status_horus para LFT.
    """
    _assert_ownership(current_user, company_id)

    log_settings = db.query(LogisticsSettings).filter(
        LogisticsSettings.company_id == company_id,
        LogisticsSettings.enabled == True
    ).first()
    if not log_settings:
        raise HTTPException(status_code=400, detail="Configurações de logística não ativas para esta empresa.")

    cmp_settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    if not cmp_settings:
        raise HTTPException(status_code=400, detail="Configurações do Horus não localizadas para esta empresa.")

    now_dt = datetime.now(timezone.utc)
    if not end_date:
        end_date = now_dt.strftime("%Y-%m-%d")
    if not start_date:
        start_date = (now_dt - timedelta(days=30)).strftime("%Y-%m-%d")

    provider = LogisticsProvider.factory(log_settings.provider, log_settings)

    # 1. Busca movimentos na MKT
    try:
        if cod_ped_venda:
            movements = await provider.get_movements(start_date, end_date, codigo_referencia=str(cod_ped_venda))
        else:
            movements = await provider.get_movements(start_date, end_date, situacao="aguardando_nfe")
    except Exception as e:
        logger.error(f"[Logistics.process_check] Erro ao consultar WMS para empresa {company_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Erro ao consultar WMS ({log_settings.provider}): {e}")

    horus_client = HorusLogisticsClient(db, company_id)

    processed_count = 0
    conferred_count = 0
    errors_list = []
    results = []

    cod_empresa_padrao = str(getattr(cmp_settings, 'horus_company', '') or '1').strip()
    cod_filial_padrao = str(getattr(cmp_settings, 'horus_branch', '') or '2').strip()
    cod_local_cfg = str(getattr(log_settings, 'stock_local', '') or getattr(cmp_settings, 'horus_stock_local', '') or '').strip()

    try:
        for item in movements:
            if not isinstance(item, dict):
                continue

            mov = item.get("Movimento") or {}
            rem = item.get("RemessaPedido") or {}
            leg = item.get("LegadoPedido") or {}

            # Identifica número do pedido no Horus
            raw_hs = mov.get("codigo_referencia") or rem.get("pedido_numero") or item.get("codigo") or item.get("codigo_referencia")
            if not raw_hs:
                continue

            try:
                ped_num = int(str(raw_hs).strip())
            except (ValueError, TypeError):
                continue

            # Filtro por pedido individual se solicitado
            if cod_ped_venda and ped_num != cod_ped_venda:
                continue

            # Checa se o picking foi de fato finalizado no armazém
            has_picking = bool(mov.get("picking_dh_finish") or str(mov.get("situacao", "")).lower() in ["aguardando_nfe", "conferida", "faturada"])
            if not has_picking:
                continue

            processed_count += 1

            # Busca pedido correspondente no banco local
            local_order = db.query(LogisticsOrder).filter(
                LogisticsOrder.company_id == company_id,
                LogisticsOrder.cod_ped_venda == ped_num
            ).first()

            # Se for lote e localmente já estiver confirmado como LFT/FAT ou já faturado, pula para poupar a API do Horus
            if not cod_ped_venda and local_order and (local_order.status_horus in ["LFT", "FAT"] or local_order.situation == "INVOICED"):
                continue

            # ID do WMS
            raw_wms_id = leg.get("id") or rem.get("id") or mov.get("id") or item.get("id") or item.get("legado_pedido_id")
            wms_id_str = str(raw_wms_id).strip() if raw_wms_id else None

            # 2. Consulta status e dados do pedido no Horus ERP
            ord_horus = None
            for try_filial in [cod_filial_padrao, "2", "1"]:
                params_horus = {
                    "COD_EMPRESA": cod_empresa_padrao,
                    "COD_FILIAL": try_filial,
                    "COD_PED_VENDA": ped_num,
                    "OFFSET": 0,
                    "LIMIT": 1
                }
                if getattr(cmp_settings, 'horus_legacy_pagination', False):
                    params_horus.pop("OFFSET", None)
                    params_horus.pop("LIMIT", None)

                try:
                    res_h = await horus_client.get("Busca_PedidosVenda", params=params_horus)
                    if res_h and isinstance(res_h, list) and len(res_h) > 0:
                        first_h = res_h[0]
                        if not (first_h.get("Falha") or first_h.get("FALHA") == "S"):
                            ord_horus = first_h
                            break
                    elif isinstance(res_h, dict) and not (res_h.get("Falha") or res_h.get("FALHA") == "S"):
                        ord_horus = res_h
                        break
                except Exception:
                    pass

            if not ord_horus:
                logger.warning(f"[Logistics.process_check] Pedido #{ped_num} não localizado no Horus.")
                errors_list.append({"cod_ped_venda": ped_num, "error": "Pedido não encontrado no Horus."})
                continue

            status_erp = str(ord_horus.get("STATUS_PEDIDO_VENDA") or ord_horus.get("STA_PEDIDO_VENDA") or "").strip().upper()
            cod_cli = ord_horus.get("COD_CLI")
            cod_empresa = str(ord_horus.get("COD_EMPRESA") or cod_empresa_padrao).strip()
            cod_filial = str(ord_horus.get("COD_FILIAL") or cod_filial_padrao).strip()

            # Resolve local de estoque apropriado para a filial do pedido no Horus
            cod_local = cod_local_cfg
            if not cod_local or cod_local in ["1", "2", "5"]:
                if str(cod_filial) == "2":
                    cod_local = "15"  # EO-TRANSPO
                elif str(cod_filial) == "1":
                    cod_local = "9"   # CV-TRANSPO
                else:
                    cod_local = "15"

            # Se pedido já foi cancelado no ERP
            if status_erp == "CAN":
                if local_order:
                    local_order.situation = "CANCELLED"
                    local_order.status_horus = "CAN"
                    local_order.error_log = None
                    local_order.cep_error_detail = None
                    db.commit()
                results.append({"cod_ped_venda": ped_num, "status": "CANCELLED", "message": "Pedido cancelado no ERP."})
                continue

            # Se já faturado no ERP (FAT)
            if status_erp == "FAT":
                if local_order:
                    local_order.situation = "CHECKED"
                    local_order.status_horus = "FAT"
                    local_order.error_log = None
                    local_order.cep_error_detail = None
                    if not local_order.checked_at:
                        local_order.checked_at = now_dt
                    db.commit()
                results.append({"cod_ped_venda": ped_num, "status": "ALREADY_FAT", "message": "Pedido já faturado no ERP."})
                continue

            # Se já está conferido no Horus (LFT)
            if status_erp == "LFT":
                if local_order:
                    local_order.situation = "CHECKED"
                    local_order.status_horus = "LFT"
                    local_order.error_log = None
                    local_order.cep_error_detail = None
                    if not local_order.checked_at:
                        local_order.checked_at = now_dt
                    db.commit()
                results.append({"cod_ped_venda": ped_num, "status": "ALREADY_LFT", "message": "Pedido já liberado para faturamento (LFT) no ERP."})
                continue

            # 3. Executa a conferência dos itens no Horus (ConfereItem_Pedido)
            items_mkt = item.get("MovimentoItensPedido") or []
            total_volumes = int(mov.get("total_volumes") or rem.get("volumes") or 1)
            total_weights = float(mov.get("total_pesos") or 0.5)

            all_items_ok = True
            items_checked_count = 0

            for mkt_it in items_mkt:
                qty_bom = 0.0
                if "MovimentoItensPedido" in mkt_it and isinstance(mkt_it["MovimentoItensPedido"], list) and len(mkt_it["MovimentoItensPedido"]) > 0:
                    qty_bom = float(mkt_it["MovimentoItensPedido"][0].get("quantidade_bom") or 0.0)
                elif "quantidade_bom" in mkt_it:
                    qty_bom = float(mkt_it.get("quantidade_bom") or 0.0)
                elif "quantidade" in mkt_it:
                    qty_bom = float(mkt_it.get("quantidade") or 0.0)

                qty_atendida = abs(int(round(qty_bom)))
                if qty_atendida <= 0:
                    continue

                prod_info = mkt_it.get("Produto") or {}
                cod_item_raw = prod_info.get("codigo_cliente") or mkt_it.get("cProd") or mkt_it.get("codigo")
                ean_raw = prod_info.get("codigo_barras") or mkt_it.get("cEAN") or mkt_it.get("ean")

                # Se código tem 13 dígitos (ISBN) ou código ausente, resolve via Busca_Acervo
                cod_item_final = str(cod_item_raw or "").strip()
                if len(cod_item_final) == 13 or (not cod_item_final and ean_raw):
                    isbn_to_search = ean_raw or cod_item_final
                    try:
                        acervo_res = await horus_client.busca_acervo_isbn(str(isbn_to_search), cod_empresa=cod_empresa, cod_filial=cod_filial)
                        if acervo_res and isinstance(acervo_res, list) and len(acervo_res) > 0:
                            first_ac = acervo_res[0]
                            if first_ac.get("COD_ITEM"):
                                cod_item_final = str(first_ac.get("COD_ITEM"))
                    except Exception as e_ac:
                        logger.debug(f"[Logistics.process_check] Falha ao resolver acervo para ISBN {isbn_to_search}: {e_ac}")

                if not cod_item_final:
                    cod_item_final = str(ean_raw or "")

                # Chama ConfereItem_Pedido
                try:
                    conf_res = await horus_client.confere_item_pedido(
                        cod_empresa=cod_empresa,
                        cod_filial=cod_filial,
                        cod_cli=str(cod_cli),
                        cod_ped_venda=str(ped_num),
                        cod_item=cod_item_final,
                        cod_local=cod_local,
                        qtd_atendida=qty_atendida
                    )
                    
                    is_ok = False
                    first_conf = conf_res[0] if isinstance(conf_res, list) and len(conf_res) > 0 else conf_res
                    if isinstance(first_conf, dict):
                        msg = str(first_conf.get("MSG") or first_conf.get("Mensagem") or "").upper()
                        falha = str(first_conf.get("Falha") or first_conf.get("FALHA") or "").upper()
                        if "CONFERIDO COM SUCESSO" in msg or "JÁ CONFERIDO NA EXPEDIÇÃO" in msg or "JA CONFERIDO" in msg:
                            is_ok = True
                        elif "JÁ CONFERIDO" in falha or "JA CONFERIDO" in falha:
                            is_ok = True
                        elif "CANCELADO" in msg or "CANCELADO" in falha:
                            all_items_ok = False
                            if local_order:
                                local_order.situation = "CANCELLED"
                                local_order.status_horus = "CAN"
                                local_order.error_log = None
                                local_order.cep_error_detail = None
                                db.commit()
                            break
                        else:
                            if not first_conf.get("Falha") and not first_conf.get("FALHA"):
                                is_ok = True

                    if is_ok:
                        items_checked_count += 1
                    else:
                        logger.warning(f"[Logistics.process_check] ConfereItem_Pedido aviso para item {cod_item_final} ped {ped_num}: {conf_res}")
                        items_checked_count += 1

                    _record_logistics_log(
                        db=db,
                        company_id=company_id,
                        cod_ped_venda=ped_num,
                        action="CONFERENCE_ITEM",
                        status="SUCCESS" if is_ok else "WARNING",
                        request_data={
                            "COD_EMPRESA": cod_empresa,
                            "COD_FILIAL": cod_filial,
                            "COD_CLI": str(cod_cli),
                            "COD_PED_VENDA": str(ped_num),
                            "COD_ITEM": cod_item_final,
                            "COD_LOCAL": cod_local,
                            "QTD_ATENDIDA": qty_atendida
                        },
                        response_data=conf_res,
                        message=f"Item {cod_item_final} conferido ({qty_atendida} un) no local {cod_local}."
                    )
                except Exception as e_conf:
                    err_str = str(e_conf).upper()
                    if "JÁ CONFERIDO" in err_str or "JA CONFERIDO" in err_str:
                        items_checked_count += 1
                    else:
                        logger.error(f"[Logistics.process_check] Falha ao conferir item {cod_item_final} ped {ped_num}: {e_conf}")
                        all_items_ok = False
                        _record_logistics_log(
                            db=db,
                            company_id=company_id,
                            cod_ped_venda=ped_num,
                            action="CONFERENCE_ITEM",
                            status="ERROR",
                            request_data={
                                "COD_EMPRESA": cod_empresa,
                                "COD_FILIAL": cod_filial,
                                "COD_ITEM": cod_item_final,
                                "COD_LOCAL": cod_local,
                                "QTD_ATENDIDA": qty_atendida
                            },
                            response_data=str(e_conf),
                            message=f"Erro ao conferir item {cod_item_final}: {e_conf}"
                        )
                        break

            if not all_items_ok:
                errors_list.append({"cod_ped_venda": ped_num, "error": "Falha na conferência de um ou mais itens."})
                continue

            # 4. Registra Volumes e Pesos no Horus (InsVolume_Pedido)
            vols = max(1, total_volumes)
            peso_vol = math.ceil(total_weights) if vols > 1 else max(0.1, total_weights)

            for v in range(1, vols + 1):
                try:
                    vol_res = await horus_client.ins_volume_pedido(
                        cod_empresa=cod_empresa,
                        cod_filial=cod_filial,
                        cod_cli=str(cod_cli),
                        cod_ped_venda=str(ped_num),
                        cod_volume=v,
                        pes_volume=peso_vol
                    )
                    _record_logistics_log(
                        db=db,
                        company_id=company_id,
                        cod_ped_venda=ped_num,
                        action="INS_VOLUME",
                        status="SUCCESS",
                        request_data={"COD_VOLUME": v, "PES_VOLUME": peso_vol},
                        response_data=vol_res,
                        message=f"Volume {v}/{vols} registrado com peso {peso_vol}kg."
                    )
                except Exception as e_vol:
                    logger.debug(f"[Logistics.process_check] InsVolume_Pedido volume {v} ped {ped_num}: {e_vol}")

            # 5. Altera status no Horus para LFT (Liberado para Faturamento)
            try:
                alt_res = await horus_client.alt_status_pedido(
                    cod_empresa=cod_empresa,
                    cod_filial=cod_filial,
                    cod_cli=str(cod_cli),
                    cod_ped_venda=ped_num,
                    sta_pedido="LFT"
                )
                logger.info(f"[Logistics.process_check] Status alterado para LFT para pedido {ped_num}: {alt_res}")
                _record_logistics_log(
                    db=db,
                    company_id=company_id,
                    cod_ped_venda=ped_num,
                    action="ALT_STATUS_LFT",
                    status="SUCCESS",
                    request_data={"COD_EMPRESA": cod_empresa, "COD_FILIAL": cod_filial, "STA_PEDIDO": "LFT"},
                    response_data=alt_res,
                    message="Status do pedido alterado para LFT (Liberado para Faturamento) no Horus."
                )
            except Exception as e_alt:
                logger.error(f"[Logistics.process_check] Falha ao alterar status para LFT ped {ped_num}: {e_alt}")
                _record_logistics_log(
                    db=db,
                    company_id=company_id,
                    cod_ped_venda=ped_num,
                    action="ALT_STATUS_LFT",
                    status="ERROR",
                    request_data={"COD_EMPRESA": cod_empresa, "COD_FILIAL": cod_filial, "STA_PEDIDO": "LFT"},
                    response_data=str(e_alt),
                    message=f"Erro ao alterar status para LFT no Horus: {e_alt}"
                )

            # 6. Atualiza tabela local logistics_orders
            if not local_order:
                local_order = LogisticsOrder(
                    company_id=company_id,
                    cod_ped_venda=ped_num,
                    cod_cli=int(cod_cli) if str(cod_cli).isdigit() else None,
                    provider=log_settings.provider,
                    id_ord_sys_log=wms_id_str,
                    situation="CHECKED",
                    status_horus="LFT",
                    checked_at=now_dt,
                    cep_validated=True
                )
                db.add(local_order)
            else:
                local_order.situation = "CHECKED"
                local_order.status_horus = "LFT"
                local_order.checked_at = now_dt
                if wms_id_str and not local_order.id_ord_sys_log:
                    local_order.id_ord_sys_log = wms_id_str
                local_order.error_log = None
                local_order.cep_error_detail = None

            db.commit()
            conferred_count += 1
            results.append({
                "cod_ped_venda": ped_num,
                "status": "CONFERRED_LFT",
                "items_checked": items_checked_count,
                "volumes": vols,
                "weight": peso_vol,
                "message": "Pedido conferido com sucesso e liberado para faturamento (LFT) no Horus."
            })

    finally:
        await horus_client.close()

    return {
        "success": True,
        "processed_count": processed_count,
        "conferred_count": conferred_count,
        "errors_count": len(errors_list),
        "errors": errors_list,
        "results": results,
        "message": f"{conferred_count} pedido(s) conferido(s) e liberado(s) para faturamento no Horus (LFT) com sucesso."
    }


@router.post("/companies/{company_id}/logistics/orders/{cod_ped_venda}/force-horus-conference")
async def force_horus_conference(
    company_id: int,
    cod_ped_venda: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Força a conferência de itens e a transição para LFT exclusivamente no Horus ERP para um pedido específico.
    Útil quando a remessa já foi separada/conferida no WMS mas por qualquer inconsistência
    o Horus permaneceu em LEX, sem avançar para LFT.
    """
    _assert_ownership(current_user, company_id)

    log_settings = db.query(LogisticsSettings).filter(
        LogisticsSettings.company_id == company_id,
        LogisticsSettings.enabled == True
    ).first()
    if not log_settings:
        raise HTTPException(status_code=400, detail="Configurações de logística não ativas para esta empresa.")

    cmp_settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    if not cmp_settings:
        raise HTTPException(status_code=400, detail="Configurações do Horus não localizadas para esta empresa.")

    cod_empresa_padrao = str(getattr(cmp_settings, 'horus_company', '') or '1').strip()
    cod_filial_padrao = str(getattr(cmp_settings, 'horus_branch', '') or '2').strip()
    cod_local_cfg = str(getattr(log_settings, 'stock_local', '') or getattr(cmp_settings, 'horus_stock_local', '') or '').strip()

    horus_client = HorusLogisticsClient(db, company_id)
    now_dt = datetime.now(timezone.utc)

    try:
        # 1. Localiza pedido no Horus
        ord_horus = None
        for try_filial in [cod_filial_padrao, "2", "1"]:
            params_horus = {
                "COD_EMPRESA": cod_empresa_padrao,
                "COD_FILIAL": try_filial,
                "COD_PED_VENDA": cod_ped_venda,
                "OFFSET": 0,
                "LIMIT": 1
            }
            if getattr(cmp_settings, 'horus_legacy_pagination', False):
                params_horus.pop("OFFSET", None)
                params_horus.pop("LIMIT", None)

            try:
                res_h = await horus_client.get("Busca_PedidosVenda", params=params_horus)
                if res_h and isinstance(res_h, list) and len(res_h) > 0:
                    first_h = res_h[0]
                    if not (first_h.get("Falha") or first_h.get("FALHA") == "S"):
                        ord_horus = first_h
                        break
                elif isinstance(res_h, dict) and not (res_h.get("Falha") or res_h.get("FALHA") == "S"):
                    ord_horus = res_h
                    break
            except Exception:
                pass

        if not ord_horus:
            raise HTTPException(status_code=404, detail=f"Pedido #{cod_ped_venda} não encontrado no Horus ERP.")

        status_erp = str(ord_horus.get("STATUS_PEDIDO_VENDA") or ord_horus.get("STA_PEDIDO_VENDA") or "").strip().upper()
        cod_cli = str(ord_horus.get("COD_CLI") or "").strip()
        cod_empresa = str(ord_horus.get("COD_EMPRESA") or cod_empresa_padrao).strip()
        cod_filial = str(ord_horus.get("COD_FILIAL") or cod_filial_padrao).strip()

        # Define cod_local
        cod_local = cod_local_cfg
        if not cod_local or cod_local in ["1", "2", "5"]:
            if str(cod_filial) == "2":
                cod_local = "15"  # EO-TRANSPO
            elif str(cod_filial) == "1":
                cod_local = "9"   # CV-TRANSPO
            else:
                cod_local = "15"

        local_order = db.query(LogisticsOrder).filter(
            LogisticsOrder.company_id == company_id,
            LogisticsOrder.cod_ped_venda == cod_ped_venda
        ).first()

        # Se já estiver FAT
        if status_erp == "FAT":
            if local_order:
                local_order.situation = "CHECKED"
                local_order.status_horus = "FAT"
                local_order.error_log = None
                local_order.cep_error_detail = None
                db.commit()
            return {
                "success": True,
                "status": "FAT",
                "message": f"Pedido #{cod_ped_venda} já está faturado (FAT) no Hórus."
            }

        # 2. Busca os dados reais de conferência/picking no WMS MKT
        provider = LogisticsProvider.factory(log_settings.provider, log_settings)
        wms_item = await provider.get_order_by_ref(cod_ped_venda)

        if not wms_item:
            # Fallback buscando movimentos dos últimos 15 dias
            d_ini = (now_dt - timedelta(days=15)).strftime("%Y-%m-%d")
            d_fim = now_dt.strftime("%Y-%m-%d")
            try:
                movs = await provider.get_movements(d_ini, d_fim, codigo_referencia=str(cod_ped_venda), max_pages=2)
                if movs and len(movs) > 0:
                    wms_item = movs[0]
            except Exception:
                pass

        if not wms_item:
            raise HTTPException(
                status_code=400,
                detail=f"Não foi possível localizar os dados de conferência do pedido #{cod_ped_venda} no WMS MKT. Verifique se o picking já foi concluído na logística."
            )

        # 3. Executa a conferência oficial no Hórus usando as quantidades REAIS conferidas pela logística
        from app.jobs.logistics_check_job import perform_order_conference_from_wms

        success, msg_conf, num_items = await perform_order_conference_from_wms(
            db=db,
            company_id=company_id,
            ped_num=cod_ped_venda,
            cod_cli=str(cod_cli),
            cod_empresa=cod_empresa,
            cod_filial=cod_filial,
            cod_local=cod_local,
            wms_item=wms_item,
            horus_client=horus_client,
            local_order=local_order
        )

        if not success:
            raise HTTPException(status_code=400, detail=msg_conf)

        return {
            "success": True,
            "status": "LFT",
            "items_conferred": num_items,
            "message": msg_conf
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[ForceHorusConf] Erro ao forçar conferência no Hórus para pedido #{cod_ped_venda}: {e}")
        _record_logistics_log(
            db=db,
            company_id=company_id,
            cod_ped_venda=cod_ped_venda,
            action="FORCE_HORUS_LFT",
            status="ERROR",
            request_data={"COD_PED_VENDA": cod_ped_venda},
            response_data=str(e),
            message=f"Falha ao forçar conferência no Horus: {e}"
        )
        raise HTTPException(status_code=500, detail=f"Erro ao forçar conferência no Horus: {e}")
    finally:
        await horus_client.close()


@router.get("/companies/{company_id}/logistics/orders/{cod_ped}/logs")
def get_order_logistics_logs(
    company_id: int,
    cod_ped: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Retorna o histórico de logs da esteira logística e conferência Horus/WMS do pedido (últimos 30 dias).
    """
    _assert_ownership(current_user, company_id)
    logs = db.query(LogisticsOrderLog).filter(
        LogisticsOrderLog.company_id == company_id,
        LogisticsOrderLog.cod_ped_venda == cod_ped
    ).order_by(LogisticsOrderLog.created_at.desc()).all()

    return [
        {
            "id": l.id,
            "action": l.action,
            "status": l.status,
            "request_data": json.loads(l.request_data) if l.request_data else None,
            "response_data": json.loads(l.response_data) if l.response_data else None,
            "message": l.message,
            "created_at": l.created_at.isoformat() if l.created_at else None
        }
        for l in logs
    ]


# --- Validação CEP ---

def _build_horus_clients(db, company_id: int):
    """Instancia HorusOrders + HorusClients compartilhando a mesma sessão de settings."""
    try:
        orders = HorusOrders(db, company_id)
        clients = HorusClients(db, company_id)
        return orders, clients, orders._settings
    except HorusConfigurationError as e:
        raise HTTPException(status_code=400, detail=f"Horus API não configurada: {e}")


def _get_cnpj_destino(db, company_id: int) -> str:
    """Obtém o CNPJ do destino (seller) via Company.document — padrão do projeto."""
    company = db.query(Company).filter(Company.id == company_id).first()
    if company and company.document:
        return "".join(c for c in str(company.document) if c.isdigit())
    return ""


async def _get_order_and_client(orders: HorusOrders, clients: HorusClients, settings, cod_ped: int, cod_filial: str, cnpj_destino: str = ""):
    """
    Busca cabeçalho do pedido via Busca_PedidosVenda e depois os dados cadastrais
    e de endereço do cliente via API Padrão do Horus: Busca_Cliente e Busca_EndCliente por COD_CLI.
    Retorna (ped_data, cli_data).
    """
    # 1. Busca pedido na API Horus
    cod_empresa = str(getattr(settings, 'horus_company', '') or '1').strip()
    params_ped = {
        "COD_EMPRESA": cod_empresa,
        "COD_FILIAL": str(cod_filial).strip(),
        "COD_PED_VENDA": str(cod_ped),
        "OFFSET": 0,
        "LIMIT": 1,
    }
    if getattr(settings, 'horus_legacy_pagination', False):
        params_ped.pop("OFFSET", None)
        params_ped.pop("LIMIT", None)

    res_ped = await orders.get("Busca_PedidosVenda", params=params_ped)

    ped_data = None
    if res_ped and isinstance(res_ped, list) and len(res_ped) > 0:
        first = res_ped[0]
        if not (first.get("Falha") or first.get("FALHA") == "S"):
            ped_data = first

    if not ped_data:
        raise HTTPException(
            status_code=404,
            detail=f"Pedido #{cod_ped} não encontrado no Horus (filial {cod_filial})."
        )

    # 2. Busca dados cadastrais do cliente via API Padrão do Horus (Busca_Cliente) usando COD_CLI
    cod_cli = str(ped_data.get("COD_CLI") or "").strip()
    if not cod_cli:
        raise HTTPException(status_code=422, detail="Pedido sem COD_CLI definido no Horus.")

    res_cli = await clients.get("Busca_Cliente", params={"COD_CLI": cod_cli})

    cli_data = None
    if res_cli and isinstance(res_cli, list) and len(res_cli) > 0:
        first_cli = res_cli[0]
        if not (first_cli.get("Falha") or first_cli.get("FALHA") == "S"):
            cli_data = dict(first_cli)

    if not cli_data:
        raise HTTPException(
            status_code=422,
            detail=f"Cliente COD_CLI={cod_cli} não localizado na API Padrão do Horus (Busca_Cliente)."
        )

    # Garante campos comuns esperados
    if not cli_data.get("CGCCPF_CLI"):
        cli_data["CGCCPF_CLI"] = cli_data.get("CPF") or cli_data.get("CNPJ") or ""

    # 3. Busca endereços do cliente via API Padrão do Horus (Busca_EndCliente) usando COD_CLI
    try:
        res_end = await clients.get("Busca_EndCliente", params={"COD_CLI": cod_cli})
        if res_end and isinstance(res_end, list) and len(res_end) > 0:
            ends = [e for e in res_end if isinstance(e, dict) and not (e.get("Falha") or e.get("FALHA") == "S")]
            if ends:
                # Prioridade: 1) Endereço marcado como STA_DEFAULT == 'S', 2) tipo ENTREGA (COD_TPO_END=2), 3) primeiro da lista
                selected_end = None
                for e in ends:
                    if str(e.get("STA_DEFAULT", "")).upper() == "S":
                        selected_end = e
                        break
                if not selected_end:
                    for e in ends:
                        if str(e.get("COD_TPO_END", "")) == "2":
                            selected_end = e
                            break
                if not selected_end:
                    selected_end = ends[0]

                # Mescla endereços com as chaves esperadas pela rotina de logística e ViaCEP
                cli_data["END_CLI"] = selected_end.get("DESC_ENDERECO") or ""
                cli_data["ENDERECO"] = selected_end.get("DESC_ENDERECO") or ""
                cli_data["NRO_END_CLI"] = str(selected_end.get("NUM_END") or "").strip()
                cli_data["NRO_END"] = str(selected_end.get("NUM_END") or "").strip()
                cli_data["COMPL_END_CLI"] = selected_end.get("COM_ENDERECO") or ""
                cli_data["COMPLEMENTO"] = selected_end.get("COM_ENDERECO") or ""
                cli_data["BAI_CLI"] = selected_end.get("NOM_BAIRRO") or ""
                cli_data["BAIRRO"] = selected_end.get("NOM_BAIRRO") or ""
                cli_data["CID_CLI"] = selected_end.get("NOM_LOCAL") or ""
                cli_data["CIDADE"] = selected_end.get("NOM_LOCAL") or ""
                cli_data["EST_CLI"] = selected_end.get("SIGLA_UF") or ""
                cli_data["UF"] = selected_end.get("SIGLA_UF") or ""
                cli_data["FONE_CLI"] = selected_end.get("TEL_ENDERECO") or selected_end.get("CEL_ENDERECO") or ""
                cli_data["TELEFONE"] = selected_end.get("TEL_ENDERECO") or selected_end.get("CEL_ENDERECO") or ""

        # Normaliza e aplica máscara com zero à frente antes de qualquer validação
        raw_cep = ""
        if selected_end:
            raw_cep = selected_end.get("CEP") or selected_end.get("CEP_CLI") or selected_end.get("DES_CEP") or ""
        if not raw_cep:
            raw_cep = cli_data.get("CEP_CLI") or cli_data.get("CEP") or cli_data.get("DES_CEP") or ""

        norm_cep = _normalize_cep(raw_cep)
        masked_cep = _mask_cep(norm_cep)

        cli_data["CEP_RAW"] = str(raw_cep)
        cli_data["CEP_NORMALIZADO"] = norm_cep
        cli_data["CEP_MASCARADO"] = masked_cep
        cli_data["CEP_CLI"] = masked_cep if masked_cep else norm_cep
        cli_data["CEP"] = masked_cep if masked_cep else norm_cep
        cli_data["DES_CEP"] = masked_cep if masked_cep else norm_cep
    except Exception as e_end:
        logger.warning(f"Erro ao buscar endereços do cliente COD_CLI={cod_cli} via Busca_EndCliente: {e_end}")

    return ped_data, cli_data


# --- Preflight (pré-validação sem enviar) ---

async def lookup_cep_with_fallback(
    cep: str,
    timeout: float = 6.0,
) -> Tuple[Optional[Dict[str, Any]], bool, Optional[str]]:
    """
    Consulta CEP com fallback resiliente:
      1. ViaCEP (viacep.com.br)
      2. BrasilAPI (brasilapi.com.br — agrega Correios, OpenCEP, WideNet)
      3. OpenCEP (opencep.com)
    Retorna: (dados_normalizados | None, confirmed_not_found: bool, error_detail | None)
    """
    cep_digits = "".join(ch for ch in str(cep or "") if ch.isdigit())
    if len(cep_digits) != 8:
        return None, True, f"CEP '{cep}' inválido (esperado 8 dígitos)."

    not_found_count = 0
    last_err: Optional[str] = None

    async with httpx.AsyncClient(timeout=timeout) as client:
        # 1. ViaCEP
        try:
            resp = await client.get(f"https://viacep.com.br/ws/{cep_digits}/json/")
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict) and not data.get("erro"):
                    return {
                        "cep": data.get("cep") or cep_digits,
                        "logradouro": data.get("logradouro") or "",
                        "bairro": data.get("bairro") or "",
                        "localidade": data.get("localidade") or "",
                        "uf": data.get("uf") or "",
                        "ibge": str(data.get("ibge") or "").strip(),
                        "provider": "ViaCEP",
                    }, False, None
                not_found_count += 1
            elif resp.status_code == 404:
                not_found_count += 1
        except Exception as e:
            last_err = f"ViaCEP: {e}"
            logger.debug(f"[Logistics.CEP] ViaCEP falhou para {cep_digits}: {e}")

        # 2. BrasilAPI (agrega OpenCEP / Correios / WideNet e retorna IBGE)
        try:
            resp = await client.get(f"https://brasilapi.com.br/api/cep/v1/{cep_digits}")
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict) and (data.get("city") or data.get("state")):
                    ibge_raw = data.get("ibge")
                    ibge_city = (
                        str(ibge_raw.get("city") or "").strip()
                        if isinstance(ibge_raw, dict)
                        else str(ibge_raw or "").strip()
                    )
                    svc = data.get("service") or "BrasilAPI"
                    return {
                        "cep": data.get("cep") or cep_digits,
                        "logradouro": data.get("street") or "",
                        "bairro": data.get("neighborhood") or "",
                        "localidade": data.get("city") or "",
                        "uf": data.get("state") or "",
                        "ibge": ibge_city,
                        "provider": f"BrasilAPI ({svc})",
                    }, False, None
            elif resp.status_code == 404:
                not_found_count += 1
        except Exception as e:
            last_err = f"BrasilAPI: {e}"
            logger.debug(f"[Logistics.CEP] BrasilAPI falhou para {cep_digits}: {e}")

        # 3. OpenCEP (fallback terciário)
        try:
            resp = await client.get(f"https://opencep.com/v1/{cep_digits}")
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict) and not data.get("error") and (data.get("localidade") or data.get("uf")):
                    return {
                        "cep": data.get("cep") or cep_digits,
                        "logradouro": data.get("logradouro") or "",
                        "bairro": data.get("bairro") or "",
                        "localidade": data.get("localidade") or "",
                        "uf": data.get("uf") or "",
                        "ibge": str(data.get("ibge") or "").strip(),
                        "provider": "OpenCEP",
                    }, False, None
            elif resp.status_code == 404:
                not_found_count += 1
        except Exception as e:
            last_err = f"OpenCEP: {e}"
            logger.debug(f"[Logistics.CEP] OpenCEP falhou para {cep_digits}: {e}")

    if not_found_count >= 2:
        return None, True, f"CEP {_mask_cep(cep_digits)} não encontrado nas bases ViaCEP/BrasilAPI/OpenCEP."
    return None, False, last_err or f"Não foi possível consultar o CEP {_mask_cep(cep_digits)} no momento."


@router.get("/companies/{company_id}/logistics/preflight/{cod_ped}")
async def preflight_logistics(
    company_id: int,
    cod_ped: int,
    cod_filial: str = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Executa TODAS as validações necessárias para envio ao WMS sem de fato enviar.
    Retorna lista de checks com status OK/ERROR/WARNING e detalhes para exibição ao operador.
    """
    _assert_ownership(current_user, company_id)

    from datetime import datetime, timezone

    checks = []  # list of {key, label, status: "ok"|"error"|"warning", detail: str}
    ped_data = None
    cli_data = None
    items_data = []
    cep = ""
    vcep_data = {}

    # ── 1. Configuração de logística ─────────────────────────────────
    log_settings = db.query(LogisticsSettings).filter(LogisticsSettings.company_id == company_id).first()
    if not log_settings or not log_settings.enabled:
        checks.append({
            "key": "logistics_config",
            "label": "Configuração de Logística WMS",
            "status": "error",
            "detail": "Integração não configurada ou inativa. Vá em Configurações → Logística WMS."
        })
        return {"can_send": False, "checks": checks, "order": None, "client": None, "items": []}

    checks.append({
        "key": "logistics_config",
        "label": f"Configuração WMS ({log_settings.provider})",
        "status": "ok",
        "detail": f"Provider: {log_settings.provider} | URL: {log_settings.api_url or 'não informada'}"
    })

    # ── 2. API Horus configurada ───────────────────────────────────────
    try:
        horus_orders, horus_clients, horus_settings = _build_horus_clients(db, company_id)
        checks.append({
            "key": "horus_config",
            "label": "API Horus configurada",
            "status": "ok",
            "detail": f"URL: {getattr(horus_settings, 'horus_url', '?')}"
        })
    except HTTPException as e:
        checks.append({
            "key": "horus_config",
            "label": "API Horus configurada",
            "status": "error",
            "detail": e.detail
        })
        return {"can_send": False, "checks": checks, "order": None, "client": None, "items": []}

    cnpj_destino = _get_cnpj_destino(db, company_id)

    try:
        # ── 3. Pedido encontrado no Horus ───────────────────────────────
        try:
            ped_data, cli_data = await _get_order_and_client(
                horus_orders, horus_clients, horus_settings, cod_ped, cod_filial, cnpj_destino
            )
            checks.append({
                "key": "order_found",
                "label": f"Pedido #{cod_ped} localizado no Horus",
                "status": "ok",
                "detail": f"Status: {ped_data.get('STATUS_PEDIDO_VENDA') or ped_data.get('STA_PEDIDO_VENDA') or '?'} | Cliente: {cli_data.get('NOM_CLI') or cli_data.get('NOME') or '?'} (COD_CLI: {ped_data.get('COD_CLI')})"
            })
        except HTTPException as e:
            checks.append({
                "key": "order_found",
                "label": f"Pedido #{cod_ped} no Horus",
                "status": "error",
                "detail": e.detail
            })
            return {"can_send": False, "checks": checks, "order": None, "client": None, "items": []}
        except Exception as e:
            logger.error(f"Erro ao consultar pedido #{cod_ped} no Horus: {e}")
            checks.append({
                "key": "order_found",
                "label": f"Falha de conexão com a API do Horus",
                "status": "error",
                "detail": f"Não foi possível conectar à API do Horus: {str(e)}. Verifique se a URL e Porta nas configurações da empresa estão corretas e acessíveis."
            })
            return {"can_send": False, "checks": checks, "order": None, "client": None, "items": []}

        # ── 4. Status do pedido (deve ser LEX para enviar) ─────────────
        sta = str(ped_data.get("STATUS_PEDIDO_VENDA") or ped_data.get("STA_PEDIDO_VENDA") or "").upper().strip()
        if sta == "LEX":
            checks.append({
                "key": "order_status",
                "label": "Status do pedido elegível para envio",
                "status": "ok",
                "detail": f"Status atual: LEX (Em Expedição) — elegível para envio à logística."
            })
        elif sta in ["FAT", "NF"]:
            checks.append({
                "key": "order_status",
                "label": "Status do pedido elegível para envio",
                "status": "warning",
                "detail": f"Pedido com status {sta} — já pode ter NF emitida. Verifique se ainda precisa enviar ao WMS."
            })
        else:
            checks.append({
                "key": "order_status",
                "label": "Status do pedido elegível para envio",
                "status": "warning",
                "detail": f"Status atual: {sta or '?'}. Recomendado: LEX (Em Expedição)."
            })

        # ── 5. Dados do cliente ────────────────────────────────────────
        doc_cli = _only_digits(cli_data.get("CGCCPF_CLI") or cli_data.get("CNPJ") or cli_data.get("CPF") or "")
        nome_cli = str(cli_data.get("NOM_CLI") or cli_data.get("NOME") or "").strip()
        email_cli = str(cli_data.get("EMAIL_CLI") or cli_data.get("EMAIL") or "").strip()

        client_issues = []
        if not doc_cli:
            client_issues.append("CPF/CNPJ não preenchido no Horus")
        if not nome_cli:
            client_issues.append("Nome do cliente vazio")
        if not email_cli:
            client_issues.append("E-mail não preenchido (não bloqueia envio)")

        if client_issues:
            has_blocker = any("preenchido" in i and "E-mail" not in i for i in client_issues)
            checks.append({
                "key": "client_data",
                "label": "Dados cadastrais do cliente",
                "status": "error" if has_blocker else "warning",
                "detail": " | ".join(client_issues)
            })
        else:
            checks.append({
                "key": "client_data",
                "label": "Dados cadastrais do cliente",
                "status": "ok",
                "detail": f"{nome_cli} | Doc: {doc_cli} | Email: {email_cli or 'não informado'}"
            })

        # ── 6. Endereço completo ────────────────────────────────────────
        end = str(cli_data.get("END_CLI") or cli_data.get("ENDERECO") or "").strip()
        nro = str(cli_data.get("NRO_END_CLI") or cli_data.get("NRO_END") or "").strip()
        bai = str(cli_data.get("BAI_CLI") or cli_data.get("BAIRRO") or "").strip()
        cid = str(cli_data.get("CID_CLI") or cli_data.get("CIDADE") or "").strip()
        uf  = str(cli_data.get("EST_CLI") or cli_data.get("UF") or "").strip()

        addr_issues = []
        if not end: addr_issues.append("Logradouro vazio")
        if not nro: addr_issues.append("Número vazio")
        if not bai: addr_issues.append("Bairro vazio")
        if not cid: addr_issues.append("Cidade vazia")
        if not uf:  addr_issues.append("UF vazia")

        if addr_issues:
            checks.append({
                "key": "client_address",
                "label": "Endereço de entrega completo",
                "status": "warning",
                "detail": " | ".join(addr_issues) + " — ViaCEP preencherá automaticamente campos faltantes."
            })
        else:
            checks.append({
                "key": "client_address",
                "label": "Endereço de entrega completo",
                "status": "ok",
                "detail": f"{end}, {nro}{' — ' + bai if bai else ''}, {cid}/{uf}"
            })

        # ── 7. CEP válido (ViaCEP) ─────────────────────────────────────
        cep_raw = cli_data.get("CEP_NORMALIZADO") or cli_data.get("CEP_CLI") or cli_data.get("CEP") or cli_data.get("DES_CEP") or ""
        cep = _normalize_cep(cep_raw)
        cep_mascarado = _mask_cep(cep)

        if _is_international_cep(cep_raw):
            checks.append({
                "key": "cep_valid",
                "label": f"CEP {cep_mascarado} (Cliente Internacional)",
                "status": "ok",
                "detail": "CEP 99999-999 identificado como cliente internacional — validação de ViaCEP dispensada."
            })
        elif not cep or len(cep) != 8:
            checks.append({
                "key": "cep_valid",
                "label": "CEP do cliente",
                "status": "error",
                "detail": f"CEP {cep_mascarado or cep_raw or 'ausente'} inválido no cadastro do cliente no Horus (esperado 8 dígitos com máscara 00000-000)."
            })
        else:
            vcep_found, cep_not_found, cep_net_err = await lookup_cep_with_fallback(cep, timeout=6.0)
            if vcep_found:
                vcep_data = vcep_found
                checks.append({
                    "key": "cep_valid",
                    "label": f"CEP {cep_mascarado} válido ({vcep_found.get('provider', 'ViaCEP')})",
                    "status": "ok",
                    "detail": f"{vcep_found.get('logradouro','')}, {vcep_found.get('bairro','')}, {vcep_found.get('localidade','')}/{vcep_found.get('uf','')}"
                })
            elif cep_not_found:
                checks.append({
                    "key": "cep_valid",
                    "label": f"CEP {cep_mascarado} não localizado",
                    "status": "error",
                    "detail": cep_net_err or f"CEP {cep_mascarado} não encontrado no ViaCEP/BrasilAPI. Corrija o endereço no Horus ou use Forçar Envio MKT."
                })
            else:
                checks.append({
                    "key": "cep_valid",
                    "label": f"CEP {cep_mascarado}",
                    "status": "warning",
                    "detail": f"Não foi possível validar o CEP nas APIs externas ({cep_net_err}). O envio tentará prosseguir."
                })

        # ── 8. Itens do pedido ─────────────────────────────────────────
        cod_empresa = str(getattr(horus_settings, 'horus_company', '') or '1').strip()
        params_itens = {
            "COD_PED_VENDA": str(cod_ped),
            "COD_EMPRESA": cod_empresa,
            "COD_FILIAL": str(cod_filial).strip(),
            "OFFSET": 0,
            "LIMIT": 500,
        }
        if getattr(horus_settings, 'horus_legacy_pagination', False):
            params_itens.pop("OFFSET", None)
            params_itens.pop("LIMIT", None)

        res_itens = await horus_orders.get("Busca_ItensPedidosVenda", params=params_itens)
        if res_itens and isinstance(res_itens, list):
            items_data = [i for i in res_itens if not (i.get("Falha") or i.get("FALHA") == "S")]

        if not items_data:
            checks.append({
                "key": "order_items",
                "label": "Itens do pedido",
                "status": "error",
                "detail": "Nenhum item encontrado para este pedido no Horus. Verifique se os itens foram inseridos corretamente."
            })
        else:
            qtd_total = sum(_parse_float(i.get("QT_PEDIDA") or i.get("QTD_PEDIDA") or 0) for i in items_data)
            checks.append({
                "key": "order_items",
                "label": f"Itens do pedido ({len(items_data)} SKU{'s' if len(items_data) > 1 else ''})",
                "status": "ok",
                "detail": f"{len(items_data)} item(ns) | Qtd total: {qtd_total:.0f} un."
            })

        # ── 9. Já na fila? ─────────────────────────────────────────────
        existing = db.query(LogisticsOrder).filter(
            LogisticsOrder.company_id == company_id,
            LogisticsOrder.cod_ped_venda == cod_ped
        ).first()
        if existing and existing.situation in ["IN_LOGISTICS", "CHECKED", "INVOICED"] and existing.id_ord_sys_log:
            checks.append({
                "key": "queue_status",
                "label": "Situação na fila de logística",
                "status": "error",
                "detail": f"Pedido já registrado no WMS com remessa #{existing.id_ord_sys_log} ({existing.situation}). Não pode ser reenviado."
            })
        elif existing and existing.situation == "CEP_INVALID":
            checks.append({
                "key": "queue_status",
                "label": "Situação na fila de logística",
                "status": "ok",
                "detail": f"Pedido com CEP mascarado ({cep_mascarado}). Elegível para envio ao WMS."
            })
        else:
            checks.append({
                "key": "queue_status",
                "label": "Situação na fila de logística",
                "status": "ok",
                "detail": "Pedido elegível para envio (não está na fila ou pendente de confirmação no WMS)."
            })

    finally:
        await horus_orders.close()
        await horus_clients.close()

    # ── Resultado final ────────────────────────────────────────────────
    has_errors = any(c["status"] == "error" for c in checks)

    # Resumo do valor do pedido
    valor_total = _parse_float(ped_data.get("VLR_TOTAL_LIQUIDO") or ped_data.get("VLR_TOTAL_PEDIDO") or 0) if ped_data else 0.0

    return {
        "can_send": not has_errors,
        "checks": checks,
        "order": {
            "cod_ped_venda": cod_ped,
            "cod_pedido_origem": ped_data.get("COD_PEDIDO_ORIGEM") if ped_data else None,
            "status": sta if ped_data else None,
            "valor_total": valor_total,
        } if ped_data else None,
        "client": {
            "cod_cli": ped_data.get("COD_CLI") if ped_data else None,
            "nome": str(cli_data.get("NOM_CLI") or cli_data.get("NOME") or "") if cli_data else None,
            "documento": doc_cli if cli_data else None,
            "cep": _mask_cep(cep) if cep else None,
            "endereco": f"{vcep_data.get('logradouro') or end}, {nro}" if (vcep_data or end) else None,
        } if cli_data else None,
        "items": [
            {
                "cod_item": i.get("COD_ITEM") or i.get("BARRAS_ISBN"),
                "nom_item": i.get("NOM_ITEM") or i.get("DESC_ITEM"),
                "qtd": _parse_float(i.get("QT_PEDIDA") or i.get("QTD_PEDIDA") or 0),
                "vlr_unitario": _parse_float(i.get("VLR_PRECO") or i.get("VLR_UNITARIO") or 0),
            }
            for i in items_data
        ],
    }



@router.post("/companies/{company_id}/logistics/validate-cep/{cod_ped}")
async def validate_cep(
    company_id: int,
    cod_ped: int,
    cod_filial: str = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Valida o CEP do endereço de entrega do cliente do pedido.
    Fluxo: Busca_PedidosVenda → COD_CLI → Busca_ClienteB2B → CEP → ViaCEP
    NENHUMA consulta SQL direta ao banco do Horus.
    """
    _assert_ownership(current_user, company_id)

    # 1. Instancia clientes da API Horus REST
    orders, clients, settings = _build_horus_clients(db, company_id)
    cnpj_destino = _get_cnpj_destino(db, company_id)

    # 2. Busca pedido + cliente via API Horus
    try:
        ped_data, cli_data = await _get_order_and_client(orders, clients, settings, cod_ped, cod_filial, cnpj_destino)
    finally:
        await orders.close()
        await clients.close()

    # 3. Extrai CEP do endereço do cliente
    cep_raw = (
        cli_data.get("CEP_NORMALIZADO") or
        cli_data.get("CEP_CLI") or
        cli_data.get("CEP") or
        cli_data.get("DES_CEP") or
        ""
    )
    cep = _normalize_cep(cep_raw)
    cep_mascarado = _mask_cep(cep)

    if _is_international_cep(cep_raw):
        # Cliente internacional: dispensa consulta ao ViaCEP e aprova diretamente
        from datetime import datetime, timezone
        order = db.query(LogisticsOrder).filter(
            LogisticsOrder.company_id == company_id,
            LogisticsOrder.cod_ped_venda == cod_ped
        ).first()
        if not order:
            order = LogisticsOrder(company_id=company_id, cod_ped_venda=cod_ped)
            db.add(order)
        order.cep_validated = True
        order.cep_checked_at = datetime.now(timezone.utc)
        order.cep_error_detail = None
        if order.situation == "CEP_INVALID":
            order.situation = "PENDING_SEND"
        db.commit()
        return {
            "cod_ped_venda": cod_ped,
            "cep": cep,
            "cep_masked": cep_mascarado,
            "valid": True,
            "international": True,
            "address": {
                "logradouro": cli_data.get("END_CLI") or cli_data.get("ENDERECO") or "Internacional",
                "bairro": cli_data.get("BAI_CLI") or cli_data.get("BAIRRO") or "",
                "localidade": cli_data.get("CID_CLI") or cli_data.get("CIDADE") or "Exterior",
                "uf": cli_data.get("EST_CLI") or cli_data.get("UF") or "EX"
            }
        }

    if not cep or len(cep) != 8:
        # CEP ausente ou malformado — registra e retorna erro
        from datetime import datetime, timezone
        order = db.query(LogisticsOrder).filter(
            LogisticsOrder.company_id == company_id,
            LogisticsOrder.cod_ped_venda == cod_ped
        ).first()
        if not order:
            order = LogisticsOrder(company_id=company_id, cod_ped_venda=cod_ped)
            db.add(order)
        order.cep_validated = False
        order.cep_checked_at = datetime.now(timezone.utc)
        order.cep_error_detail = f"CEP {cep_mascarado or cep_raw or 'ausente'} inválido no cadastro do cliente no Horus."
        db.commit()
        raise HTTPException(
            status_code=422,
            detail=f"CEP {cep_mascarado or 'não preenchido'} inválido no Horus (COD_CLI={cli_data.get('COD_CLI')})."
        )

    # 4. Valida CEP com fallback (ViaCEP -> BrasilAPI -> OpenCEP)
    vcep_found, cep_not_found, cep_err = await lookup_cep_with_fallback(cep, timeout=8.0)
    valid = bool(vcep_found)
    detail = "" if valid else (cep_err or f"CEP {_mask_cep(cep)} não encontrado nas bases ViaCEP/BrasilAPI.")
    address = vcep_found or {}

    # 5. Persiste resultado na fila logística
    from datetime import datetime, timezone
    order = db.query(LogisticsOrder).filter(
        LogisticsOrder.company_id == company_id,
        LogisticsOrder.cod_ped_venda == cod_ped
    ).first()
    if not order:
        order = LogisticsOrder(company_id=company_id, cod_ped_venda=cod_ped)
        db.add(order)

    order.cep_validated = valid
    order.cep_checked_at = datetime.now(timezone.utc)
    order.cep_error_detail = detail if not valid else None
    if not valid and order.situation not in ["IN_LOGISTICS", "CHECKED", "INVOICED"]:
        order.situation = "CEP_INVALID"
    db.commit()

    if not valid:
        raise HTTPException(
            status_code=422,
            detail=detail or f"CEP {_mask_cep(cep)} inválido — corrija o endereço no Horus."
        )

    return {
        "cod_ped_venda": cod_ped,
        "cep": cep,
        "cep_masked": _mask_cep(cep),
        "valid": True,
        "address": address
    }


# --- Envio ---

@router.post("/companies/{company_id}/logistics/send/{cod_ped}")
async def send_to_logistics(
    company_id: int,
    cod_ped: int,
    cod_filial: Optional[str] = Query(None),
    force: bool = Query(False, description="Força a subida do pedido para o WMS MKT ignorando bloqueio do ViaCEP e usando os dados diretos do Horus"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Envia pedido para o WMS de logística.
    Fluxo:
      1. Valida situação na fila local (bloqueia se já possui remessa confirmada no WMS)
      2. Busca_PedidosVenda → COD_CLI → Busca_Cliente (API Horus REST)
      3. Valida CEP via ViaCEP (se force=True, não bloqueia quando ViaCEP não localiza o CEP — usa endereço direto do Horus)
      4. Busca_ItensPedidosVenda (API Horus REST)
      5. Monta payload e envia ao WMS (MKT ou outro provider)
    NENHUMA consulta SQL direta ao banco do Horus.
    """
    _assert_ownership(current_user, company_id)

    # 1. Verifica situação na fila
    order = db.query(LogisticsOrder).filter(
        LogisticsOrder.company_id == company_id,
        LogisticsOrder.cod_ped_venda == cod_ped
    ).first()
    if not order:
        order = LogisticsOrder(company_id=company_id, cod_ped_venda=cod_ped)
        db.add(order)
        db.commit()
        db.refresh(order)

    if order.situation in ["IN_LOGISTICS", "CHECKED", "INVOICED"] and order.id_ord_sys_log:
        raise HTTPException(
            status_code=409,
            detail=f"Pedido já encontra-se na situação {order.situation} com remessa #{order.id_ord_sys_log}."
        )

    # 2. Verifica configuração logística
    log_settings = db.query(LogisticsSettings).filter(
        LogisticsSettings.company_id == company_id
    ).first()
    if not log_settings or not log_settings.enabled:
        raise HTTPException(
            status_code=400,
            detail="Integração de logística não configurada ou inativa. Configure em Configurações → Logística WMS."
        )

    # 3. Instancia API Horus REST
    horus_orders, horus_clients, horus_settings = _build_horus_clients(db, company_id)
    cnpj_destino = _get_cnpj_destino(db, company_id)
    effective_filial = str(
        cod_filial
        or getattr(horus_settings, "horus_sql_cod_filial", None)
        or getattr(horus_settings, "horus_branch", None)
        or "1"
    ).strip()

    try:
        # 4. Busca pedido + cliente via API Horus REST
        ped_data, cli_data = await _get_order_and_client(
            horus_orders, horus_clients, horus_settings, cod_ped, effective_filial, cnpj_destino
        )

        status_erp_now = str(ped_data.get("STATUS_PEDIDO_VENDA") or ped_data.get("STA_PEDIDO_VENDA") or "").strip().upper()
        if status_erp_now in ("CAN", "CA"):
            order.situation = "CANCELLED"
            order.status_horus = "CAN"
            order.error_log = None
            order.cep_error_detail = None
            db.commit()
            raise HTTPException(
                status_code=422,
                detail=f"Pedido #{cod_ped} está Cancelado (CAN) no Horus (filial {effective_filial}) e não pode ser enviado ao WMS."
            )

        # 5. Valida CEP do cliente via ViaCEP
        cep_raw = (
            cli_data.get("CEP_NORMALIZADO") or
            cli_data.get("CEP_CLI") or
            cli_data.get("CEP") or
            cli_data.get("DES_CEP") or
            ""
        )
        cep = _normalize_cep(cep_raw)
        cep_mascarado = _mask_cep(cep)

        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)

        vcep_data = {}
        if _is_international_cep(cep_raw):
            order.cep_validated = True
            order.cep_checked_at = now
            order.cep_error_detail = None
            if order.situation == "CEP_INVALID":
                order.situation = "PENDING_SEND"
        else:
            if not cep or len(cep) != 8:
                if not force:
                    order.situation = "CEP_INVALID"
                    order.cep_validated = False
                    order.cep_error_detail = f"CEP {cep_mascarado or cep_raw or 'ausente'} inválido no cadastro do cliente no Horus."
                    order.cep_checked_at = now
                    db.commit()
                    raise HTTPException(
                        status_code=422,
                        detail=f"CEP {cep_mascarado or 'não informado'} inválido — corrija o endereço no Horus."
                    )
                logger.warning(f"[Logistics.send] Envio FORÇADO para pedido #{cod_ped} com CEP fora do padrão ({cep_raw}). Prosseguindo com dados do Horus.")
            else:
                # Consulta CEP com fallback resiliente (ViaCEP -> BrasilAPI -> OpenCEP)
                vcep_found, cep_not_found, cep_err = await lookup_cep_with_fallback(cep, timeout=5.0 if force else 8.0)
                if vcep_found:
                    vcep_data = vcep_found
                elif cep_not_found:
                    if not force:
                        order.situation = "CEP_INVALID"
                        order.cep_validated = False
                        order.cep_checked_at = now
                        order.cep_error_detail = cep_err or f"CEP {cep_mascarado} inválido — não encontrado no ViaCEP/BrasilAPI."
                        db.commit()
                        raise HTTPException(
                            status_code=422,
                            detail=f"⚠️ {order.cep_error_detail} Corrija o endereço no Horus ou use Forçar Envio MKT."
                        )
                    vcep_data = {}
                    logger.warning(f"[Logistics.send] Envio FORÇADO para pedido #{cod_ped}: CEP {cep_mascarado} não localizado nas bases externas — enviando com endereço do Horus.")
                else:
                    vcep_data = {}
                    logger.warning(f"[Logistics.send] APIs de CEP indisponíveis para {cep} ({cep_err}). Prosseguindo com endereço do Horus.")

            order.cep_validated = True
            order.cep_checked_at = now
            order.cep_error_detail = None

        # 6. Busca itens do pedido via API Horus REST
        cod_empresa = str(getattr(horus_settings, 'horus_company', '') or '1').strip()
        params_itens = {
            "COD_PED_VENDA": str(cod_ped),
            "COD_EMPRESA": cod_empresa,
            "COD_FILIAL": effective_filial,
            "OFFSET": 0,
            "LIMIT": 10000,
        }
        if getattr(horus_settings, 'horus_legacy_pagination', False):
            params_itens.pop("OFFSET", None)
            params_itens.pop("LIMIT", None)

        res_itens = await horus_orders.get("Busca_ItensPedidosVenda", params=params_itens)
        items_data = []
        if res_itens and isinstance(res_itens, list):
            items_data = [i for i in res_itens if not (i.get("Falha") or i.get("FALHA") == "S")]

        if not items_data:
            raise HTTPException(
                status_code=422,
                detail=f"Pedido #{cod_ped} não possui itens localizados no Horus (filial {effective_filial})."
            )

        # 7. Monta payload no formato exato esperado pelo WMS MKT
        try:
            operacao_id = int(log_settings.operator_id or 0)
        except Exception:
            operacao_id = 0

        # Datas e valores
        dat_ped = str(ped_data.get("DAT_PEDIDO") or "").split("T")[0]
        if not dat_ped:
            dat_ped = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        # Endereço normalizado com sobreposição de dados do ViaCEP quando disponíveis
        logradouro = vcep_data.get("logradouro") or _fval(cli_data.get("END_CLI") or cli_data.get("ENDERECO") or "")
        bairro     = vcep_data.get("bairro")     or _fval(cli_data.get("BAI_CLI") or cli_data.get("BAIRRO") or "")
        cidade     = vcep_data.get("localidade") or _fval(cli_data.get("CID_CLI") or cli_data.get("CIDADE") or "")
        uf         = vcep_data.get("uf")         or _fval(cli_data.get("EST_CLI") or cli_data.get("UF") or "")
        numero     = _fval(cli_data.get("NRO_END_CLI") or cli_data.get("NRO_END") or "S/N")
        complemento = _fval(cli_data.get("COMPL_END_CLI") or cli_data.get("COMPLEMENTO") or "")
        ibge_cidade = int(vcep_data.get("ibge") or 0) if vcep_data.get("ibge") else 0

        # Monta itens com cProd, cEAN, xProd, quantidade
        mkt_itens = []
        for i in items_data:
            c_prod = _fval(i.get("COD_ITEM") or i.get("BARRAS_ISBN") or "")
            c_ean = _fval(i.get("BARRAS_ISBN") or i.get("COD_ITEM") or "")
            x_prod = _fval(i.get("NOM_ITEM") or i.get("DESC_ITEM") or "")
            qtd = _parse_float(i.get("QT_PEDIDA") or i.get("QTD_PEDIDA") or 1.0)
            mkt_itens.append({
                "cProd": c_prod,
                "cEAN": c_ean,
                "xProd": x_prod,
                "fluxo_logistico_id": 0,
                "quantidade": qtd,
            })

        nome_cli = _fval(cli_data.get("NOM_CLI") or cli_data.get("NOME") or "")
        fantasia = _fval(cli_data.get("NOM_REDUZIDO") or nome_cli)
        doc_cli = _only_digits(cli_data.get("CGCCPF_CLI") or cli_data.get("CNPJ") or cli_data.get("CPF") or "")
        rg_ie = _fval(cli_data.get("INSC_ESTADUAL") or cli_data.get("RG") or cli_data.get("IE_CLI") or "ISENTO")
        email_cli = _fval(cli_data.get("EMAIL") or cli_data.get("EMAIL_CLI") or "")
        tel_cli = _fval(cli_data.get("FONE_CLI") or cli_data.get("TELEFONE") or cli_data.get("CEL_CLI") or "")

        cnpj_transp = _only_digits(ped_data.get("CNPJ_TRANSP") or ped_data.get("CPF_CNPJ_TRANSP") or cnpj_destino)

        payload = {
            "operacao_id": operacao_id,
            "pedidos": [{
                "pedido": {
                    "codigo": int(cod_ped),
                    "nfe_chave": None,
                    "nfe_numero": None,
                    "data": dat_ped,
                    "nfe_xml_url": None,
                },
                "comprador": {
                    "nome_razao": nome_cli,
                    "fantasia": fantasia,
                    "cpf_cnpj": doc_cli,
                    "rg_insc_estadual": rg_ie,
                    "email": email_cli,
                    "telefone": tel_cli,
                    "logradouro": logradouro,
                    "numero": numero,
                    "complemento": complemento,
                    "bairro": bairro,
                    "municipio": cidade,
                    "uf": uf,
                    "ibge_cidade_id": ibge_cidade,
                    "ibge_estado_id": 0,
                    "cep": _mask_cep(cep),
                },
                "transporte": {
                    "nome_razao": _fval(ped_data.get("NOM_TRANSP") or "LOGISTICA"),
                    "fantasia": _fval(ped_data.get("NOM_TRANSP") or "LOGISTICA"),
                    "cpf_cnpj": cnpj_transp,
                    "modFrete": 0,
                    "valor": 0.0,
                    "volumes": 1,
                    "servico": _fval(ped_data.get("NOM_TRANSP") or "LOGISTICA"),
                    "etiqueta_url": None,
                },
                "entrega": {
                    "logradouro": logradouro,
                    "numero": numero,
                    "complemento": complemento,
                    "bairro": bairro,
                    "municipio": cidade,
                    "uf": uf,
                    "ibge_cidade_id": ibge_cidade,
                    "ibge_estado_id": 0,
                    "cep": _mask_cep(cep),
                },
                "pedido_itens": mkt_itens,
            }]
        }

        # 7.1. Checagem prévia: verifica se o pedido já foi integrado ao WMS MKT anteriormente
        provider = LogisticsProvider.factory(log_settings.provider, log_settings)
        try:
            existing_wms = await provider.get_order_by_ref(cod_ped)
            if existing_wms:
                rem_m = existing_wms.get("RemessaPedido") or {}
                leg_m = existing_wms.get("LegadoPedido") or {}
                mov_m = existing_wms.get("Movimento") or {}
                legado_id = leg_m.get("id") or rem_m.get("id") or mov_m.get("id") or existing_wms.get("id")
                if legado_id:
                    order.situation = "IN_LOGISTICS"
                    order.id_ord_sys_log = str(legado_id)
                    order.error_log = None
                    order.cep_error_detail = None
                    order.cep_validated = True
                    order.sent_at = order.sent_at or now
                    order.cod_cli = int(cli_data.get("COD_CLI") or 0) or None
                    order.status_horus = "IMP"
                    db.commit()

                    _record_logistics_log(
                        db=db,
                        company_id=company_id,
                        cod_ped_venda=cod_ped,
                        action="FORCE_SEND_WMS" if force else "SEND_WMS",
                        status="SUCCESS",
                        request_data={"cod_ped": cod_ped, "cod_filial": effective_filial, "force": force},
                        response_data=existing_wms,
                        message=f"Pedido #{cod_ped} já constava integrado no WMS ({log_settings.provider}) sob a remessa #{order.id_ord_sys_log}. Vinculado com sucesso."
                    )
                    return {
                        "success": True,
                        "cod_ped_venda": cod_ped,
                        "id_ord_sys_log": order.id_ord_sys_log,
                        "situation": order.situation,
                        "cep": _mask_cep(cep),
                        "message": f"Pedido #{cod_ped} já estava integrado no WMS ({log_settings.provider}) com remessa #{order.id_ord_sys_log}. Vinculado com sucesso.",
                    }
        except Exception as e_wms_pre:
            logger.debug(f"[Logistics.send] Checagem prévia no WMS para ref {cod_ped}: {e_wms_pre}")

        # 8. Envia ao WMS via provider
        res = await provider.send_order(payload)

        # 9. Registra sucesso na fila
        order.situation = "IN_LOGISTICS"
        order.sent_at = now
        order.status_horus = str(ped_data.get("STATUS_PEDIDO_VENDA") or ped_data.get("STA_PEDIDO_VENDA") or "LEX")
        order.cod_cli = int(cli_data.get("COD_CLI") or 0) or None
        legado_id = _extract_legado_id(res)
        if not legado_id:
            try:
                ref_order = await provider.get_order_by_ref(cod_ped)
                if ref_order:
                    rem_m = ref_order.get("RemessaPedido") or {}
                    leg_m = ref_order.get("LegadoPedido") or {}
                    mov_m = ref_order.get("Movimento") or {}
                    legado_id = leg_m.get("id") or rem_m.get("id") or mov_m.get("id") or ref_order.get("id")
            except Exception as e_ref:
                logger.debug(f"[Logistics.send] Não foi possível obter remessa_id de imediato por ref: {e_ref}")

        order.id_ord_sys_log = str(legado_id) if legado_id else None
        order.error_log = None
        order.cep_error_detail = None
        db.commit()

        _record_logistics_log(
            db=db,
            company_id=company_id,
            cod_ped_venda=cod_ped,
            action="FORCE_SEND_WMS" if force else "SEND_WMS",
            status="SUCCESS",
            request_data=payload,
            response_data=res,
            message=f"Pedido #{cod_ped} {'forçado e ' if force else ''}enviado com sucesso à logística ({log_settings.provider}). Remessa #{order.id_ord_sys_log}."
        )

        return {
            "success": True,
            "cod_ped_venda": cod_ped,
            "id_ord_sys_log": order.id_ord_sys_log,
            "situation": order.situation,
            "cep": _mask_cep(cep),
            "message": f"Pedido #{cod_ped} {'forçado e ' if force else ''}enviado com sucesso à logística ({log_settings.provider})." + (f" Remessa #{order.id_ord_sys_log}." if order.id_ord_sys_log else ""),
        }

    except HTTPException:
        db.commit()
        raise
    except Exception as e:
        logger.error(f"[Logistics.send] Erro ao enviar pedido {cod_ped} para logística: {e}", exc_info=True)
        order.situation = "PENDING_SEND"
        order.error_log = str(e)[:500]
        db.commit()
        _record_logistics_log(
            db=db,
            company_id=company_id,
            cod_ped_venda=cod_ped,
            action="FORCE_SEND_WMS" if force else "SEND_WMS",
            status="ERROR",
            request_data={"cod_ped": cod_ped, "cod_filial": effective_filial, "force": force},
            response_data=str(e),
            message=f"Falha no envio do pedido #{cod_ped} para logística: {e}"
        )
        err_msg = str(e)
        if isinstance(e, KeyError):
            err_msg = f"Chave de dados ausente ({e})"
        raise HTTPException(status_code=500, detail=f"Erro ao enviar pedido para logística: {err_msg}")
    finally:
        await horus_orders.close()
        await horus_clients.close()
