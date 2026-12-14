"""
API Dropship — Integração Hub-Erdos / Hórus ERP
Prefixo: /dropship
Versão API Hórus mínima: v.01.127

Fluxo completo:
1. Configurar token Erdos + customer vinculado + params fiscais em POST /dropship/config/{company_id}
2. Sincronizar pedidos: POST /dropship/orders/{company_id}/sync
   → Baixa pedidos do Hub, armazena documentos localmente (URLs expiram em 1h)
3. Enviar pedido ao Hórus: POST /dropship/orders/{company_id}/{order_id}/send-to-horus
   → Cria 2 pedidos no Hórus: remessa (6.923 c/ baixa estoque) + venda (6.118 s/ baixa estoque)
4. Confirmar despacho: POST /dropship/orders/{company_id}/{order_id}/confirm-dispatch
   → Envia tracking + chave NF-e 6.923 para o Hub-Erdos
"""
import os
import re
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Any, Dict

log = logging.getLogger(__name__)

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.core.dependencies import get_current_user
from app.models.user import User, UserRole
from app.models.dropship import DropshipConfig, DropshipOrder
from app.models.dropship_price_table import DropshipPriceTable
from app.models.dropship_erdos_credential import DspErdosCredential
from app.models.company import Company
from app.models.company_settings import CompanySettings
from app.models.customer import Customer
from app.integrators.erdos_client import ErdosClient, ErdosClientError
from app.integrators.horus_logistics import HorusLogisticsClient
from fastapi import UploadFile, File
from datetime import date
import io
from app.core.upload_security import validate_file_size_and_extension, read_file_safely

router = APIRouter()


# ==============================================================================
# HELPERS
# ==============================================================================

def _require_master(current_user: User):
    if current_user.type not in [UserRole.MASTER]:
        raise HTTPException(status_code=403, detail="Acesso restrito a administradores.")


def _require_seller_or_master(current_user: User, company_id: int):
    """Permite MASTER acessar qualquer company; SELLER apenas a própria."""
    if current_user.type == UserRole.MASTER:
        return
    if current_user.type == UserRole.SELLER and current_user.company_id == company_id:
        return
    raise HTTPException(status_code=403, detail="Acesso negado.")


def _get_config_or_404(db: Session, company_id: int) -> DropshipConfig:
    config = db.query(DropshipConfig).filter(
        DropshipConfig.company_id == company_id,
        DropshipConfig.provider == "ERDOS"
    ).first()
    if not config:
        raise HTTPException(status_code=404, detail="Configuração Dropship não encontrada para esta empresa.")
    return config


def _build_erdos_client(config: DropshipConfig) -> ErdosClient:
    if not config.enabled:
        raise HTTPException(status_code=400, detail="Integração Dropship está desativada para esta empresa.")
    if not config.api_token or not config.api_base_url:
        raise HTTPException(status_code=400, detail="Token ou URL base do Hub-Erdos não configurados.")
    return ErdosClient(base_url=config.api_base_url, api_key=config.api_token)


def _build_erdos_client_from_cred(config: DropshipConfig, cred: DspErdosCredential) -> ErdosClient:
    """Constrói ErdosClient usando o token de uma credencial específica."""
    if not config.enabled:
        raise HTTPException(status_code=400, detail="Integração Dropship está desativada para esta empresa.")
    if not cred.api_token or not config.api_base_url:
        raise HTTPException(status_code=400, detail="Token ou URL base do Hub-Erdos não configurados.")
    return ErdosClient(base_url=config.api_base_url, api_key=cred.api_token)


def _ensure_credentials_migrated(config: DropshipConfig, db) -> None:
    """
    Migração automática one-time: se o seller possui api_token em dsp_config mas
    ainda não tem credenciais em dsp_erdos_credential, cria a primeira credencial
    (is_primary=True) e vincula os registros orphan de dsp_price_table.
    Ignora silenciosamente se customer não estiver configurado.
    """
    if not config.api_token:
        return
    count = db.query(DspErdosCredential).filter(
        DspErdosCredential.config_id == config.id
    ).count()
    if count > 0:
        return  # já migrado

    if not config.horus_customer_id:
        return  # não pode migrar sem customer

    cred = DspErdosCredential(
        company_id=config.company_id,
        config_id=config.id,
        label="Padrão",
        api_token=config.api_token,
        horus_customer_id=config.horus_customer_id,
        horus_customer_cod_cli=config.horus_customer_cod_cli,
        horus_fiscal_param_remessa_intra=config.horus_fiscal_param_remessa_intra,
        horus_fiscal_param_remessa_inter=config.horus_fiscal_param_remessa_inter,
        horus_fiscal_param_venda=config.horus_fiscal_param_venda,
        is_active=True,
        is_primary=True,
    )
    db.add(cred)
    db.flush()  # gera id antes de atualizar price_table

    # Vincula price_table legados (erdos_credential_id IS NULL) a esta credencial
    db.query(DropshipPriceTable).filter(
        DropshipPriceTable.company_id == config.company_id,
        DropshipPriceTable.erdos_credential_id == None,
    ).update({"erdos_credential_id": cred.id}, synchronize_session=False)
    db.commit()
    log.info(f"[MultiToken] Credencial padrão criada para company_id={config.company_id}, cred_id={cred.id}")


async def _download_and_store(client: ErdosClient, url: Optional[str], dest_path: str) -> Optional[str]:
    """
    Baixa um arquivo de URL assinada e salva localmente.
    Retorna o caminho relativo para armazenamento no banco.
    URLs do Hub-Erdos expiram em 1 hora — download deve ser imediato.
    """
    if not url:
        return None
    try:
        content = await client.download_file(url)
        Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
        with open(dest_path, "wb") as f:
            f.write(content)
        return dest_path
    except ErdosClientError:
        return None


# ==============================================================================
# SCHEMAS
# ==============================================================================

class DropshipConfigCreate(BaseModel):
    provider: str = "ERDOS"
    enabled: bool = False
    api_token: Optional[str] = None
    api_base_url: Optional[str] = "https://wxcapqbtvgttooamglxx.supabase.co/functions/v1/api-fornecedor"
    horus_customer_id: Optional[int] = None
    horus_customer_cod_cli: Optional[str] = None
    # Parâmetros fiscais
    horus_fiscal_param_remessa_intra: Optional[str] = None
    horus_fiscal_param_remessa_inter: Optional[str] = None
    horus_fiscal_param_venda: Optional[str] = None
    # Parâmetros do cliente (InsCliente / InsPedidoVenda)
    horus_tipo_cliente: Optional[str] = None
    horus_resp_cliente: Optional[str] = None
    horus_cod_resp: Optional[str] = None
    horus_cod_endereco: Optional[str] = None
    # Parâmetros do pedido
    horus_cod_metodo: Optional[str] = None
    horus_cod_endereco_pedido: Optional[str] = None
    # Parâmetros exclusivos da Remessa B2C
    horus_cod_transp: Optional[str] = None
    horus_frete_emit_dest: Optional[str] = None
    horus_status_envio_erp: Optional[str] = None
    horus_status_pedido_venda: Optional[str] = None  # status da venda quando sem remessa
    # Parâmetros financeiros dos pedidos Hórus
    vlr_taxa_frete: Optional[float] = 0.0
    perc_desconto_remessa: Optional[float] = 0.0
    # Sincronização de estoque
    stock_sync_interval_min: int = 30
    stock_sync_enabled: bool = False
    # Sincronização automática de pedidos
    order_sync_interval_min: int = 30
    order_sync_enabled: bool = False
    order_auto_send_horus: bool = True
    # Comportamento do envio
    usar_pedido_remessa: bool = True


class DropshipConfigResponse(BaseModel):
    id: int
    company_id: int
    provider: str
    enabled: bool
    api_token: Optional[str]
    api_base_url: Optional[str]
    horus_customer_id: Optional[int]
    horus_customer_name: Optional[str] = None
    horus_customer_document: Optional[str] = None
    horus_customer_id_guid: Optional[str] = None
    horus_customer_id_doc: Optional[str] = None
    horus_customer_cod_cli: Optional[str] = None
    # Parâmetros fiscais
    horus_fiscal_param_remessa: Optional[str] = None   # legado
    horus_fiscal_param_remessa_intra: Optional[str] = None
    horus_fiscal_param_remessa_inter: Optional[str] = None
    horus_fiscal_param_venda: Optional[str]
    # Parâmetros do cliente
    horus_tipo_cliente: Optional[str] = None
    horus_resp_cliente: Optional[str] = None
    horus_cod_resp: Optional[str] = None
    horus_cod_endereco: Optional[str] = None
    # Parâmetros do pedido
    horus_cod_metodo: Optional[str] = None
    horus_cod_endereco_pedido: Optional[str] = None
    # Parâmetros exclusivos da Remessa B2C
    horus_cod_transp: Optional[str] = None
    horus_frete_emit_dest: Optional[str] = None
    horus_status_envio_erp: Optional[str] = None
    horus_status_pedido_venda: Optional[str] = None  # status da venda quando sem remessa
    # Parâmetros financeiros dos pedidos Hórus
    vlr_taxa_frete: Optional[float] = None
    perc_desconto_remessa: Optional[float] = None
    # Estoque
    stock_sync_interval_min: int
    stock_sync_enabled: bool
    stock_sync_last_run: Optional[datetime]
    # Pedidos automáticos
    order_sync_interval_min: int = 30
    order_sync_enabled: bool = False
    order_auto_send_horus: bool = True
    order_sync_last_run: Optional[datetime] = None
    # Comportamento do envio
    usar_pedido_remessa: bool = True
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


class DropshipOrderResponse(BaseModel):
    id: int
    company_id: int
    config_id: int
    external_order_id: str
    external_reference: Optional[str]
    channel: Optional[str]
    status: str
    released_at: Optional[datetime]
    customer_data: Optional[Any]
    items_data: Optional[Any]
    logistics_data: Optional[Any]
    fiscal_data: Optional[Any]
    horus_pedido_remessa: Optional[str]
    horus_pedido_venda: Optional[str]
    horus_cod_cli_final: Optional[str] = None   # COD_CLI do cliente final no Hórus
    tracking_code: Optional[str]
    nfe_remessa_key: Optional[str]
    label_path: Optional[str]
    danfe_path: Optional[str]
    xml_path: Optional[str]
    synced_at: Optional[datetime]
    sent_to_horus_at: Optional[datetime]
    dispatched_at: Optional[datetime]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]
    # Campos de integração Erdos em tempo real
    erdos_status: Optional[str]
    erdos_checked_at: Optional[datetime]
    erdos_alert: Optional[bool]
    logs: Optional[Any]  # list[dict]
    conference: Optional[Any] = None
    # Credencial Erdos — qual token trouxe este pedido
    erdos_credential_id: Optional[int] = None
    erdos_credential_label: Optional[str] = None
    # Cancelamento
    cancel_reason: Optional[str] = None
    cancelled_at: Optional[datetime] = None
    # Minuta de Despacho / Termo de Coleta
    manifest_id: Optional[int] = None
    manifest_number: Optional[str] = None
    manifest_at: Optional[datetime] = None
    # Último erro e estado de envio em tempo real ao Hórus
    last_sync_error: Optional[str] = None
    last_sync_error_at: Optional[datetime] = None
    horus_send_state: Optional[Any] = None

    class Config:
        from_attributes = True


class CreateManifestRequest(BaseModel):
    order_ids: List[int]
    carrier_name: Optional[str] = None
    driver_name: Optional[str] = None
    driver_document: Optional[str] = None
    vehicle_plate: Optional[str] = None
    notes: Optional[str] = None


class ManifestResponse(BaseModel):
    id: int
    company_id: int
    manifest_number: str
    carrier_name: Optional[str] = None
    driver_name: Optional[str] = None
    driver_document: Optional[str] = None
    vehicle_plate: Optional[str] = None
    notes: Optional[str] = None
    total_orders: int
    total_volumes: int
    total_value: float
    created_at: Optional[datetime] = None
    created_by_name: Optional[str] = None

    class Config:
        from_attributes = True


class ManifestDetailResponse(ManifestResponse):
    orders: List[Any]
    company_name: Optional[str] = None
    company_cnpj: Optional[str] = None
    company_address: Optional[str] = None


class CancelOrderRequest(BaseModel):
    reason: str


class ConfirmDispatchRequest(BaseModel):
    tracking_code: Optional[str] = None
    nfe_remessa_key: Optional[str] = None


class CustomerSearchResult(BaseModel):
    id: int
    name: str
    document: str
    id_guid: Optional[str]
    id_doc: Optional[str]

    class Config:
        from_attributes = True


# ==============================================================================
# CONFIGURAÇÃO
# ==============================================================================

@router.get("/config/{company_id}", response_model=DropshipConfigResponse)
def get_dropship_config(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retorna a configuração Dropship do seller. Master ou próprio seller."""
    _require_seller_or_master(current_user, company_id)

    config = db.query(DropshipConfig).filter(
        DropshipConfig.company_id == company_id,
        DropshipConfig.provider == "ERDOS"
    ).first()

    if not config:
        # Retorna configuração vazia (não é 404 — facilita UI)
        return DropshipConfigResponse(
            id=0, company_id=company_id, provider="ERDOS", enabled=False,
            api_token=None, api_base_url="https://wxcapqbtvgttooamglxx.supabase.co/functions/v1/api-fornecedor",
            horus_customer_id=None, horus_fiscal_param_remessa=None, horus_fiscal_param_venda=None,
            stock_sync_interval_min=30, stock_sync_enabled=False, stock_sync_last_run=None,
            order_sync_interval_min=30, order_sync_enabled=False, order_auto_send_horus=True, order_sync_last_run=None,
            usar_pedido_remessa=True,
            created_at=None, updated_at=None
        )

    # Enriquecer com dados do customer vinculado
    response = DropshipConfigResponse.model_validate(config)
    if config.horus_customer:
        response.horus_customer_name = config.horus_customer.name
        response.horus_customer_document = config.horus_customer.document
        response.horus_customer_id_guid = config.horus_customer.id_guid
        response.horus_customer_id_doc = config.horus_customer.id_doc
        response.horus_customer_cod_cli = config.horus_customer_cod_cli
    return response


@router.post("/config/{company_id}", response_model=DropshipConfigResponse)
async def upsert_dropship_config(
    company_id: int,
    payload: DropshipConfigCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Cria ou atualiza configuração Dropship. Master ou próprio seller."""
    _require_seller_or_master(current_user, company_id)

    config = db.query(DropshipConfig).filter(
        DropshipConfig.company_id == company_id,
        DropshipConfig.provider == payload.provider
    ).first()

    if config:
        for field, value in payload.model_dump(exclude_unset=True).items():
            setattr(config, field, value)
    else:
        config = DropshipConfig(company_id=company_id, **payload.model_dump())
        db.add(config)

    db.commit()
    db.refresh(config)

    # Tenta buscar e salvar o COD_CLI do Hórus se o customer estiver vinculado e ainda não tiver COD_CLI
    if config.horus_customer_id and config.horus_customer:
        doc_clean = re.sub(r"\D", "", str(config.horus_customer.document or ""))
        if doc_clean:
            try:
                from app.integrators.horus_clients import HorusClients
                horus_clients = HorusClients(db, company_id)
                busca = await horus_clients.get_client_b2c(cnpj_destino="", cpf=doc_clean)
                if busca and not busca.get("error") and busca.get("data"):
                    cod_cli = str(busca["data"].get("COD_CLI") or busca["data"].get("CODIGO") or "").strip()
                    if cod_cli:
                        config.horus_customer_cod_cli = cod_cli
                        db.commit()
                        db.refresh(config)
            except Exception as _e_save:
                log.warning(f"[Dropship] Erro ao buscar COD_CLI do customer vinculado: {_e_save}")

    response = DropshipConfigResponse.model_validate(config)
    if config.horus_customer:
        response.horus_customer_name = config.horus_customer.name
        response.horus_customer_document = config.horus_customer.document
        response.horus_customer_id_guid = config.horus_customer.id_guid
        response.horus_customer_id_doc = config.horus_customer.id_doc
        response.horus_customer_cod_cli = config.horus_customer_cod_cli
    return response


@router.post("/config/{company_id}/test-connection")
async def test_erdos_connection(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Testa conectividade com o Hub-Erdos usando as credenciais configuradas."""
    _require_seller_or_master(current_user, company_id)

    config = _get_config_or_404(db, company_id)
    client = _build_erdos_client(config)
    try:
        result = await client.test_connection()
        return {"status": "connected", "detail": result}
    except ErdosClientError as e:
        return {"status": "error", "detail": str(e)}
    finally:
        await client.close()


# ==============================================================================
# BUSCA DE CUSTOMERS (para vincular ao dropship config)
# ==============================================================================

@router.get("/config/{company_id}/customers", response_model=List[CustomerSearchResult])
def search_horus_linked_customers(
    company_id: int,
    q: Optional[str] = Query(None, description="Busca por nome ou CNPJ"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Retorna customers da empresa que possuem id_guid E id_doc configurados
    (necessário para integração Hórus). Usado para vincular o parceiro dropship.
    """
    _require_seller_or_master(current_user, company_id)

    query = db.query(Customer).filter(
        Customer.company_id == company_id,
        Customer.id_guid.isnot(None),
        Customer.id_doc.isnot(None),
        Customer.id_guid != "",
        Customer.id_doc != "",
    )

    if q:
        like = f"%{q}%"
        query = query.filter(
            (Customer.name.ilike(like)) | (Customer.document.ilike(like))
        )

    customers = query.order_by(Customer.name).limit(50).all()
    return customers



# ==============================================================================
# CREDENCIAIS ERDOS (multi-token por seller)
# ==============================================================================

class CredentialCreate(BaseModel):
    label: str
    api_token: str
    horus_customer_id: int
    horus_customer_cod_cli: Optional[str] = None
    horus_fiscal_param_remessa_intra: Optional[str] = None
    horus_fiscal_param_remessa_inter: Optional[str] = None
    horus_fiscal_param_venda: Optional[str] = None
    is_primary: bool = False
    is_active: bool = True


class CredentialUpdate(BaseModel):
    label: Optional[str] = None
    api_token: Optional[str] = None
    horus_customer_id: Optional[int] = None
    horus_customer_cod_cli: Optional[str] = None
    horus_fiscal_param_remessa_intra: Optional[str] = None
    horus_fiscal_param_remessa_inter: Optional[str] = None
    horus_fiscal_param_venda: Optional[str] = None
    is_primary: Optional[bool] = None
    is_active: Optional[bool] = None


class CredentialResponse(BaseModel):
    id: int
    company_id: int
    config_id: int
    label: str
    api_token: str
    horus_customer_id: int
    horus_customer_name: Optional[str] = None
    horus_customer_document: Optional[str] = None
    horus_customer_cod_cli: Optional[str] = None
    horus_fiscal_param_remessa_intra: Optional[str] = None
    horus_fiscal_param_remessa_inter: Optional[str] = None
    horus_fiscal_param_venda: Optional[str] = None
    is_primary: bool
    is_active: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


def _cred_to_response(cred: DspErdosCredential) -> CredentialResponse:
    resp = CredentialResponse.model_validate(cred)
    if cred.horus_customer:
        resp.horus_customer_name = cred.horus_customer.name
        resp.horus_customer_document = cred.horus_customer.document
    return resp


@router.get("/config/{company_id}/credentials", response_model=List[CredentialResponse])
def list_credentials(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Lista credenciais Erdos do seller (com migração automática do token legado)."""
    _require_seller_or_master(current_user, company_id)
    config = _get_config_or_404(db, company_id)
    _ensure_credentials_migrated(config, db)

    creds = (
        db.query(DspErdosCredential)
        .filter(DspErdosCredential.config_id == config.id)
        .order_by(DspErdosCredential.is_primary.desc(), DspErdosCredential.id)
        .all()
    )
    return [_cred_to_response(c) for c in creds]


@router.post("/config/{company_id}/credentials", response_model=CredentialResponse)
async def create_credential(
    company_id: int,
    payload: CredentialCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Cria nova credencial Erdos para o seller."""
    _require_seller_or_master(current_user, company_id)
    config = _get_config_or_404(db, company_id)

    # Valida customer
    customer = db.query(Customer).filter(Customer.id == payload.horus_customer_id).first()
    if not customer:
        raise HTTPException(status_code=404, detail="Customer Hórus não encontrado.")

    # Se is_primary=True, remove de qualquer outra credencial
    if payload.is_primary:
        db.query(DspErdosCredential).filter(
            DspErdosCredential.config_id == config.id,
            DspErdosCredential.is_primary == True,
        ).update({"is_primary": False}, synchronize_session=False)

    cod_cli = payload.horus_customer_cod_cli
    if not cod_cli and customer.document:
        doc_clean = re.sub(r"\D", "", str(customer.document))
        if doc_clean:
            try:
                from app.integrators.horus_clients import HorusClients
                horus_clients = HorusClients(db, company_id)
                busca = await horus_clients.get_client_b2c(cnpj_destino="", cpf=doc_clean)
                if busca and not busca.get("error") and busca.get("data"):
                    cod_cli = str(busca["data"].get("COD_CLI") or busca["data"].get("CODIGO") or "").strip()
            except Exception as _e_c:
                log.warning(f"[Dropship] Erro ao buscar COD_CLI do customer para credencial: {_e_c}")

    cred = DspErdosCredential(
        company_id=company_id,
        config_id=config.id,
        label=payload.label,
        api_token=payload.api_token,
        horus_customer_id=payload.horus_customer_id,
        horus_customer_cod_cli=cod_cli,
        horus_fiscal_param_remessa_intra=payload.horus_fiscal_param_remessa_intra,
        horus_fiscal_param_remessa_inter=payload.horus_fiscal_param_remessa_inter,
        horus_fiscal_param_venda=payload.horus_fiscal_param_venda,
        is_primary=payload.is_primary,
        is_active=payload.is_active,
    )
    db.add(cred)
    db.commit()
    db.refresh(cred)

    if cred.is_primary and cod_cli:
        config.horus_customer_cod_cli = cod_cli
        db.commit()

    return _cred_to_response(cred)


@router.patch("/config/{company_id}/credentials/{cred_id}", response_model=CredentialResponse)
async def update_credential(
    company_id: int,
    cred_id: int,
    payload: CredentialUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Atualiza credencial Erdos existente."""
    _require_seller_or_master(current_user, company_id)
    config = _get_config_or_404(db, company_id)

    cred = db.query(DspErdosCredential).filter(
        DspErdosCredential.id == cred_id,
        DspErdosCredential.config_id == config.id,
    ).first()
    if not cred:
        raise HTTPException(status_code=404, detail="Credencial não encontrada.")

    # Se marcando como primária, remove das demais
    if payload.is_primary:
        db.query(DspErdosCredential).filter(
            DspErdosCredential.config_id == config.id,
            DspErdosCredential.id != cred_id,
            DspErdosCredential.is_primary == True,
        ).update({"is_primary": False}, synchronize_session=False)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(cred, field, value)

    # Se ficou sem horus_customer_cod_cli ou mudou o customer, tenta resolver automaticamente
    if not cred.horus_customer_cod_cli and cred.horus_customer_id:
        cust = db.query(Customer).filter(Customer.id == cred.horus_customer_id).first()
        if cust and cust.document:
            doc_clean = re.sub(r"\D", "", str(cust.document))
            if doc_clean:
                try:
                    from app.integrators.horus_clients import HorusClients
                    horus_clients = HorusClients(db, company_id)
                    busca = await horus_clients.get_client_b2c(cnpj_destino="", cpf=doc_clean)
                    if busca and not busca.get("error") and busca.get("data"):
                        found_cod = str(busca["data"].get("COD_CLI") or busca["data"].get("CODIGO") or "").strip()
                        if found_cod:
                            cred.horus_customer_cod_cli = found_cod
                except Exception as _e_u:
                    log.warning(f"[Dropship] Erro ao buscar COD_CLI do customer na atualização: {_e_u}")

    if cred.is_primary and cred.horus_customer_cod_cli:
        config.horus_customer_cod_cli = cred.horus_customer_cod_cli

    db.commit()
    db.refresh(cred)
    return _cred_to_response(cred)


@router.delete("/config/{company_id}/credentials/{cred_id}")
def delete_credential(
    company_id: int,
    cred_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove credencial Erdos. Não permite remover se existirem pedidos vinculados."""
    _require_seller_or_master(current_user, company_id)
    config = _get_config_or_404(db, company_id)

    cred = db.query(DspErdosCredential).filter(
        DspErdosCredential.id == cred_id,
        DspErdosCredential.config_id == config.id,
    ).first()
    if not cred:
        raise HTTPException(status_code=404, detail="Credencial não encontrada.")

    # Protege se houver pedidos vinculados
    orders_count = db.query(DropshipOrder).filter(
        DropshipOrder.erdos_credential_id == cred_id,
        DropshipOrder.status.notin_(["DISPATCHED", "CANCELLED"]),
    ).count()
    if orders_count > 0:
        raise HTTPException(
            status_code=409,
            detail=f"Não é possível remover: {orders_count} pedido(s) ativo(s) vinculado(s) a esta credencial."
        )

    db.delete(cred)
    db.commit()
    return {"ok": True, "removed": cred_id}


@router.patch("/config/{company_id}/credentials/{cred_id}/set-primary", response_model=CredentialResponse)
def set_primary_credential(
    company_id: int,
    cred_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Define credencial como primária (usada para envio de estoque)."""
    _require_seller_or_master(current_user, company_id)
    config = _get_config_or_404(db, company_id)

    cred = db.query(DspErdosCredential).filter(
        DspErdosCredential.id == cred_id,
        DspErdosCredential.config_id == config.id,
    ).first()
    if not cred:
        raise HTTPException(status_code=404, detail="Credencial não encontrada.")

    # Remove is_primary de todas as outras
    db.query(DspErdosCredential).filter(
        DspErdosCredential.config_id == config.id,
        DspErdosCredential.id != cred_id,
    ).update({"is_primary": False}, synchronize_session=False)

    cred.is_primary = True
    db.commit()
    db.refresh(cred)
    return _cred_to_response(cred)


# ==============================================================================
# PEDIDOS — SINCRONIZAÇÃO
# ==============================================================================

@router.post("/orders/{company_id}/sync")
async def sync_dropship_orders(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Busca pedidos prontos para despacho no Hub-Erdos e salva/atualiza localmente.
    Itera sobre TODAS as credenciais ativas — cada token traz apenas seus próprios pedidos.
    Baixa documentos (XML, DANFE, etiqueta) imediatamente — URLs expiram em 1h.
    """
    _require_seller_or_master(current_user, company_id)

    config = _get_config_or_404(db, company_id)

    try:
        from app.jobs.dropship_orders_job import execute_sync_orders
        result = await execute_sync_orders(config=config, db=db)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return {
        "synced": result["synced"],
        "skipped": result["skipped"],
        "errors": result["errors"],
        "total_hub": result["total_hub"],
        "credentials_synced": result["credentials_synced"],
        "by_credential": result["by_credential"],
    }


@router.post("/orders/{company_id}/sync-and-send")
async def sync_and_send_dropship_orders(
    company_id: int,
    erdos_credential_id: Optional[int] = Query(None, description="Filtrar token/credencial específico"),
    send_to_horus: bool = Query(True, description="Enviar pedidos pendentes ao Hórus após receber"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Executa manualmente o ciclo completo de pedidos Dropship:
      1) Recebe novos pedidos do Hub-Erdos (todas credenciais ativas ou filtro)
      2) Envia pedidos PENDING ao Hórus ERP
      3) Registra log em dsp_order_sync_log
    """
    _require_seller_or_master(current_user, company_id)
    config = _get_config_or_404(db, company_id)

    try:
        from app.jobs.dropship_orders_job import do_order_sync_and_send
        return await do_order_sync_and_send(
            config=config,
            db=db,
            triggered_by="manual",
            credential_id=erdos_credential_id,
            send_to_horus=send_to_horus,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao sincronizar pedidos: {str(e)}")


@router.get("/orders/{company_id}/sync-logs")
async def get_order_sync_logs(
    company_id: int,
    page: int = 1,
    page_size: int = 15,
    status: Optional[str] = None,
    erdos_credential_id: Optional[int] = Query(None, description="Filtrar logs por token/credencial"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Lista o histórico de execuções do sync automático/manual de pedidos Dropship."""
    _require_seller_or_master(current_user, company_id)

    from sqlalchemy import or_
    from sqlalchemy.orm import joinedload
    from app.models.dropship_order_sync_log import DropshipOrderSyncLog

    query = (
        db.query(DropshipOrderSyncLog)
        .options(joinedload(DropshipOrderSyncLog.erdos_credential))
        .filter(DropshipOrderSyncLog.company_id == company_id)
    )
    if status:
        query = query.filter(DropshipOrderSyncLog.status == status)
    if erdos_credential_id:
        query = query.filter(
            or_(
                DropshipOrderSyncLog.erdos_credential_id == erdos_credential_id,
                DropshipOrderSyncLog.details_payload["orders"].contains([{"erdos_credential_id": erdos_credential_id}]),
                DropshipOrderSyncLog.details_payload["by_credential"].contains([{"credential_id": erdos_credential_id}]),
            )
        )

    total = query.count()
    logs_rows = (
        query
        .order_by(DropshipOrderSyncLog.executed_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, -(-total // page_size)),
        "logs": [
            {
                "id": entry.id,
                "triggered_by": entry.triggered_by,
                "status": entry.status,
                "credentials_checked": entry.credentials_checked,
                "orders_received": entry.orders_received,
                "orders_updated": entry.orders_updated,
                "orders_sent_horus": entry.orders_sent_horus,
                "orders_partial_horus": entry.orders_partial_horus,
                "orders_failed": entry.orders_failed,
                "details_payload": entry.details_payload,
                "error_msg": entry.error_msg,
                "executed_at": entry.executed_at.isoformat() if entry.executed_at else None,
                "erdos_credential_id": entry.erdos_credential_id,
                "erdos_credential_label": entry.erdos_credential.label if entry.erdos_credential else None,
            }
            for entry in logs_rows
        ],
    }


@router.get("/orders/{company_id}/sync-config")
def get_order_sync_config(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retorna configuração atual de automação de pedidos Dropship."""
    _require_seller_or_master(current_user, company_id)
    config = _get_config_or_404(db, company_id)
    return {
        "order_sync_enabled": config.order_sync_enabled,
        "order_sync_interval_min": config.order_sync_interval_min,
        "order_auto_send_horus": config.order_auto_send_horus,
        "order_sync_last_run": config.order_sync_last_run.isoformat() if config.order_sync_last_run else None,
    }


@router.patch("/orders/{company_id}/sync-config")
def patch_order_sync_config(
    company_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Atualiza configuração de automação de pedidos Dropship.
    Campos aceitos: order_sync_enabled (bool), order_sync_interval_min (int >= 1), order_auto_send_horus (bool).
    """
    _require_seller_or_master(current_user, company_id)
    config = _get_config_or_404(db, company_id)

    if "order_sync_enabled" in payload:
        config.order_sync_enabled = bool(payload["order_sync_enabled"])

    if "order_auto_send_horus" in payload:
        config.order_auto_send_horus = bool(payload["order_auto_send_horus"])

    if "order_sync_interval_min" in payload:
        interval = int(payload["order_sync_interval_min"])
        if interval < 1:
            raise HTTPException(status_code=400, detail="Intervalo mínimo é 1 minuto.")
        config.order_sync_interval_min = interval

    db.commit()
    return {
        "order_sync_enabled": config.order_sync_enabled,
        "order_sync_interval_min": config.order_sync_interval_min,
        "order_auto_send_horus": config.order_auto_send_horus,
        "order_sync_last_run": config.order_sync_last_run.isoformat() if config.order_sync_last_run else None,
    }


# ==============================================================================
# PEDIDOS — LISTAGEM
# ==============================================================================

@router.get("/orders/{company_id}", response_model=List[DropshipOrderResponse])
def list_dropship_orders(
    company_id: int,
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Lista pedidos dropship da empresa com filtro opcional de status."""
    _require_seller_or_master(current_user, company_id)

    from sqlalchemy.orm import joinedload

    query = (
        db.query(DropshipOrder)
        .options(
            joinedload(DropshipOrder.erdos_credential),
            joinedload(DropshipOrder.manifest),
        )
        .filter(DropshipOrder.company_id == company_id)
    )
    if status:
        query = query.filter(DropshipOrder.status == status.upper())

    orders = query.order_by(DropshipOrder.released_at.desc().nullslast()).all()

    # Identifica credencial padrão/primária para fallback em pedidos legados
    primary_cred = (
        db.query(DspErdosCredential)
        .filter(DspErdosCredential.company_id == company_id, DspErdosCredential.is_primary == True)
        .first()
    )
    fallback_label = primary_cred.label if primary_cred else None
    if not fallback_label:
        first_cred = (
            db.query(DspErdosCredential)
            .filter(DspErdosCredential.company_id == company_id, DspErdosCredential.is_active == True)
            .first()
        )
        fallback_label = first_cred.label if first_cred else None

    # Serializa manualmente para incluir o label da credencial (campo virtual)
    result = []
    for order in orders:
        data = {
            col.name: getattr(order, col.name)
            for col in order.__table__.columns
        }
        data["erdos_credential_id"] = order.erdos_credential_id
        data["erdos_credential_label"] = (
            order.erdos_credential.label if order.erdos_credential else fallback_label
        )
        data["cancel_reason"] = getattr(order, "cancel_reason", None)
        data["cancelled_at"] = getattr(order, "cancelled_at", None)
        data["manifest_number"] = order.manifest.manifest_number if order.manifest else None
        data["conference"] = None
        result.append(DropshipOrderResponse(**data))
    return result


@router.get("/orders/{company_id}/{order_id}", response_model=DropshipOrderResponse)
def get_dropship_order(
    company_id: int,
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retorna detalhes de um pedido dropship específico, incluindo dados de conferência se houver."""
    _require_seller_or_master(current_user, company_id)

    order = db.query(DropshipOrder).filter(
        DropshipOrder.id == order_id,
        DropshipOrder.company_id == company_id,
    ).first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido dropship não encontrado.")

    from app.models.order_conference import OrderConference

    # Converter modelo SQLAlchemy em dicionário
    order_data = {
        col.name: getattr(order, col.name)
        for col in order.__table__.columns
    }

    from sqlalchemy import or_

    rem_raw = str(order.horus_pedido_remessa or '')
    rem_clean = rem_raw.replace('#', '').strip()
    ext_ref = str(order.external_reference or '')
    ext_clean = ext_ref.replace('#', '').strip()

    origins = list(set(filter(None, [
        rem_raw,
        rem_clean,
        f"#{rem_clean}" if rem_clean else None,
        f"RM-{ext_clean}" if ext_clean else None,
        f"RM-#{ext_clean}" if ext_clean else None,
        ext_ref,
        ext_clean,
        str(order.external_order_id or ''),
        str(order.id)
    ])))

    conf = db.query(OrderConference).filter(
        OrderConference.company_id == company_id,
        or_(
            OrderConference.cod_pedido_origem.in_(origins),
            OrderConference.cod_ped_venda.in_(origins)
        )
    ).order_by(OrderConference.updated_at.desc()).first()

    order_data["conference"] = {
        "id": conf.id,
        "branch_id": conf.branch_id,
        "status": conf.status,
        "cod_cli": conf.cod_cli,
        "cod_pedido_origem": conf.cod_pedido_origem,
        "created_at": conf.created_at.isoformat() if conf.created_at else None
    } if conf else None

    order_data["erdos_credential_label"] = (
        order.erdos_credential.label if order.erdos_credential else None
    )
    order_data["cancel_reason"] = getattr(order, "cancel_reason", None)
    order_data["cancelled_at"] = getattr(order, "cancelled_at", None)
    order_data["manifest_number"] = order.manifest.manifest_number if order.manifest else None

    return order_data


# ==============================================================================
# HELPERS: cache de item e busca/criação de cliente final
# ==============================================================================

async def _get_horus_item_info(
    db: Session,
    company_id: int,
    isbn: str,
    horus_orders,
    cnpj_destino: str,
    id_doc_erdos: str,
    id_guid_erdos: str,
    horus_clients=None,   # opcional: se fornecido, tenta Busca_Acervo (B2C) primeiro
) -> Dict[str, Any]:
    """
    Retorna (horus_cod_item, horus_vlr_capa) para o ISBN dado.
    Usa cache local (dsp_item_cache) com TTL de 24h.

    Prioridade de busca:
    1. Cache local (TTL 24h)
    2. Busca_Acervo via horus_clients (B2C, sem CNPJ_DESTINO) — se horus_clients fornecido
    3. Busca_ProdutoB2B via horus_orders (B2B, com CNPJ_DESTINO)
    """
    from datetime import timezone, timedelta
    from app.models.dropship import DropshipItemCache

    TTL_HOURS = 24
    now = datetime.utcnow()

    cached = db.query(DropshipItemCache).filter(
        DropshipItemCache.company_id == company_id,
        DropshipItemCache.isbn == isbn,
    ).first()

    if cached and cached.horus_cod_item:
        age = now - cached.cached_at.replace(tzinfo=None) if cached.cached_at else timedelta(hours=TTL_HOURS + 1)
        if age < timedelta(hours=TTL_HOURS):
            return {"cod_item": cached.horus_cod_item, "vlr_capa": float(cached.horus_vlr_capa or 0)}

    cod_item = None
    vlr_capa = 0.0

    # 1) Busca_Acervo (B2C) — fonte primária para remessa
    if horus_clients is not None:
        try:
            acervo = await horus_clients.get(  # type: ignore[attr-defined]
                "Busca_Acervo",
                params={"BARRAS_ISBN": isbn},
            )
            if acervo and isinstance(acervo, list) and len(acervo) > 0:
                item_data = acervo[0]
                if not item_data.get("Falha"):
                    cod_item = str(item_data.get("COD_ITEM") or item_data.get("CODIGO") or "").strip() or None
                    try:
                        vlr_raw = item_data.get("VLR_CAPA") or item_data.get("PRECO") or item_data.get("VLR_LIQUIDO") or 0
                        if isinstance(vlr_raw, str):
                            vlr_raw = vlr_raw.replace(".", "").replace(",", ".")
                        vlr_capa = float(vlr_raw)
                    except (ValueError, TypeError):
                        vlr_capa = 0.0
        except Exception:
            pass

    # 2) Busca_ProdutoB2B (B2B) — fallback
    if not cod_item:
        try:
            result = await horus_orders.get(  # type: ignore[attr-defined]
                "Busca_ProdutoB2B",
                params={
                    "ID_DOC": id_doc_erdos,
                    "ID_GUID": id_guid_erdos,
                    "CNPJ_DESTINO": cnpj_destino,
                    "BARRAS_ISBN": isbn,
                    "LIMIT": 1,
                    "OFFSET": 0,
                }
            )
        except Exception:
            result = None

        if result and isinstance(result, list) and len(result) > 0:
            item_data = result[0]
            if not item_data.get("Falha"):
                cod_item = str(item_data.get("COD_ITEM") or item_data.get("CODIGO") or "").strip() or None
                try:
                    vlr_raw = item_data.get("VLR_CAPA") or item_data.get("PRECO") or item_data.get("VLR_LIQUIDO") or 0
                    if isinstance(vlr_raw, str):
                        vlr_raw = vlr_raw.replace(".", "").replace(",", ".")
                    vlr_capa = float(vlr_raw)
                except (ValueError, TypeError):
                    vlr_capa = 0.0


    # Salvar/atualizar cache
    if cached:
        cached.horus_cod_item = cod_item
        cached.horus_vlr_capa = vlr_capa
        cached.cached_at = now
    else:
        db.add(DropshipItemCache(
            company_id=company_id,
            isbn=isbn,
            horus_cod_item=cod_item,
            horus_vlr_capa=vlr_capa,
            cached_at=now,
        ))
    try:
        db.commit()
    except Exception:
        db.rollback()

    return {"cod_item": cod_item, "vlr_capa": vlr_capa}


def _uppercase_payload(params: Dict[str, Any]) -> Dict[str, Any]:
    """Garante que todos os valores textuais enviados ao ERP estejam em CAIXA ALTA (MAIÚSCULO)."""
    return {
        k: (v.strip().upper() if isinstance(v, str) else v)
        for k, v in params.items()
    }


async def _get_or_create_horus_customer(
    horus_clients,
    customer_data: Dict[str, Any],
    config,
    cnpj_destino: str,
    seller_company=None,         # Company model — usado como fallback de endereço
) -> Optional[str]:
    """
    Busca o cliente final     - CPF ausente → retorna None (quem chama decide o que fazer)
    - Endereço ausente → usa dados do seller como fallback
    - Falha no Hórus → levanta exceção com mensagem clara
    - Todos os dados cadastrados/atualizados são enviados em CAIXA ALTA (MAIÚSCULO)
    """
    import logging
    log = logging.getLogger(__name__)

    _UF_NOMES_UPPER = {
        "AC": "ACRE", "AL": "ALAGOAS", "AP": "AMAPÁ", "AM": "AMAZONAS",
        "BA": "BAHIA", "CE": "CEARÁ", "DF": "DISTRITO FEDERAL",
        "ES": "ESPÍRITO SANTO", "GO": "GOIÁS", "MA": "MARANHÃO",
        "MT": "MATO GROSSO", "MS": "MATO GROSSO DO SUL", "MG": "MINAS GERAIS",
        "PA": "PARÁ", "PB": "PARAÍBA", "PR": "PARANÁ", "PE": "PERNAMBUCO",
        "PI": "PIAUÍ", "RJ": "RIO DE JANEIRO", "RN": "RIO GRANDE DO NORTE",
        "RS": "RIO GRANDE DO SUL", "RO": "RONDÔNIA", "RR": "RORAIMA",
        "SC": "SANTA CATARINA", "SP": "SÃO PAULO", "SE": "SERGIPE", "TO": "TOCANTINS",
    }

    cpf_cnpj = re.sub(r"\D", "", str(customer_data.get("cpf_cnpj") or ""))
    if not cpf_cnpj:
        return None  # Chamador deve tratar como erro crítico

    # ── Busca pelo CPF/CNPJ no Hórus ──────────────────────────────────────────
    busca_erro: Optional[str] = None
    try:
        busca = await horus_clients.get_client_b2c(  # type: ignore[attr-defined]
            cnpj_destino=cnpj_destino,
            cpf=cpf_cnpj,
        )
        if busca and not busca.get("error") and busca.get("data"):
            data = busca["data"]
            cod_cli = str(data.get("COD_CLI") or data.get("CODIGO") or "").strip().upper()
            if cod_cli:
                log.info(f"[Dropship] Cliente encontrado no Hórus: CPF={cpf_cnpj} COD_CLI={cod_cli}")
                # Atualiza endereço do cliente encontrado (mesmo fluxo do InsAltEndCliente) em CAIXA ALTA
                # O endereço é atualizado assincronamente — não bloqueia
                try:
                    _uf  = str(customer_data.get("uf") or "").strip().upper()
                    _cep = re.sub(r"\D", "", str(customer_data.get("cep") or ""))
                    _end_params: Dict[str, Any] = {
                        "COD_CLI":       cod_cli,
                        "COD_TPO_END":   str(config.horus_cod_endereco or "1").strip().upper(),
                        "NOM_PAIS":      "BRASIL",
                        "SIGLA_UF":      _uf,
                        "NOME_UF":       _UF_NOMES_UPPER.get(_uf, _uf).upper(),
                        "NOM_LOCAL":     str(customer_data.get("cidade") or "").strip().upper()[:60],
                        "NOM_BAIRRO":    str(customer_data.get("bairro") or "").strip().upper()[:40],
                        "DESC_ENDERECO": str(customer_data.get("endereco") or "").strip().upper()[:80],
                        "NUM_END":       str(customer_data.get("numero") or "S/N").strip().upper()[:10],
                        "CEP":           _cep,
                    }
                    if customer_data.get("complemento"):
                        _end_params["COM_ENDERECO"] = str(customer_data["complemento"]).strip().upper()[:40]
                    _end_params = _uppercase_payload(_end_params)
                    await horus_clients.get("InsAltEndCliente", params=_end_params)  # type: ignore[attr-defined]
                    log.info(f"[Dropship] Endereço atualizado (CAIXA ALTA) para COD_CLI={cod_cli}")
                except Exception as _ex:
                    log.warning(f"[Dropship] InsAltEndCliente (atualização) não bloqueante: {_ex}")
                return cod_cli
        # Não encontrado — vai tentar criar
        busca_erro = busca.get("msg") if busca else None
        log.info(f"[Dropship] Cliente CPF={cpf_cnpj} não encontrado no Hórus — tentando criar. msg={busca_erro}")
    except Exception as e:
        log.warning(f"[Dropship] Busca_ClienteB2B falhou (CPF={cpf_cnpj}): {e}")

    # ── Monta dados para InsAltCliente / InsAltEndCliente (tudo em CAIXA ALTA) ──
    nome     = str(customer_data.get("nome") or "").strip().upper()
    cep      = re.sub(r"\D", "", str(customer_data.get("cep") or ""))
    uf       = str(customer_data.get("uf") or "").strip().upper()
    cidade   = str(customer_data.get("cidade") or "").strip().upper()
    bairro   = str(customer_data.get("bairro") or "").strip().upper()
    endereco = str(customer_data.get("endereco") or "").strip().upper()
    numero   = str(customer_data.get("numero") or "S/N").strip().upper()

    # Fallback de endereço: se o cliente não tem endereço, usa dados do seller
    if seller_company and (not cep or not uf or not cidade):
        cep      = cep or re.sub(r"\D", "", str(getattr(seller_company, "zip_code", "") or ""))
        uf       = uf or str(getattr(seller_company, "state", "") or "").strip().upper()
        cidade   = cidade or str(getattr(seller_company, "city", "") or "").strip().upper()
        bairro   = bairro or str(getattr(seller_company, "neighborhood", "") or "").strip().upper()
        endereco = endereco or str(getattr(seller_company, "address", "") or "").strip().upper()

    doc_key    = "CPF" if len(cpf_cnpj) == 11 else "CNPJ"
    tpo_pessoa = "F"  if len(cpf_cnpj) == 11 else "J"

    # ── PASSO 1: InsAltCliente — dados cadastrais básicos (SEM endereço) ───────
    ins_params: Dict[str, Any] = {
        "COD_CLI":    "NOVO",       # obrigatório para inserção de novo cliente
        "TPO_PESSOA": tpo_pessoa,   # F=Física, J=Jurídica
        doc_key:      cpf_cnpj,
        "NOM_CLI":    nome[:60] if nome else "CLIENTE DROPSHIP",
    }

    # Parâmetros opcionais da config do seller
    if config.horus_resp_cliente:
        ins_params["NOM_RESP"] = str(config.horus_resp_cliente).strip().upper()
    if config.horus_cod_resp:
        ins_params["COD_RESPONSAVEL"] = str(config.horus_cod_resp).strip().upper() if isinstance(config.horus_cod_resp, str) else config.horus_cod_resp
    # TIPO_CLI não é parâmetro do InsAltCliente (B2C) — não enviar

    ins_params = _uppercase_payload(ins_params)
    log.info(f"[Dropship] InsAltCliente params: {ins_params}")

    try:
        ins_result = await horus_clients.get(  # type: ignore[attr-defined]
            "InsAltCliente", params=ins_params
        )
        log.info(f"[Dropship] InsAltCliente resposta: {ins_result}")

        if ins_result and isinstance(ins_result, list) and len(ins_result) > 0:
            item = ins_result[0]
            if item.get("Falha"):
                msg_horus = item.get("Mensagem") or item.get("MSG") or "Erro desconhecido no Hórus"
                # Caso especial: duplicação — cliente já existe, tentar buscar o COD_CLI
                if "duplica" in msg_horus.lower() or "buscar antes" in msg_horus.lower():
                    log.warning(f"[Dropship] InsAltCliente: cliente já existe no Hórus — buscando COD_CLI existente")
                    busca_retry = await horus_clients.get_client_b2c(  # type: ignore[attr-defined]
                        cnpj_destino=cnpj_destino, cpf=cpf_cnpj
                    )
                    if busca_retry and not busca_retry.get("error") and busca_retry.get("data"):
                        cod_cli_retry = str(busca_retry["data"].get("COD_CLI") or busca_retry["data"].get("CODIGO") or "").strip().upper()
                        if cod_cli_retry:
                            log.info(f"[Dropship] COD_CLI recuperado após duplicação: {cod_cli_retry}")
                            return cod_cli_retry
                raise ValueError(f"InsCliente retornou Falha: {msg_horus}")

            cod_cli = str(item.get("COD_CLI") or item.get("CODIGO") or "").strip().upper()
            if not cod_cli:
                raise ValueError(f"InsAltCliente não retornou COD_CLI. Resposta: {item}")
        else:
            raise ValueError(f"InsAltCliente retornou resposta vazia ou inválida: {ins_result}")

    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"Falha na comunicação com Hórus ao criar cliente (InsAltCliente): {e}") from e

    log.info(f"[Dropship] Cliente criado com sucesso: COD_CLI={cod_cli}")

    # ── PASSO 2: InsAltEndCliente — cadastrar endereço do cliente (CAIXA ALTA) ──
    nome_uf = _UF_NOMES_UPPER.get(uf, uf).upper()

    end_params: Dict[str, Any] = {
        "COD_CLI":       cod_cli,
        "NOM_PAIS":      "BRASIL",
        "SIGLA_UF":      uf,
        "NOME_UF":       nome_uf,
        "NOM_LOCAL":     cidade[:60] if cidade else "",
        "NOM_BAIRRO":    bairro[:40] if bairro else "",
        "DESC_ENDERECO": endereco[:80] if endereco else "",
        "NUM_END":       numero[:10],
        "CEP":           cep,
    }

    # Tipo de endereço: vem da config ou padrão 1
    end_params["COD_TPO_END"] = str(config.horus_cod_endereco or "1").strip().upper()

    if customer_data.get("complemento"):
        end_params["COM_ENDERECO"] = str(customer_data["complemento"]).strip().upper()[:40]

    end_params = _uppercase_payload(end_params)
    log.info(f"[Dropship] InsAltEndCliente params: {end_params}")

    try:
        end_result = await horus_clients.get(  # type: ignore[attr-defined]
            "InsAltEndCliente", params=end_params
        )
        log.info(f"[Dropship] InsAltEndCliente resposta: {end_result}")

        if end_result and isinstance(end_result, list) and len(end_result) > 0:
            item_end = end_result[0]
            if item_end.get("Falha"):
                msg = item_end.get("Mensagem") or "Erro ao cadastrar endereço no Hórus"
                log.warning(f"[Dropship] InsAltEndCliente Falha (não bloqueante): {msg}")
                # Endereço não bloqueante — cliente já foi criado, pedido pode continuar
        else:
            log.warning(f"[Dropship] InsAltEndCliente retornou vazio: {end_result}")

    except Exception as e:
        # Endereço não bloqueia o pedido — apenas loga
        log.warning(f"[Dropship] InsAltEndCliente falhou (não bloqueante): {e}")

    return cod_cli



def _validate_preflight(
    order,
    config,
    customer_data: Dict[str, Any],
    fiscal_intra: Optional[str],
    fiscal_inter: Optional[str],
    usar_pedido_remessa: bool = True,
    fiscal_venda: Optional[str] = None,
    customer_erdos: Optional[Any] = None,
) -> List[str]:
    """
    Valida todos os dados obrigatórios ANTES de qualquer chamada ao Hórus.
    Retorna lista de erros (vazia = tudo OK).

    Parâmetros obrigatórios (InsPedidoVenda com TIPO_PEDIDO_V_T_D='L'):
    - CPF/CNPJ do cliente final (necessário para InsCliente/Busca_ClienteB2B) — somente se usar_pedido_remessa
    - COD_PARAM_FISCAL (intra ou inter) — somente se usar_pedido_remessa
    - COD_PARAM_FISCAL da Venda
    - Customer ERDOS vinculado
    - Pedido deve estar em status PENDING
    - Pedido não pode já ter sido enviado (idempotência)

    NÃO obrigatórios por definição do fluxo L (Logística):
    - COD_FORMA, QTD_PARCELAS, CONDICAO_PAGAMENTO
    """
    erros: List[str] = []

    # --- Idempotência: já foi enviado completamente? ---
    already_complete = (
        (bool(order.horus_pedido_remessa) and bool(order.horus_pedido_venda))
        if usar_pedido_remessa
        else bool(order.horus_pedido_venda)
    )
    if already_complete:
        erros.append(
            f"Pedido já foi enviado ao Hórus anteriormente "
            f"(Remessa: {order.horus_pedido_remessa or '-'} | "
            f"Venda: {order.horus_pedido_venda or '-'}). "
            f"Não é possível reenviar para evitar duplicidade."
        )
        return erros  # retorna imediatamente — sem checar mais nada

    # --- Status do pedido ---
    if order.status != "PENDING":
        erros.append(f"Pedido não está pendente (status: {order.status}). Apenas pedidos PENDING podem ser enviados.")

    # --- Itens ---
    itens = order.items_data or []
    if not itens:
        erros.append("Pedido sem itens. É necessário ao menos 1 item para envio.")
    else:
        for i, item in enumerate(itens, 1):
            isbn = (
                item.get("sku") or item.get("sku_fornecedor")
                or item.get("isbn") or item.get("barras_isbn") or ""
            ).strip()
            if not isbn:
                erros.append(f"Item #{i} sem SKU/ISBN — campo obrigatório para identificação no Hórus.")

    if usar_pedido_remessa:
        # --- CPF/CNPJ do cliente final (obrigatório para InsCliente) ---
        cpf_cnpj = re.sub(r"\D", "", str(customer_data.get("cpf_cnpj") or ""))
        if not cpf_cnpj:
            erros.append(
                "CPF/CNPJ do cliente final é obrigatório para registrar o pedido de Remessa no Hórus. "
                "O pedido Erdos não contém o documento do consumidor — "
                "verifique os dados recebidos do Hub-Erdos."
            )

        # --- Paramétros fiscais da Remessa ---
        if not fiscal_intra and not fiscal_inter:
            erros.append(
                "Parâmetro fiscal de REMESSA não configurado (intraestadual e interestadual). "
                "Acesse Configurações → Dropship Horus e preencha os campos."
            )

    # --- Parâmetro fiscal da Venda ---
    resolved_fiscal_venda = fiscal_venda or config.horus_fiscal_param_venda
    if not resolved_fiscal_venda:
        erros.append(
            "Parâmetro fiscal de VENDA não configurado. "
            "Acesse Configurações → Dropship Horus e preencha o campo COD_PARAM_FISCAL Venda."
        )

    # --- Customer ERDOS ---
    if not customer_erdos and not config.horus_customer_id:
        erros.append("Customer parceiro (ERDOS) não vinculado na configuração Dropship.")

    return erros


# ==============================================================================
# ENVIAR PARA O HÓRUS (Gera 2 pedidos)
# ==============================================================================

@router.post("/orders/{company_id}/{order_id}/send-to-horus")
async def send_order_to_horus(
    company_id: int,
    order_id: int,
    async_mode: bool = Query(False, description="Se True, inicia em background e retorna 202 imediatamente para polling de progresso"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Envia o pedido Dropship para o Hórus ERP criando dois pedidos:

    1. Pedido de Remessa (CFOP 6.923) — com dados do cliente CONSUMIDOR FINAL
    2. Pedido de Venda (CFOP 6.118) — com customer ERDOS configurado

    Com async_mode=True: valida pré-voo imediatamente, marca horus_send_state em banco
    e processa em background para evitar timeouts HTTP (Nginx/Cloudflare) em pedidos lentos.
    """
    _require_seller_or_master(current_user, company_id)

    # 1. Carregar pedido dropship
    order = db.query(DropshipOrder).filter(
        DropshipOrder.id == order_id,
        DropshipOrder.company_id == company_id,
    ).first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido dropship não encontrado.")

    # 2. Carregar configuração dropship
    config = db.query(DropshipConfig).filter(
        DropshipConfig.id == order.config_id
    ).first()
    if not config:
        raise HTTPException(status_code=400, detail="Configuração Dropship não encontrada.")

    from app.jobs.dropship_orders_job import execute_send_order_to_horus

    if not async_mode:
        return await execute_send_order_to_horus(
            order=order,
            config=config,
            db=db,
            raise_http_errors=True,
        )

    # ── Modo Assíncrono Seguro (evita 504/Failed to fetch + alimenta barra de progresso) ──
    import asyncio
    from fastapi.responses import JSONResponse
    from sqlalchemy import text
    from app.db.session import SessionLocal

    # Pré-validação rápida antes de enfileirar
    cred = order.erdos_credential or db.query(DspErdosCredential).filter(
        DspErdosCredential.config_id == config.id,
        DspErdosCredential.is_active == True,
    ).order_by(DspErdosCredential.is_primary.desc()).first()

    fiscal_intra = (cred.horus_fiscal_param_remessa_intra if cred else None) or config.horus_fiscal_param_remessa_intra or config.horus_fiscal_param_remessa
    fiscal_inter = (cred.horus_fiscal_param_remessa_inter if cred else None) or config.horus_fiscal_param_remessa_inter or config.horus_fiscal_param_remessa
    fiscal_venda = (cred.horus_fiscal_param_venda if cred else None) or config.horus_fiscal_param_venda
    customer_erdos = cred.horus_customer if (cred and cred.horus_customer_id) else (
        db.query(Customer).filter(Customer.id == config.horus_customer_id).first() if config.horus_customer_id else None
    )
    if not customer_erdos or not customer_erdos.id_guid or not customer_erdos.id_doc:
        raise HTTPException(status_code=400, detail="Customer ERDOS não possui id_guid/id_doc configurados.")

    preflight_errors = _validate_preflight(
        order=order,
        config=config,
        customer_data=order.customer_data or {},
        fiscal_intra=fiscal_intra,
        fiscal_inter=fiscal_inter,
        usar_pedido_remessa=getattr(config, "usar_pedido_remessa", True),
        fiscal_venda=fiscal_venda,
        customer_erdos=customer_erdos,
    )
    if preflight_errors:
        raise HTTPException(
            status_code=422,
            detail={
                "mensagem": "Validação falhou. Corrija os erros abaixo antes de enviar o pedido ao Hórus.",
                "erros": preflight_errors,
            },
        )

    settings_row = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    if not settings_row or not settings_row.horus_enabled:
        raise HTTPException(status_code=400, detail="Integração Hórus não habilitada.")

    # Se já está em execução (lock ativo), apenas retorna 202 para o frontend acompanhar via polling
    cur_state = order.horus_send_state or {}
    if cur_state.get("running"):
        order_lock_key = 9200000 + int(order.id)
        can_lock = db.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": order_lock_key}).scalar()
        if not can_lock:
            return JSONResponse(
                status_code=202,
                content={"status": "already_running", "async_mode": True, "order_id": order.id, "horus_send_state": cur_state},
            )
        db.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": order_lock_key})
        db.commit()

    initial_state = {
        "running": True,
        "percent": 10,
        "step": "Iniciando envio seguro para o Hórus...",
        "status": "running",
        "error": None,
        "errors": [],
        "updated_at": datetime.utcnow().isoformat(),
    }
    order.horus_send_state = initial_state
    db.commit()

    async def _bg_send(cid: int, oid: int):
        bg_db = SessionLocal()
        try:
            bg_order = bg_db.query(DropshipOrder).filter(
                DropshipOrder.id == oid,
                DropshipOrder.company_id == cid,
            ).first()
            if not bg_order:
                return
            bg_config = bg_db.query(DropshipConfig).filter(DropshipConfig.id == bg_order.config_id).first()
            if not bg_config:
                return
            await execute_send_order_to_horus(
                order=bg_order,
                config=bg_config,
                db=bg_db,
                raise_http_errors=False,
            )
        except Exception as _bg_err:
            log.error(f"[Dropship] Erro inesperado em task async send-to-horus order={oid}: {_bg_err}", exc_info=True)
            try:
                err_order = bg_db.query(DropshipOrder).filter(DropshipOrder.id == oid).first()
                if err_order:
                    err_order.last_sync_error = str(_bg_err)[:1000]
                    err_order.last_sync_error_at = datetime.utcnow()
                    err_order.horus_send_state = {
                        "running": False,
                        "percent": 100,
                        "step": "Erro inesperado ao enviar ao Hórus",
                        "status": "error",
                        "error": str(_bg_err)[:1000],
                        "errors": [str(_bg_err)],
                        "updated_at": datetime.utcnow().isoformat(),
                    }
                    bg_db.commit()
            except Exception:
                bg_db.rollback()
        finally:
            bg_db.close()

    asyncio.create_task(_bg_send(company_id, order.id))
    return JSONResponse(
        status_code=202,
        content={"status": "queued", "async_mode": True, "order_id": order.id, "horus_send_state": initial_state},
    )


# ==============================================================================
# VERIFICAR STATUS NO ERDOS (polling individual)
# ==============================================================================

@router.post("/orders/{company_id}/{order_id}/check-erdos-status")
async def check_erdos_status(
    company_id: int,
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Consulta GET /pedidos/{id} no Erdos e sincroniza o status local.

    Fluxo de acompanhamento após PATCH "preparando":
      - status Erdos = "preparando"  → mantém SENT_TO_HORUS localmente
      - status Erdos = "postado"     → registra tracking se disponível
      - status Erdos = "cancelado"   → marca CANCELLED localmente
    Matriz de cenários completa:

    Erdos \Local   | PENDING           | SENT_TO_HORUS         | DISPATCHED        | CANCELLED
    --------------|-------------------|-----------------------|-------------------|----------
    aguardando    | OK (sem ação)     | inconsistência (log)  | inconsistência    | log
    preparando    | atualiza log      | OK (sem ação)         | OK                | inconsistência
    postado       | log               | captura rastreio      | OK                | log
    cancelado     | cancela local ✅  | ALERTA BLOQUEANTE ⛔  | log crítico       | sem ação
    entregue      | inconsistência    | log                   | OK (log)          | log
    """
    _require_seller_or_master(current_user, company_id)

    order = db.query(DropshipOrder).filter(
        DropshipOrder.id == order_id,
        DropshipOrder.company_id == company_id,
    ).first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    config = db.query(DropshipConfig).filter(DropshipConfig.id == order.config_id).first()
    client = _build_erdos_client(config)

    try:
        erdos_data = await client.get_order(order.external_order_id)
    except ErdosClientError as e:
        raise HTTPException(status_code=502, detail=f"Erro ao consultar Erdos: {str(e)}")
    finally:
        await client.close()

    erdos_status = (erdos_data.get("status") or "").lower().strip()
    previous_erdos_status = order.erdos_status or ""
    previous_local_status = order.status

    action = "none"
    alert = None
    changed = erdos_status != previous_erdos_status

    # Helper para registrar logs
    def _append_log(event: str, detail: str):
        current_logs = list(order.logs or [])
        current_logs.append({
            "at": datetime.utcnow().isoformat(),
            "event": event,
            "erdos_status": erdos_status,
            "local_status_before": previous_local_status,
            "local_status_after": order.status,
            "detail": detail,
        })
        order.logs = current_logs

    # Sempre atualiza o status Erdos conhecido e o timestamp da última consulta
    order.erdos_status = erdos_status
    order.erdos_checked_at = datetime.utcnow()

    # ─────────────────────────────────────────────────────────────────────────
    # CENÁRIO: CANCELADO no Erdos
    # ─────────────────────────────────────────────────────────────────────────
    if erdos_status == "cancelado":

        if order.status == "CANCELLED":
            # Já cancelado localmente — sem ação
            action = "already_cancelled"

        elif order.status == "DISPATCHED":
            # Conflito grave: despachamos mas Erdos cancelou
            # Não podemos desfazer — apenas registrar para análise manual
            action = "conflict_dispatched_but_cancelled"
            alert = (
                "⚠️ CONFLITO CRÍTICO: pedido foi despachado pelo Cronuz mas consta como "
                "CANCELADO no Erdos. Contate o suporte da Erdos para resolução manual."
            )
            if changed:
                _append_log("CONFLICT_DISPATCHED_CANCELLED", alert)

        elif order.status == "SENT_TO_HORUS":
            # Cancelado DEPOIS de já ter sido enviado ao Hórus
            # → Não cancela automaticamente: usuário DEVE cancelar no Hórus primeiro
            order.erdos_alert = True
            action = "alert_cancel_in_horus"
            alert = (
                "⛔ Pedido CANCELADO no Erdos após envio ao Hórus. "
                "Cancele os pedidos #remessa e #venda no Hórus ERP antes de prosseguir. "
                "O status local só será atualizado após confirmação manual."
            )
            if changed:
                _append_log("CANCELLED_AFTER_HORUS_SENT", alert)

        else:
            # PENDING ou qualquer outro — cancela localmente de forma segura
            order.status = "CANCELLED"
            order.erdos_alert = False
            action = "auto_cancelled"
            _append_log("AUTO_CANCELLED", "Cancelado no Erdos sem envio ao Hórus. Status local atualizado automaticamente.")

    # ─────────────────────────────────────────────────────────────────────────
    # CENÁRIO: POSTADO — capturar rastreio
    # ─────────────────────────────────────────────────────────────────────────
    elif erdos_status == "postado":
        tracking = (
            erdos_data.get("codigo_rastreio")
            or erdos_data.get("codigo_rastreamento")
            or (erdos_data.get("logistica") or {}).get("codigo_rastreio")
        )
        if tracking and not order.tracking_code:
            order.tracking_code = tracking
            action = "tracking_captured"
            _append_log("TRACKING_CAPTURED", f"Código de rastreio capturado: {tracking}")
        elif changed:
            action = "status_updated"
            _append_log("STATUS_UPDATED", f"Status Erdos atualizado para '{erdos_status}'.")
        else:
            action = "none"

    # ─────────────────────────────────────────────────────────────────────────
    # CENÁRIO: ENTREGUE
    # ─────────────────────────────────────────────────────────────────────────
    elif erdos_status == "entregue":
        if order.status == "DISPATCHED":
            action = "delivered_ok"
            if changed:
                _append_log("DELIVERED", "Pedido confirmado como entregue no Erdos.")
        else:
            action = "inconsistency_delivered_not_dispatched"
            if changed:
                _append_log("INCONSISTENCY", f"Erdos marcou como entregue mas status local é '{order.status}'.")

    # ─────────────────────────────────────────────────────────────────────────
    # CENÁRIO: PREPARANDO — verificar consistência
    # ─────────────────────────────────────────────────────────────────────────
    elif erdos_status == "preparando":
        if order.status == "SENT_TO_HORUS" or order.status == "DISPATCHED":
            action = "consistent"
            if changed:
                _append_log("STATUS_UPDATED", "Erdos confirmou status 'preparando' — consistente.")
        elif order.status == "PENDING":
            # Inconsistência: Erdos diz preparando mas não enviamos ao Hórus
            action = "inconsistency_preparando_but_pending"
            if changed:
                _append_log("INCONSISTENCY", "Erdos status 'preparando' mas pedido ainda está PENDING localmente.")
        else:
            action = "status_updated"
            if changed:
                _append_log("STATUS_UPDATED", f"Erdos status '{erdos_status}', local '{order.status}'.")

    # ─────────────────────────────────────────────────────────────────────────
    # CENÁRIO: AGUARDANDO — estado normal de fila
    # ─────────────────────────────────────────────────────────────────────────
    elif erdos_status == "aguardando":
        if order.status in ["SENT_TO_HORUS", "DISPATCHED"]:
            # Inconsistência: enviamos ao Hórus mas Erdos ainda vê como aguardando
            # Pode ser que o PATCH preparando não chegou
            action = "inconsistency_sent_but_aguardando"
            if changed:
                _append_log("INCONSISTENCY", f"Pedido enviado ao Hórus mas Erdos ainda está '{erdos_status}'. PATCH preparando pode ter falhado.")
        else:
            action = "queue_ok"

    # ─────────────────────────────────────────────────────────────────────────
    # STATUS DESCONHECIDO
    # ─────────────────────────────────────────────────────────────────────────
    else:
        action = "unknown_status"
        if changed:
            _append_log("UNKNOWN_STATUS", f"Status Erdos desconhecido: '{erdos_status}'.")

    db.commit()

    return {
        "erdos_status": erdos_status,
        "previous_erdos_status": previous_erdos_status,
        "local_status": order.status,
        "action": action,
        "alert": alert,
        "erdos_alert": order.erdos_alert,
        "changed": changed,
        "tracking_code": order.tracking_code,
        "erdos_checked_at": order.erdos_checked_at.isoformat() if order.erdos_checked_at else None,
    }


# ==============================================================================
# CONFIRMAR DESPACHO
# ==============================================================================

@router.post("/orders/{company_id}/{order_id}/confirm-dispatch")
async def confirm_dispatch(
    company_id: int,
    order_id: int,
    payload: Optional[ConfirmDispatchRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Confirma o despacho do pedido de dropship com verificação estrita de segurança no Hórus ERP:
    1. Consulta Busca_NotaFiscal no Hórus para o pedido de remessa (CFOP 6.923).
    2. Valida se a nota possui STATUS == 'SAÍDA' e se CHAVE_ACESSO_NFE foi emitida.
    3. Armazena CHAVE_ACESSO_NFE, NRO_NOTA_FISCAL e DAT_EMISSAO_NF localmente.
    4. Notifica o Hub-Erdos via POST /pedidos/atualizar-status-despacho.
    5. Atualiza o status do pedido local para DISPATCHED.
    """
    _require_seller_or_master(current_user, company_id)

    order = db.query(DropshipOrder).filter(
        DropshipOrder.id == order_id,
        DropshipOrder.company_id == company_id,
    ).first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido dropship não encontrado.")

    if not order.horus_pedido_remessa:
        raise HTTPException(
            status_code=400,
            detail="Não é possível confirmar despacho: Pedido ainda não possui o número de remessa gerado no Hórus ERP (horus_pedido_remessa)."
        )

    # 1. Consultar Busca_NotaFiscal no Hórus ERP
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    config = db.query(DropshipConfig).filter(DropshipConfig.id == order.config_id).first()

    horus_client = HorusLogisticsClient(db, company_id)
    try:
        cod_empresa = settings.horus_company if settings and settings.horus_company else "1"
        cod_filial = settings.horus_branch if settings and settings.horus_branch else "1"
        cod_metodo = (config.horus_cod_metodo if config and config.horus_cod_metodo else None) or getattr(settings, 'horus_cod_metodo', None) or 2

        # Trata COD_PED_VENDA numérico estrito (ex: 61 ou 650693)
        remessa_num = re.sub(r'\D', '', str(order.horus_pedido_remessa))
        if not remessa_num:
            raise HTTPException(status_code=400, detail="Código de remessa inválido para consulta de NF no Hórus.")

        nf_params = {
            "COD_EMPRESA": str(cod_empresa),
            "COD_FILIAL": str(cod_filial),
            "COD_PED_VENDA": int(remessa_num),
            "COD_METODO": cod_metodo,
            "OFFSET": 0,
            "LIMIT": 10
        }
        if order.horus_cod_cli_final:
            nf_params["COD_CLI"] = order.horus_cod_cli_final

        res_nf = await horus_client.get("Busca_NotaFiscal", params=nf_params)
        await horus_client.close()

        if not res_nf or (isinstance(res_nf, list) and len(res_nf) == 0):
            raise HTTPException(
                status_code=400,
                detail=f"Nenhuma Nota Fiscal localizada no Hórus ERP para o pedido de remessa #{remessa_num} (COD_METODO: {cod_metodo}). Fature a nota no Hórus antes de confirmar o despacho."
            )

        nf_list = res_nf if isinstance(res_nf, list) else [res_nf]

        # Procurar nota fiscal com STATUS == "SAÍDA" / "SAIDA"
        saida_nf = None
        for item in nf_list:
            if isinstance(item, dict):
                st = str(item.get("STATUS", "")).strip().upper()
                if "SA" in st and "DA" in st:  # SAÍDA / SAIDA
                    saida_nf = item
                    break

        if not saida_nf:
            # Fallback: primeira nota se possuir CHAVE_ACESSO_NFE
            first = nf_list[0]
            if isinstance(first, dict) and first.get("CHAVE_ACESSO_NFE"):
                saida_nf = first

        if not saida_nf or not saida_nf.get("CHAVE_ACESSO_NFE"):
            raise HTTPException(
                status_code=400,
                detail=f"A Nota Fiscal de Remessa #{remessa_num} ainda não foi faturada no Hórus com STATUS 'SAÍDA' ou não possui a CHAVE_ACESSO_NFE gerada."
            )

        chave_acesso = str(saida_nf.get("CHAVE_ACESSO_NFE", "")).strip()
        nro_nota = str(saida_nf.get("NRO_NOTA_FISCAL", "")).strip()
        dat_emissao = str(saida_nf.get("DAT_EMISSAO_NF", "")).strip()

        if not chave_acesso:
            raise HTTPException(
                status_code=400,
                detail="Segurança de Despacho: A Nota Fiscal localizada no Hórus ERP não possui CHAVE_ACESSO_NFE válida."
            )

    except HTTPException:
        raise
    except Exception as e:
        await horus_client.close()
        raise HTTPException(status_code=400, detail=f"Erro ao consultar Busca_NotaFiscal no Hórus ERP: {str(e)}")

    # 2. Notificar o Hub-Erdos via API (POST /pedidos/atualizar-status-despacho)
    # IMPORTANTE: usar o mesmo token que trouxe o pedido — Erdos recusa token diferente com 404
    order_cred = order.erdos_credential
    if order_cred:
        erdos_client = _build_erdos_client_from_cred(config, order_cred)
    else:
        erdos_client = _build_erdos_client(config)  # fallback legado
    tracking_code = (payload.tracking_code if payload else None) or order.tracking_code or ""
    erdos_response = None

    try:
        erdos_response = await erdos_client.confirm_dispatch(
            id_pedido_erdos=order.external_order_id,
            tracking_code=tracking_code,
            chave_nfe_remessa=chave_acesso,
        )
    except ErdosClientError as e:
        raise HTTPException(
            status_code=502,
            detail=f"Nota Fiscal capturada no Hórus (NF {nro_nota}), porém ocorreu erro ao comunicar despacho com o Hub-Erdos: {str(e)}"
        )
    finally:
        await erdos_client.close()

    # 3. Atualizar dados do pedido localmente com total segurança
    status_before = order.status
    order.status = "DISPATCHED"
    order.nfe_remessa_key = chave_acesso
    if tracking_code:
        order.tracking_code = tracking_code
    order.dispatched_at = datetime.utcnow()

    # Atualizar objeto JSON fiscal_data
    fdata = dict(order.fiscal_data or {})
    fdata["nro_nota_fiscal_remessa"] = nro_nota
    fdata["dat_emissao_nf_remessa"] = dat_emissao
    fdata["chave_nfe_remessa_6923"] = chave_acesso
    order.fiscal_data = fdata

    # Registrar histórico de log
    logs = list(order.logs or [])
    logs.append({
        "at": datetime.utcnow().isoformat(),
        "event": "CONFIRM_DISPATCH",
        "local_status_before": status_before,
        "local_status_after": "DISPATCHED",
        "detail": f"NF-e de Remessa nº {nro_nota} (Chave: {chave_acesso}) capturada com sucesso do Hórus. Despacho verificado e confirmado no Erdos."
    })
    order.logs = logs

    db.commit()
    db.refresh(order)

    return {
        "status": "dispatched",
        "nro_nota_fiscal": nro_nota,
        "chave_nfe_remessa_6923": chave_acesso,
        "dat_emissao_nf": dat_emissao,
        "erdos_response": erdos_response
    }


# ==============================================================================
# CANCELAMENTO DE PEDIDO DROPSHIP
# ==============================================================================

@router.post("/orders/{company_id}/{order_id}/cancel")
async def cancel_dropship_order(
    company_id: int,
    order_id: int,
    payload: CancelOrderRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Cancela manualmente um pedido dropship com justificativa obrigatória.
    Atualiza status para CANCELLED, salva cancel_reason e cancelled_at,
    e notifica o Hub-Erdos via PATCH /pedidos/{id}/status.
    """
    _require_seller_or_master(current_user, company_id)

    order = db.query(DropshipOrder).filter(
        DropshipOrder.id == order_id,
        DropshipOrder.company_id == company_id,
    ).first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    if order.status == "CANCELLED":
        raise HTTPException(status_code=400, detail="Este pedido já está cancelado.")

    if order.status == "DISPATCHED":
        raise HTTPException(
            status_code=400,
            detail="Não é possível cancelar um pedido que já foi despachado no Hub."
        )

    reason_clean = (payload.reason or "").strip()
    if len(reason_clean) < 3:
        raise HTTPException(
            status_code=400,
            detail="Informe uma justificativa válida para o cancelamento (mínimo de 3 caracteres)."
        )

    config = _get_config_or_404(db, company_id)
    order_cred = order.erdos_credential
    erdos_client = _build_erdos_client_from_cred(config, order_cred) if order_cred else _build_erdos_client(config)

    erdos_notified = False
    erdos_error = None
    try:
        await erdos_client.update_order_status(order.external_order_id, "cancelado")
        erdos_notified = True
    except Exception as e:
        log.warning(f"[CancelOrder] Aviso ao notificar Erdos para pedido {order.external_order_id}: {e}")
        erdos_error = str(e)
    finally:
        await erdos_client.close()

    status_before = order.status
    order.status = "CANCELLED"
    order.cancel_reason = reason_clean
    order.cancelled_at = datetime.utcnow()

    # Log de auditoria
    logs = list(order.logs or [])
    user_name = getattr(current_user, "name", None) or getattr(current_user, "email", None) or f"Usuário #{current_user.id}"
    detail_msg = f"Cancelado manualmente por {user_name}. Justificativa: {reason_clean}."
    if erdos_notified:
        detail_msg += " Hub-Erdos atualizado com status 'cancelado'."
    elif erdos_error:
        detail_msg += f" (Aviso Erdos: {erdos_error})"

    logs.append({
        "at": datetime.utcnow().isoformat(),
        "event": "MANUALLY_CANCELLED",
        "erdos_status": "cancelado" if erdos_notified else order.erdos_status,
        "local_status_before": status_before,
        "local_status_after": "CANCELLED",
        "detail": detail_msg,
    })
    order.logs = logs

    db.commit()
    db.refresh(order)

    return {
        "ok": True,
        "order_id": order.id,
        "status": order.status,
        "cancel_reason": order.cancel_reason,
        "cancelled_at": order.cancelled_at.isoformat() if order.cancelled_at else None,
        "erdos_notified": erdos_notified,
    }




# ==============================================================================
# DOWNLOAD DE DOCUMENTOS
# ==============================================================================

@router.get("/orders/{company_id}/{order_id}/documents/{doc_type}")
async def get_order_document(
    company_id: int,
    order_id: int,
    doc_type: str,  # xml | danfe | etiqueta
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Retorna URL pública do documento armazenado localmente.
    doc_type: xml | danfe | etiqueta
    """
    _require_seller_or_master(current_user, company_id)

    order = db.query(DropshipOrder).filter(
        DropshipOrder.id == order_id,
        DropshipOrder.company_id == company_id,
    ).first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    path_map = {
        "xml": order.xml_path,
        "danfe": order.danfe_path,
        "etiqueta": order.label_path,
    }

    if doc_type not in path_map:
        raise HTTPException(status_code=400, detail="Tipo de documento inválido. Use: xml, danfe ou etiqueta.")

    local_path = path_map[doc_type]
    if not local_path:
        raise HTTPException(status_code=404, detail=f"Documento '{doc_type}' não disponível para este pedido.")

    # Normalizar: o path pode estar salvo como relativo (ex: "uploads/...") ou absoluto
    # Resolver sempre relativo ao diretório raiz do backend
    import pathlib
    backend_dir = pathlib.Path(__file__).resolve().parent.parent.parent  # app/api -> app -> backend root
    abs_path = pathlib.Path(local_path)
    if not abs_path.is_absolute():
        abs_path = backend_dir / local_path

    if not abs_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Arquivo '{doc_type}' não encontrado em disco. Tente sincronizar o pedido novamente."
        )

    # Retornar URL pública via /uploads montado no main.py
    # Normalizar para sempre começar com "uploads/..."
    local_str = str(abs_path)
    uploads_marker = "uploads/"
    idx = local_str.find(uploads_marker)
    if idx >= 0:
        public_url = "/" + local_str[idx:]
    else:
        public_url = f"/uploads/{company_id}/dropship/{order.external_order_id}/{abs_path.name}"

    return {"url": public_url, "path": str(abs_path)}


# ==============================================================================
# ESTOQUE
# ==============================================================================

@router.post("/stock/{company_id}/push")
async def push_stock_to_hub(
    company_id: int,
    erdos_credential_id: Optional[int] = Query(None, description="ID da credencial/token específico a enviar"),
    full_sync: bool = Query(False, description="Forçar carga completa com período amplo de 4 anos"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Consulta estoque no Hórus via Busca_AcervoB2B com filtro incremental
    (DATA_INI = stock_sync_last_run, DATA_FIM = agora) e envia ao Hub-Erdos.

    - Se erdos_credential_id for fornecido, força o envio pelo token dessa credencial.
    - Se full_sync=True, consulta período amplo de 4 anos para carga geral completa.
    - Paginação automática via OFFSET/LIMIT.
    - Salva o registro em dsp_stock_sync_log com a credencial utilizada.
    """
    _require_seller_or_master(current_user, company_id)

    config = _get_config_or_404(db, company_id)

    if not config.horus_customer:
        raise HTTPException(status_code=400, detail="Customer parceiro não configurado.")

    try:
        from app.jobs.dropship_stock_job import do_stock_push
        result = await do_stock_push(config, db, credential_id=erdos_credential_id, full_sync=full_sync)
        return result

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ErdosClientError as e:
        raise HTTPException(status_code=502, detail=f"Erro ao enviar estoque para Hub-Erdos: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro interno ao processar estoque: {str(e)}")


@router.get("/stock/{company_id}/logs")
async def get_stock_sync_logs(
    company_id: int,
    page: int = 1,
    page_size: int = 20,
    status: Optional[str] = None,   # filtro: 'ok' | 'no_items' | 'error'
    erdos_credential_id: Optional[int] = Query(None, description="Filtrar logs por token/credencial"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Lista o histórico de execuções do sync de estoque Dropship para este seller.
    Retorna logs paginados, com filtro opcional de credencial/token.
    """
    _require_seller_or_master(current_user, company_id)

    from app.models.dropship_stock_sync_log import DropshipStockSyncLog
    from sqlalchemy.orm import joinedload

    query = (
        db.query(DropshipStockSyncLog)
        .options(joinedload(DropshipStockSyncLog.erdos_credential))
        .filter(DropshipStockSyncLog.company_id == company_id)
    )
    if status:
        query = query.filter(DropshipStockSyncLog.status == status)
    if erdos_credential_id:
        query = query.filter(DropshipStockSyncLog.erdos_credential_id == erdos_credential_id)

    total = query.count()
    logs = (
        query
        .order_by(DropshipStockSyncLog.executed_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, -(-total // page_size)),
        "logs": [
            {
                "id":                     entry.id,
                "triggered_by":           entry.triggered_by,
                "status":                 entry.status,
                "data_ini":               entry.data_ini,
                "data_fim":               entry.data_fim,
                "skus_sent":              entry.skus_sent,
                "items_payload":          entry.items_payload,
                "hub_response":           entry.hub_response,
                "error_msg":              entry.error_msg,
                "executed_at":            entry.executed_at.isoformat() if entry.executed_at else None,
                "erdos_credential_id":    entry.erdos_credential_id,
                "erdos_credential_label": entry.erdos_credential.label if entry.erdos_credential else None,
            }
            for entry in logs
        ],
    }


# ==============================================================================
# STOCK SYNC — CONFIGURAÇÃO (interval / enabled)
# ==============================================================================

@router.get("/stock/{company_id}/config")
def get_stock_sync_config(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retorna configuração atual de sync automático de estoque."""
    _require_seller_or_master(current_user, company_id)
    config = _get_config_or_404(db, company_id)
    return {
        "stock_sync_enabled":      config.stock_sync_enabled,
        "stock_sync_interval_min": config.stock_sync_interval_min,
        "stock_sync_last_run":     config.stock_sync_last_run.isoformat() if config.stock_sync_last_run else None,
    }


@router.patch("/stock/{company_id}/config")
def patch_stock_sync_config(
    company_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Atualiza configuração de sync automático de estoque.
    Campos aceitos: stock_sync_enabled (bool), stock_sync_interval_min (int ≥ 1).
    """
    _require_seller_or_master(current_user, company_id)
    config = _get_config_or_404(db, company_id)

    if "stock_sync_enabled" in payload:
        config.stock_sync_enabled = bool(payload["stock_sync_enabled"])

    if "stock_sync_interval_min" in payload:
        interval = int(payload["stock_sync_interval_min"])
        if interval < 1:
            raise HTTPException(status_code=400, detail="Intervalo mínimo é 1 minuto.")
        config.stock_sync_interval_min = interval

    db.commit()
    return {
        "stock_sync_enabled":      config.stock_sync_enabled,
        "stock_sync_interval_min": config.stock_sync_interval_min,
        "stock_sync_last_run":     config.stock_sync_last_run.isoformat() if config.stock_sync_last_run else None,
    }


@router.get("/stock/{company_id}/hub")
async def get_hub_stock(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Consulta posição de estoque registrada no Hub-Erdos para este fornecedor."""
    _require_seller_or_master(current_user, company_id)

    config = _get_config_or_404(db, company_id)
    client = _build_erdos_client(config)
    try:
        result = await client.get_stock()
        return result
    except ErdosClientError as e:
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        await client.close()


# ==============================================================================
# TABELA DE PREÇOS DROPSHIP (dsp_price_table)
# ==============================================================================

class PriceTableItemResponse(BaseModel):
    id: int
    company_id: int
    erdos_credential_id: Optional[int] = None
    isbn: str
    titulo: Optional[str]
    desconto: float
    data_validade: date
    created_at: Optional[datetime]
    updated_at: Optional[datetime]
    vencido: bool = False

    class Config:
        from_attributes = True


@router.get("/price-table/{company_id}", response_model=List[PriceTableItemResponse])
async def list_price_table(
    company_id: int,
    erdos_credential_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Lista itens da tabela de preços. Filtra por credencial se informado."""
    _require_seller_or_master(current_user, company_id)
    query = db.query(DropshipPriceTable).filter(DropshipPriceTable.company_id == company_id)
    if erdos_credential_id is not None:
        query = query.filter(DropshipPriceTable.erdos_credential_id == erdos_credential_id)
    items = query.order_by(DropshipPriceTable.data_validade.desc(), DropshipPriceTable.isbn).all()
    today = date.today()
    result = []
    for item in items:
        result.append(PriceTableItemResponse(
            id=item.id,
            company_id=item.company_id,
            erdos_credential_id=item.erdos_credential_id,
            isbn=item.isbn,
            titulo=item.titulo,
            desconto=float(item.desconto),
            data_validade=item.data_validade,
            created_at=item.created_at,
            updated_at=item.updated_at,
            vencido=item.data_validade < today,
        ))
    return result


@router.post("/price-table/{company_id}/upload")
async def upload_price_table(
    company_id: int,
    erdos_credential_id: int = Query(..., description="ID da credencial Erdos a qual esta tabela de preços pertence"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Faz upload de planilha (.xlsx ou .csv) com colunas:
    isbn, titulo, desconto, data_validade.
    Realiza upsert por (company_id, erdos_credential_id, isbn).
    """
    _require_seller_or_master(current_user, company_id)

    # Valida que a credencial pertence à empresa
    cred = db.query(DspErdosCredential).filter(
        DspErdosCredential.id == erdos_credential_id,
        DspErdosCredential.company_id == company_id,
    ).first()
    if not cred:
        raise HTTPException(status_code=404, detail="Credencial Erdos não encontrada para esta empresa.")

    validate_file_size_and_extension(file, category="sheet")

    filename = (file.filename or "").lower()
    if not (filename.endswith(".xlsx") or filename.endswith(".csv")):
        raise HTTPException(status_code=400, detail="Formato inválido. Envie um arquivo .xlsx ou .csv.")

    content = await read_file_safely(file, max_size_bytes=10 * 1024 * 1024)

    rows: list = []
    try:
        if filename.endswith(".xlsx"):
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
            ws = wb.active

            # ── Leitura robusta de headers ──────────────────────────────────────
            # Aceita headers em português/abreviados e colunas sem nome (por posição).
            # Planilha esperada (com ou sem header nas primeiras colunas):
            #   Col A: isbn   | Col B: titulo | Col C: desconto | Col D: data_validade
            KNOWN_ALIASES = {
                # isbn
                "isbn": "isbn", "ean": "isbn", "codigo": "isbn", "código": "isbn",
                # titulo
                "titulo": "titulo", "título": "titulo", "nome": "titulo", "descricao": "titulo",
                "descrição": "titulo", "livro": "titulo",
                # desconto
                "desconto": "desconto", "desc": "desconto", "discount": "desconto",
                "perc": "desconto", "%": "desconto",
                # data_validade
                "data_validade": "data_validade", "validade": "data_validade",
                "vigencia": "data_validade", "vigência": "data_validade",
                "data": "data_validade", "expira": "data_validade", "vencimento": "data_validade",
                "data vigencia": "data_validade", "data vigência": "data_validade",
            }
            POSITIONAL_MAP = {0: "isbn", 1: "titulo", 2: "desconto", 3: "data_validade"}

            raw_headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
            # Resolve headers: por alias primeiro, por posição se vazio/None
            headers: list = []
            for idx_h, hval in enumerate(raw_headers):
                h_clean = str(hval or "").strip().lower()
                # Remove acentos simples para comparação
                h_norm = h_clean.replace("ê", "e").replace("ã", "a").replace("ç", "c").replace("á", "a").replace("é", "e").replace("í", "i").replace("ó", "o").replace("ú", "u")
                resolved = KNOWN_ALIASES.get(h_clean) or KNOWN_ALIASES.get(h_norm)
                if not resolved and idx_h in POSITIONAL_MAP:
                    resolved = POSITIONAL_MAP[idx_h]
                headers.append(resolved or h_clean or f"col_{idx_h}")

            log.info(f"[PriceTable] Headers resolvidos: {headers}")

            for row in ws.iter_rows(min_row=2, values_only=True):
                # Ignora linhas completamente vazias
                if all(v is None for v in row):
                    continue
                rows.append(dict(zip(headers, row)))
        else:  # csv
            import csv
            text = content.decode("utf-8-sig", errors="replace")
            reader = csv.DictReader(io.StringIO(text))
            for row in reader:
                rows.append({k.strip().lower(): v for k, v in row.items()})
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Erro ao ler o arquivo: {e}")


    imported = 0
    errors: list = []

    for idx, row in enumerate(rows, start=2):  # linha 2 = primeira linha de dados
        try:
            isbn_val = row.get("isbn")
            # ISBN pode vir como int ou float do openpyxl (ex: 9786559671977 ou 9786559671977.0)
            if isinstance(isbn_val, float):
                isbn_raw = str(int(isbn_val))
            elif isinstance(isbn_val, int):
                isbn_raw = str(isbn_val)
            else:
                isbn_raw = str(isbn_val or "").strip()

            # Ignora linhas vazias ou com ISBN inválido
            if not isbn_raw or isbn_raw.lower() in ("none", "", "nan"):
                errors.append({"linha": idx, "erro": "ISBN vazio — linha ignorada"})
                continue

            titulo_raw = str(row.get("titulo") or "").strip() or None
            desconto_raw = row.get("desconto") or row.get("desc") or 0
            validade_raw = row.get("data_validade") or row.get("validade") or row.get("data") or ""

            # Parse desconto
            try:
                desconto_val = float(str(desconto_raw).replace(",", ".").strip())
            except Exception:
                errors.append({"linha": idx, "isbn": isbn_raw, "erro": f"Desconto inválido: {desconto_raw!r}"})
                continue

            # Parse data_validade
            validade_parsed: Optional[date] = None
            if validade_raw:
                if hasattr(validade_raw, "date"):  # já é datetime do openpyxl
                    validade_parsed = validade_raw.date() if hasattr(validade_raw, "date") else validade_raw
                else:
                    validade_str = str(validade_raw).strip()
                    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%m/%d/%Y"):
                        try:
                            from datetime import datetime as dt_
                            validade_parsed = dt_.strptime(validade_str, fmt).date()
                            break
                        except ValueError:
                            continue

            if not validade_parsed:
                errors.append({"linha": idx, "isbn": isbn_raw, "erro": f"Data de validade inválida: {validade_raw!r}"})
                continue

            # Upsert por (company_id, erdos_credential_id, isbn)
            existing = db.query(DropshipPriceTable).filter(
                DropshipPriceTable.company_id == company_id,
                DropshipPriceTable.erdos_credential_id == erdos_credential_id,
                DropshipPriceTable.isbn == isbn_raw,
            ).first()

            if existing:
                existing.titulo = titulo_raw
                existing.desconto = desconto_val
                existing.data_validade = validade_parsed
                existing.erdos_credential_id = erdos_credential_id
            else:
                db.add(DropshipPriceTable(
                    company_id=company_id,
                    erdos_credential_id=erdos_credential_id,
                    isbn=isbn_raw,
                    titulo=titulo_raw,
                    desconto=desconto_val,
                    data_validade=validade_parsed,
                ))
            imported += 1
        except Exception as e:
            errors.append({"linha": idx, "erro": str(e)})

    db.commit()

    return {
        "importados": imported,
        "erros": len(errors),
        "detalhes_erros": errors,
    }


@router.delete("/price-table/{company_id}/{item_id}")
async def delete_price_table_item(
    company_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove um item específico da tabela de preços."""
    _require_seller_or_master(current_user, company_id)
    item = db.query(DropshipPriceTable).filter(
        DropshipPriceTable.id == item_id,
        DropshipPriceTable.company_id == company_id,
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item não encontrado.")
    db.delete(item)
    db.commit()
    return {"ok": True}


@router.delete("/price-table/{company_id}/clear/all")
async def clear_price_table(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove todos os itens da tabela de preços do seller."""
    _require_seller_or_master(current_user, company_id)
    deleted = db.query(DropshipPriceTable).filter(
        DropshipPriceTable.company_id == company_id
    ).delete()
    db.commit()
    return {"removidos": deleted}


# ==============================================================================
# MINUTA DE DESPACHO / TERMO DE COLETA (dsp_dispatch_manifest)
# ==============================================================================

@router.post("/orders/{company_id}/manifests", response_model=ManifestDetailResponse)
async def create_dispatch_manifest(
    company_id: int,
    payload: CreateManifestRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Cria uma Minuta de Despacho / Termo de Coleta para os pedidos selecionados.
    - Valida que todos os pedidos pertencem à empresa e estão no status DISPATCHED.
    - Calcula totais de pedidos, volumes e valor total.
    - Gera número sequencial de minuta (ex: MIN-2026-0001).
    - Vincula os pedidos e registra auditoria nos logs.
    """
    _require_seller_or_master(current_user, company_id)

    if not payload.order_ids:
        raise HTTPException(status_code=400, detail="Nenhum pedido foi selecionado.")

    from app.models.dropship_manifest import DropshipDispatchManifest
    from app.models.company import Company

    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa não encontrada.")

    # Busca os pedidos selecionados
    orders = (
        db.query(DropshipOrder)
        .filter(
            DropshipOrder.company_id == company_id,
            DropshipOrder.id.in_(payload.order_ids),
        )
        .all()
    )

    if len(orders) != len(set(payload.order_ids)):
        raise HTTPException(status_code=400, detail="Um ou mais pedidos não foram encontrados.")

    # Regra logística essencial: apenas pedidos DESPACHADOS podem entrar na minuta
    not_dispatched = [o for o in orders if o.status != "DISPATCHED"]
    if not_dispatched:
        invalid_refs = [o.external_reference or f"#{o.id}" for o in not_dispatched]
        raise HTTPException(
            status_code=400,
            detail=f"Apenas pedidos com status 'Despachado' podem ser incluídos na minuta. Pedidos inválidos: {', '.join(invalid_refs)}"
        )

    # Cálculo dos totalizadores
    total_orders = len(orders)
    total_volumes = 0
    total_value = 0.0

    for o in orders:
        items = o.items_data or []
        vol = 0
        val = 0.0
        for it in items:
            qtd = int(float(it.get("quantidade", 1)))
            preco = float(it.get("preco_unitario", 0.0) or it.get("preco", 0.0) or 0.0)
            vol += qtd
            val += (qtd * preco)
        total_volumes += max(1, vol)
        total_value += val

    # Gerar número sequencial da minuta por empresa no ano corrente
    year = datetime.utcnow().strftime("%Y")
    prefix = f"MIN-{year}-"
    last_manifest = (
        db.query(DropshipDispatchManifest)
        .filter(
            DropshipDispatchManifest.company_id == company_id,
            DropshipDispatchManifest.manifest_number.like(f"{prefix}%"),
        )
        .order_by(DropshipDispatchManifest.id.desc())
        .first()
    )
    next_seq = 1
    if last_manifest and last_manifest.manifest_number:
        try:
            seq_part = last_manifest.manifest_number.split("-")[-1]
            next_seq = int(seq_part) + 1
        except Exception:
            next_seq = db.query(DropshipDispatchManifest).filter(DropshipDispatchManifest.company_id == company_id).count() + 1

    manifest_number = f"{prefix}{next_seq:04d}"

    manifest = DropshipDispatchManifest(
        company_id=company_id,
        manifest_number=manifest_number,
        carrier_name=payload.carrier_name,
        driver_name=payload.driver_name,
        driver_document=payload.driver_document,
        vehicle_plate=payload.vehicle_plate,
        notes=payload.notes,
        total_orders=total_orders,
        total_volumes=total_volumes,
        total_value=round(total_value, 2),
        created_by_user_id=current_user.id,
    )
    db.add(manifest)
    db.flush()

    # Atualiza cada pedido com o vínculo da minuta
    now = datetime.utcnow()
    user_label = current_user.name or current_user.email or "Usuário"
    for o in orders:
        o.manifest_id = manifest.id
        o.manifest_at = now
        logs = list(o.logs or [])
        logs.append({
            "at": now.isoformat(),
            "event": "MANIFEST_CREATED",
            "detail": f"Minuta de despacho {manifest_number} gerada por {user_label}.",
        })
        o.logs = logs

    db.commit()
    db.refresh(manifest)

    # Serializa pedidos para o retorno
    serialized_orders = []
    for order in orders:
        order_dict = {
            col.name: getattr(order, col.name)
            for col in order.__table__.columns
        }
        order_dict["manifest_number"] = manifest_number
        order_dict["erdos_credential_label"] = (
            order.erdos_credential.label if order.erdos_credential else None
        )
        serialized_orders.append(order_dict)

    return {
        "id": manifest.id,
        "company_id": manifest.company_id,
        "manifest_number": manifest.manifest_number,
        "carrier_name": manifest.carrier_name,
        "driver_name": manifest.driver_name,
        "driver_document": manifest.driver_document,
        "vehicle_plate": manifest.vehicle_plate,
        "notes": manifest.notes,
        "total_orders": manifest.total_orders,
        "total_volumes": manifest.total_volumes,
        "total_value": float(manifest.total_value),
        "created_at": manifest.created_at,
        "created_by_name": user_label,
        "orders": serialized_orders,
        "company_name": company.razao_social or company.nome_fantasia or "Empresa Remetente",
        "company_cnpj": company.cnpj,
        "company_address": f"{company.logradouro or ''}, {company.numero or ''} - {company.bairro or ''} {company.cidade or ''}/{company.uf or ''}".strip(),
    }


@router.get("/orders/{company_id}/manifests/{manifest_id}", response_model=ManifestDetailResponse)
async def get_dispatch_manifest(
    company_id: int,
    manifest_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retorna detalhes e itens de uma minuta específica para reimpressão e consulta."""
    _require_seller_or_master(current_user, company_id)

    from app.models.dropship_manifest import DropshipDispatchManifest
    from app.models.company import Company

    manifest = db.query(DropshipDispatchManifest).filter(
        DropshipDispatchManifest.id == manifest_id,
        DropshipDispatchManifest.company_id == company_id,
    ).first()

    if not manifest:
        raise HTTPException(status_code=404, detail="Minuta de despacho não encontrada.")

    company = db.query(Company).filter(Company.id == company_id).first()
    orders = db.query(DropshipOrder).filter(DropshipOrder.manifest_id == manifest.id).all()

    serialized_orders = []
    for order in orders:
        order_dict = {
            col.name: getattr(order, col.name)
            for col in order.__table__.columns
        }
        order_dict["manifest_number"] = manifest.manifest_number
        order_dict["erdos_credential_label"] = (
            order.erdos_credential.label if order.erdos_credential else None
        )
        serialized_orders.append(order_dict)

    user_label = manifest.created_by.name if manifest.created_by else None

    return {
        "id": manifest.id,
        "company_id": manifest.company_id,
        "manifest_number": manifest.manifest_number,
        "carrier_name": manifest.carrier_name,
        "driver_name": manifest.driver_name,
        "driver_document": manifest.driver_document,
        "vehicle_plate": manifest.vehicle_plate,
        "notes": manifest.notes,
        "total_orders": manifest.total_orders,
        "total_volumes": manifest.total_volumes,
        "total_value": float(manifest.total_value),
        "created_at": manifest.created_at,
        "created_by_name": user_label,
        "orders": serialized_orders,
        "company_name": company.razao_social or company.nome_fantasia if company else "Empresa Remetente",
        "company_cnpj": company.cnpj if company else None,
        "company_address": f"{company.logradouro or ''}, {company.numero or ''} - {company.bairro or ''} {company.cidade or ''}/{company.uf or ''}".strip() if company else None,
    }


@router.get("/orders/{company_id}/manifests")
async def list_dispatch_manifests(
    company_id: int,
    page: int = 1,
    page_size: int = 20,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Lista o histórico de minutas geradas pela empresa."""
    _require_seller_or_master(current_user, company_id)

    from app.models.dropship_manifest import DropshipDispatchManifest

    query = (
        db.query(DropshipDispatchManifest)
        .filter(DropshipDispatchManifest.company_id == company_id)
        .order_by(DropshipDispatchManifest.created_at.desc())
    )

    total = query.count()
    items = query.offset((page - 1) * page_size).limit(page_size).all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, -(-total // page_size)),
        "manifests": [
            {
                "id": m.id,
                "manifest_number": m.manifest_number,
                "carrier_name": m.carrier_name,
                "driver_name": m.driver_name,
                "driver_document": m.driver_document,
                "vehicle_plate": m.vehicle_plate,
                "total_orders": m.total_orders,
                "total_volumes": m.total_volumes,
                "total_value": float(m.total_value),
                "created_at": m.created_at.isoformat() if m.created_at else None,
                "created_by_name": m.created_by.name if m.created_by else None,
            }
            for m in items
        ],
    }
