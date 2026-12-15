"""
Serviço & Job Automático de Recebimento e Envio de Pedidos Dropship
====================================================================
Fluxo completo (Hub-Erdos → Cronuz → Hórus ERP):
  1. Recebe pedidos novos/prontos de todas as credenciais ativas do seller no Hub-Erdos
     e baixa os documentos (XML, DANFE, Etiqueta) imediatamente.
  2. Envia os pedidos em status PENDING para o Hórus ERP (Remessa + Venda),
     registrando sucesso, parciais ou erros individualmente por pedido.
  3. Grava histórico consolidado em dsp_order_sync_log e executa expurgo > 60 dias.

Proteções de Produção:
  - Advisory Lock PostgreSQL por company_id para evitar corrida entre scheduler e manual.
  - Idempotência estrita: nunca reenvia pedido que já possua horus_pedido_remessa/venda.
  - Commit individual por pedido enviado ao Hórus para evitar perda de lote em falhas pontuais.
"""

import asyncio
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.company_settings import CompanySettings
from app.models.customer import Customer
from app.models.dropship import DropshipConfig, DropshipOrder
from app.models.dropship_erdos_credential import DspErdosCredential
from app.models.dropship_order_sync_log import DropshipOrderSyncLog
from app.models.dropship_price_table import DropshipPriceTable
from app.integrators.erdos_client import ErdosClientError

log = logging.getLogger("dropship_orders_job")


async def execute_sync_orders(
    config: DropshipConfig,
    db: Session,
    credential_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Busca pedidos no Hub-Erdos para todas as credenciais ativas (ou uma específica)
    e persiste/atualiza localmente na tabela dsp_order.
    """
    from app.api.dropship import (
        _build_erdos_client_from_cred,
        _download_and_store,
        _ensure_credentials_migrated,
    )

    _ensure_credentials_migrated(config, db)

    cred_query = db.query(DspErdosCredential).filter(
        DspErdosCredential.config_id == config.id,
        DspErdosCredential.is_active == True,  # noqa: E712
    )
    if credential_id:
        cred_query = cred_query.filter(DspErdosCredential.id == credential_id)

    credentials = cred_query.all()
    if not credentials:
        raise ValueError(
            "Nenhuma credencial Erdos ativa configurada. "
            "Configure ao menos uma credencial em Configurações → Dropship Horus."
        )

    company_id = config.company_id
    synced = 0
    updated = 0
    skipped = 0
    errors: List[Dict[str, Any]] = []
    total_hub = 0
    base_dir = f"uploads/{company_id}/dropship"
    per_credential: Dict[str, Dict[str, Any]] = {}
    received_items: List[Dict[str, Any]] = []

    async def _sync_single_credential(cred: DspErdosCredential):
        nonlocal synced, updated, skipped, total_hub
        client = _build_erdos_client_from_cred(config, cred)
        cred_synced = 0
        cred_updated = 0
        cred_hub_total = 0
        try:
            # ── Etapa 1: Prontos para despacho ───────────────────────────────
            try:
                pending_orders = await client.get_pending_orders()
            except ErdosClientError as e:
                errors.append({"credential": cred.label, "error": str(e)})
                return

            total_hub += len(pending_orders)
            cred_hub_total += len(pending_orders)

            for order_data in pending_orders:
                external_id = order_data.get("id_pedido_erdos")
                if not external_id:
                    continue

                existing = db.query(DropshipOrder).filter(
                    DropshipOrder.company_id == company_id,
                    DropshipOrder.external_order_id == external_id,
                ).first()

                if existing:
                    if not existing.erdos_credential_id:
                        existing.erdos_credential_id = cred.id
                    if existing.status not in ["PENDING"]:
                        skipped += 1
                        continue

                order_dir = f"{base_dir}/{external_id}"
                xml_path = danfe_path = label_path = None

                doc_fiscal = order_data.get("documentos_fiscais", {}) or {}
                logistica = order_data.get("logistica", {}) or {}
                xml_url = doc_fiscal.get("url_xml_nfe_venda_6120")
                danfe_url = doc_fiscal.get("url_pdf_danfe")
                label_url = logistica.get("url_pdf_etiqueta_postagem")

                try:
                    if xml_url:
                        xml_path = await _download_and_store(client, xml_url, f"{order_dir}/nfe.xml")
                    if danfe_url:
                        danfe_path = await _download_and_store(client, danfe_url, f"{order_dir}/danfe.pdf")
                    if label_url:
                        label_path = await _download_and_store(client, label_url, f"{order_dir}/etiqueta.pdf")
                except Exception as e:
                    errors.append({"credential": cred.label, "order": external_id, "error": f"Download: {str(e)}"})

                released_at = None
                try:
                    data_lib = order_data.get("data_liberacao")
                    if data_lib:
                        released_at = datetime.fromisoformat(data_lib.replace("Z", "+00:00"))
                except Exception:
                    pass

                if existing:
                    existing.external_reference = order_data.get("referencia")
                    existing.channel = order_data.get("canal_origem")
                    existing.released_at = released_at
                    existing.customer_data = order_data.get("dados_cliente")
                    existing.items_data = order_data.get("itens")
                    existing.logistics_data = {k: v for k, v in logistica.items() if k != "url_pdf_etiqueta_postagem"}
                    existing.fiscal_data = {k: v for k, v in doc_fiscal.items() if not k.startswith("url_")}
                    if xml_path:
                        existing.xml_path = xml_path
                    if danfe_path:
                        existing.danfe_path = danfe_path
                    if label_path:
                        existing.label_path = label_path
                    existing.synced_at = datetime.utcnow()
                    if not existing.erdos_credential_id:
                        existing.erdos_credential_id = cred.id
                    updated += 1
                    cred_updated += 1
                    received_items.append({
                        "order_id": existing.id,
                        "external_order_id": existing.external_order_id,
                        "external_reference": existing.external_reference,
                        "erdos_credential_id": cred.id,
                        "erdos_credential_label": cred.label,
                        "receive_status": "updated",
                    })
                else:
                    new_order = DropshipOrder(
                        company_id=company_id,
                        config_id=config.id,
                        erdos_credential_id=cred.id,
                        external_order_id=external_id,
                        external_reference=order_data.get("referencia"),
                        channel=order_data.get("canal_origem"),
                        status="PENDING",
                        released_at=released_at,
                        customer_data=order_data.get("dados_cliente"),
                        items_data=order_data.get("itens"),
                        logistics_data={k: v for k, v in logistica.items() if k != "url_pdf_etiqueta_postagem"},
                        fiscal_data={k: v for k, v in doc_fiscal.items() if not k.startswith("url_")},
                        xml_path=xml_path,
                        danfe_path=danfe_path,
                        label_path=label_path,
                        synced_at=datetime.utcnow(),
                    )
                    db.add(new_order)
                    db.flush()
                    synced += 1
                    cred_synced += 1
                    received_items.append({
                        "order_id": new_order.id,
                        "external_order_id": new_order.external_order_id,
                        "external_reference": new_order.external_reference,
                        "erdos_credential_id": cred.id,
                        "erdos_credential_label": cred.label,
                        "receive_status": "new",
                    })

            # ── Etapa 2: Recupera pedidos ausentes (status avançado) ────────
            try:
                all_erdos_orders = await client.get_all_orders()
                db.flush()

                known_ids = {
                    row.external_order_id
                    for row in db.query(DropshipOrder.external_order_id).filter(
                        DropshipOrder.company_id == company_id
                    ).all()
                }

                for ep in all_erdos_orders:
                    ep_id = ep.get("id")
                    ep_status = ep.get("status", "")
                    if not ep_id or ep_id in known_ids or ep_status == "cancelado":
                        continue

                    master = ep.get("pedidos_master") or {}
                    items_raw = ep.get("itens_sub_pedido") or []
                    items_normalized = [
                        {
                            "sku_fornecedor": i.get("sku") or i.get("sku_fornecedor"),
                            "titulo": i.get("titulo"),
                            "quantidade": i.get("quantidade"),
                        }
                        for i in items_raw
                    ]

                    order_dir = f"{base_dir}/{ep_id}"
                    xml_path = danfe_path = label_path = None
                    for fetch_fn, store_name, url_key in [
                        (client.get_xml_url, "nfe.xml", ("url", "url_xml", "url_documento")),
                        (client.get_danfe_url, "danfe.pdf", ("url", "url_danfe", "url_documento")),
                        (client.get_label_url, "etiqueta.pdf", ("url", "url_etiqueta", "url_documento")),
                    ]:
                        try:
                            resp = await fetch_fn(ep_id)
                            doc_url = next((resp.get(k) for k in url_key if resp.get(k)), None)
                            if doc_url:
                                stored = await _download_and_store(client, doc_url, f"{order_dir}/{store_name}")
                                if store_name == "nfe.xml":
                                    xml_path = stored
                                elif store_name == "danfe.pdf":
                                    danfe_path = stored
                                else:
                                    label_path = stored
                        except Exception:
                            pass

                    released_at = None
                    try:
                        raw_dt = ep.get("criado_em") or ep.get("data_liberacao")
                        if raw_dt:
                            released_at = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
                    except Exception:
                        pass

                    recovered_order = DropshipOrder(
                        company_id=company_id,
                        config_id=config.id,
                        erdos_credential_id=cred.id,
                        external_order_id=ep_id,
                        external_reference=master.get("referencia"),
                        channel=master.get("canal_origem"),
                        status="PENDING",
                        released_at=released_at,
                        customer_data=None,
                        items_data=items_normalized,
                        logistics_data={"forma_envio": None},
                        fiscal_data={},
                        xml_path=xml_path,
                        danfe_path=danfe_path,
                        label_path=label_path,
                        synced_at=datetime.utcnow(),
                    )
                    db.add(recovered_order)
                    db.flush()
                    known_ids.add(ep_id)
                    synced += 1
                    cred_synced += 1
                    received_items.append({
                        "order_id": recovered_order.id,
                        "external_order_id": recovered_order.external_order_id,
                        "external_reference": recovered_order.external_reference,
                        "erdos_credential_id": cred.id,
                        "erdos_credential_label": cred.label,
                        "receive_status": "recovered",
                    })
                    log.info(
                        f"[DropshipSync] Pedido recuperado (cred={cred.label} status={ep_status}): "
                        f"company={company_id} external_ref={master.get('referencia')} id={ep_id}"
                    )

            except Exception as e:
                log.warning(f"[DropshipSync] Etapa de recuperação falhou para cred={cred.label}: {e}")
                errors.append({"credential": cred.label, "type": "recovery_sync", "error": str(e)})

        finally:
            await client.close()
            per_credential[str(cred.id)] = {
                "credential_id": cred.id,
                "label": cred.label,
                "hub_total": cred_hub_total,
                "synced": cred_synced,
                "updated": cred_updated,
            }

    for cred in credentials:
        await _sync_single_credential(cred)

    db.commit()

    return {
        "synced": synced,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
        "total_hub": total_hub,
        "credentials_synced": len(credentials),
        "by_credential": list(per_credential.values()),
        "received_items": received_items,
    }


async def _fetch_horus_order_summary(
    horus_clients: Any,
    cod_empresa: Any,
    cod_filial: Any,
    cod_ped_venda: str,
    cod_cli: Optional[str] = None,
) -> tuple[int, str]:
    """Consulta QTD_ITENS_TOTAL e STATUS_PEDIDO_VENDA no Hórus via Busca_PedidosVenda."""
    if not cod_empresa or not cod_filial or not cod_ped_venda:
        return 0, ""
    try:
        params: Dict[str, Any] = {
            "COD_EMPRESA": str(cod_empresa).strip().upper(),
            "COD_FILIAL": str(cod_filial).strip().upper(),
            "COD_PED_VENDA": str(cod_ped_venda).strip(),
            "LIMIT": 1,
            "OFFSET": 0,
        }
        if cod_cli:
            params["COD_CLI"] = str(cod_cli).strip()
        res = await horus_clients.get("Busca_PedidosVenda", params=params)
        if res and isinstance(res, list):
            for row in res:
                if not row.get("Falha") and str(row.get("COD_PED_VENDA") or "").strip() == str(cod_ped_venda).strip():
                    qty = int(row.get("QTD_ITENS_TOTAL") or 0)
                    status = str(row.get("STATUS_PEDIDO_VENDA") or "").strip().upper()
                    return qty, status
    except Exception as e:
        log.warning(f"[Dropship] Busca_PedidosVenda resumo pedido={cod_ped_venda} falhou: {e}")
    return 0, ""


async def _check_horus_item_inserted(
    horus_orders: Any,
    cod_ped_venda: str,
    isbn: str,
    cod_item: Optional[Any] = None,
) -> bool:
    """Verifica no Hórus se um item já foi gravado no pedido após timeout/erro de rede."""
    try:
        existing_items = await horus_orders.get_order_items(cod_ped_venda, limit=50)
        if existing_items and isinstance(existing_items, list) and not existing_items[0].get("Falha"):
            isbn_norm = str(isbn or "").strip().upper()
            cod_item_norm = str(cod_item or "").strip()
            for row in existing_items:
                row_isbn = str(
                    row.get("BARRAS_ISBN")
                    or row.get("COD_BARRA")
                    or row.get("COD_BARRAS")
                    or row.get("COD_ISBN")
                    or ""
                ).strip().upper()
                row_cod = str(row.get("COD_ITEM") or "").strip()
                if (isbn_norm and row_isbn == isbn_norm) or (cod_item_norm and row_cod == cod_item_norm):
                    return True
    except Exception as e:
        log.warning(f"[Dropship] Falha ao checar itens do pedido #{cod_ped_venda} após erro: {e}")
    return False


async def execute_send_order_to_horus(
    order: DropshipOrder,
    config: DropshipConfig,
    db: Session,
    raise_http_errors: bool = True,
) -> Dict[str, Any]:
    """
    Envia um único pedido Dropship para o Hórus ERP (Remessa 6.923 + Venda 6.118).
    Reutilizada pelo endpoint manual (síncrono/assíncrono) e pelo job automático.

    Garantias de segurança & idempotência:
      1. Advisory Lock PostgreSQL por order.id (impede duplo disparo concorrente).
      2. Checkpoints imediatos em dsp_order (horus_cod_cli_final, horus_pedido_remessa, horus_pedido_venda).
      3. Recuperação no Hórus por COD_PEDIDO_ORIGEM caso um timeout anterior tenha criado o pedido lá.
      4. Verificação de itens/status existentes antes de reinserir itens ou pular etapas.
      5. Atualização progressiva em order.horus_send_state para barra de progresso real na UI.
    """
    from app.api.dropship import (
        _build_erdos_client,
        _build_erdos_client_from_cred,
        _get_horus_item_info,
        _get_or_create_horus_customer,
        _uppercase_payload,
        _validate_preflight,
    )
    from app.integrators.horus_clients import HorusClients
    from app.integrators.horus_orders import HorusOrders

    company_id = order.company_id
    order_lock_key = 9200000 + int(order.id)

    lock_acquired = db.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": order_lock_key}).scalar()
    if not lock_acquired:
        msg_busy = "Este pedido já está sendo enviado ao Hórus em outra requisição. Aguarde a conclusão."
        if raise_http_errors:
            raise HTTPException(status_code=409, detail=msg_busy)
        return {
            "status": "error",
            "order_id": order.id,
            "horus_pedido_remessa": order.horus_pedido_remessa,
            "horus_pedido_venda": order.horus_pedido_venda,
            "error": msg_busy,
            "errors": [msg_busy],
        }

    def _update_send_state(
        running: bool,
        percent: int,
        step: str,
        state_status: str = "running",
        error: Optional[str] = None,
        err_list: Optional[List[str]] = None,
    ):
        try:
            order.horus_send_state = {
                "running": running,
                "percent": percent,
                "step": step,
                "status": state_status,
                "error": error,
                "errors": err_list or [],
                "updated_at": datetime.utcnow().isoformat(),
            }
            db.commit()
        except Exception as _st_err:
            log.warning(f"[Dropship] Falha não bloqueante ao gravar horus_send_state order={order.id}: {_st_err}")
            db.rollback()

    def _fail(status_code: int, detail: Any, error_text: str):
        if order.status == "PENDING":
            order.last_sync_error = error_text[:1000]
            order.last_sync_error_at = datetime.utcnow()
        order.horus_send_state = {
            "running": False,
            "percent": 100,
            "step": "Falha ao enviar ao Hórus",
            "status": "error",
            "error": error_text[:1000],
            "errors": detail.get("erros", [error_text]) if isinstance(detail, dict) else [error_text],
            "updated_at": datetime.utcnow().isoformat(),
        }
        try:
            db.commit()
        except Exception:
            db.rollback()
        if raise_http_errors:
            raise HTTPException(status_code=status_code, detail=detail)
        return {
            "status": "error",
            "order_id": order.id,
            "horus_pedido_remessa": order.horus_pedido_remessa,
            "horus_pedido_venda": order.horus_pedido_venda,
            "error": error_text,
            "errors": [error_text],
        }

    try:
        # Trava de idempotência imediata na base atualizada
        db.refresh(order)

        # 3. Carregar credencial Erdos do pedido (multi-token)
        cred = order.erdos_credential
        if not cred:
            cred = db.query(DspErdosCredential).filter(
                DspErdosCredential.config_id == config.id,
                DspErdosCredential.is_primary == True,  # noqa: E712
                DspErdosCredential.is_active == True,  # noqa: E712
            ).first() or db.query(DspErdosCredential).filter(
                DspErdosCredential.config_id == config.id,
                DspErdosCredential.is_active == True,  # noqa: E712
            ).first()

        # Parâmetros fiscais: da credencial (por CNPJ) ou do config legado
        fiscal_intra = (
            (cred.horus_fiscal_param_remessa_intra if cred else None)
            or config.horus_fiscal_param_remessa_intra
            or config.horus_fiscal_param_remessa
        )
        fiscal_inter = (
            (cred.horus_fiscal_param_remessa_inter if cred else None)
            or config.horus_fiscal_param_remessa_inter
            or config.horus_fiscal_param_remessa
        )
        fiscal_venda = (
            (cred.horus_fiscal_param_venda if cred else None)
            or config.horus_fiscal_param_venda
        )

        # 4. Carregar empresa e customer ERDOS da credencial
        company = db.query(Company).filter(Company.id == company_id).first()
        if not company:
            return _fail(404, "Empresa não encontrada.", "Empresa não encontrada.")

        if cred and cred.horus_customer_id:
            customer_erdos = cred.horus_customer
        else:
            customer_erdos = (
                db.query(Customer).filter(Customer.id == config.horus_customer_id).first()
                if config.horus_customer_id else None
            )

        if not customer_erdos or not customer_erdos.id_guid or not customer_erdos.id_doc:
            return _fail(
                400,
                "Customer ERDOS não possui id_guid/id_doc configurados.",
                "Customer ERDOS não possui id_guid/id_doc configurados.",
            )

        # 5. Validação Pré-Voo
        customer_data = order.customer_data or {}
        usar_remessa = getattr(config, "usar_pedido_remessa", True)
        preflight_errors = _validate_preflight(
            order=order,
            config=config,
            customer_data=customer_data,
            fiscal_intra=fiscal_intra,
            fiscal_inter=fiscal_inter,
            usar_pedido_remessa=usar_remessa,
            fiscal_venda=fiscal_venda,
            customer_erdos=customer_erdos,
        )
        if preflight_errors:
            return _fail(
                422,
                {
                    "mensagem": "Validação falhou. Corrija os erros abaixo antes de reenviar o pedido ao Hórus.",
                    "erros": preflight_errors,
                },
                " | ".join(preflight_errors),
            )

        # 6. Verificar integração Hórus habilitada
        settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
        if not settings or not settings.horus_enabled:
            return _fail(400, "Integração Hórus não habilitada.", "Integração Hórus não habilitada.")

        _update_send_state(True, 15, "Consultando catálogo e preços no Hórus...")

        # 7. Preparar dados base (sempre em CAIXA ALTA para integração ERP)
        ext_id = str(order.external_reference or order.external_order_id or order.id).strip().upper()
        cod_origem_remessa = f"RM-{ext_id[:20]}".upper()
        cod_origem_venda = f"VD-{ext_id[:20]}".upper()
        cnpj_destino = re.sub(r"\D", "", str(company.document or ""))
        id_doc_erdos = re.sub(r"\D", "", str(customer_erdos.id_doc)) if customer_erdos.id_doc else ""
        id_guid_erdos = (customer_erdos.id_guid or "").strip().upper()

        # 8. Determinar parâmetro fiscal da remessa (intra × inter estado)
        uf_seller = str(getattr(settings, "state", "") or getattr(company, "state", "") or "").strip().upper()
        uf_cliente = str(customer_data.get("uf") or "").strip().upper()
        if uf_seller and uf_cliente and uf_seller == uf_cliente:
            fiscal_remessa = fiscal_intra or fiscal_inter
        else:
            fiscal_remessa = fiscal_inter or fiscal_intra

        horus_clients = HorusClients(db, company_id)
        horus_orders = HorusOrders(db, company_id)

        errors: list = []
        cod_ped_remessa = order.horus_pedido_remessa
        cod_ped_venda = order.horus_pedido_venda
        cod_cli_final = order.horus_cod_cli_final

        # Buscar COD_CLI do cliente parceiro ERDOS no Hórus para a credencial correspondente
        cod_cli_erdos = getattr(cred, "horus_customer_cod_cli", None) if cred else getattr(config, "horus_customer_cod_cli", None)

        if not cod_cli_erdos and customer_erdos and customer_erdos.document:
            doc_erdos_clean = re.sub(r"\D", "", str(customer_erdos.document))
            try:
                busca_erdos = await horus_clients.get_client_b2c(cnpj_destino="", cpf=doc_erdos_clean)
                if busca_erdos and not busca_erdos.get("error") and busca_erdos.get("data"):
                    cod_cli_erdos = str(busca_erdos["data"].get("COD_CLI") or busca_erdos["data"].get("CODIGO") or "").strip()
                    if cod_cli_erdos:
                        if cred:
                            cred.horus_customer_cod_cli = cod_cli_erdos
                        if config and (not cred or getattr(cred, "is_primary", False)):
                            config.horus_customer_cod_cli = cod_cli_erdos
                        db.commit()
                        log.info(f"[Dropship] COD_CLI do cliente ERDOS ({customer_erdos.name}) no Hórus salvo na credencial: {cod_cli_erdos}")
            except Exception as _e_erdos:
                log.warning(f"[Dropship] Busca_Cliente p/ Erdos falhou: {_e_erdos}")

        log.info(f"[Dropship] COD_CLI ERDOS confirmado p/ alteração de status B2B (cred={getattr(cred, 'label', 'N/A')}): {cod_cli_erdos}")

        try:
            itens = order.items_data or []

            # ───────────────────────────────────────────────────────────────────
            # STEP A — Pré-buscar COD_ITEM e VLR_CAPA de todos os itens (cache)
            # ───────────────────────────────────────────────────────────────────
            item_info_map: Dict[str, Dict[str, Any]] = {}
            for item in itens:
                isbn = (
                    item.get("sku")
                    or item.get("sku_fornecedor")
                    or item.get("isbn")
                    or item.get("barras_isbn")
                    or ""
                ).strip().upper()
                if isbn and isbn not in item_info_map:
                    info = await _get_horus_item_info(
                        db=db,
                        company_id=company_id,
                        isbn=isbn,
                        horus_orders=horus_orders,
                        cnpj_destino=cnpj_destino,
                        id_doc_erdos=id_doc_erdos,
                        id_guid_erdos=id_guid_erdos,
                        horus_clients=horus_clients,
                    )
                    item_info_map[isbn] = info

            # ───────────────────────────────────────────────────────────────────
            # STEP B — Buscar/criar cliente final no Hórus
            # ───────────────────────────────────────────────────────────────────
            if usar_remessa:
                _update_send_state(True, 35, "Localizando ou cadastrando destinatário no Hórus...")
                if not cod_cli_final:
                    try:
                        cod_cli_final = await _get_or_create_horus_customer(
                            horus_clients=horus_clients,
                            customer_data=customer_data,
                            config=config,
                            cnpj_destino=cnpj_destino,
                            seller_company=company,
                        )
                    except ValueError as e:
                        return _fail(
                            422,
                            {
                                "mensagem": "Falha ao registrar o cliente no Hórus. Nenhum pedido foi enviado.",
                                "erros": [str(e)],
                            },
                            str(e),
                        )

                if not cod_cli_final:
                    msg_no_cli = "CPF/CNPJ não retornou COD_CLI válido. Verifique os dados e tente novamente."
                    return _fail(
                        422,
                        {
                            "mensagem": "Não foi possível registrar ou localizar o cliente no Hórus.",
                            "erros": [msg_no_cli],
                        },
                        msg_no_cli,
                    )

                # Checkpoint cliente final
                if order.horus_cod_cli_final != cod_cli_final:
                    order.horus_cod_cli_final = cod_cli_final
                    db.commit()

                # ───────────────────────────────────────────────────────────────────
                # PEDIDO 1 — REMESSA (CFOP 6.923): B2C — entrega ao cliente final
                # ───────────────────────────────────────────────────────────────────
                _update_send_state(True, 55, "Criando pedido de Remessa (6.923) no Hórus...")
                remessa_existing_items_count = 0
                remessa_existing_status = ""

                # Recuperação anti-duplicidade se já criado anteriormente no Hórus
                if not cod_ped_remessa and settings.horus_company and settings.horus_branch:
                    try:
                        check_rem_params = _uppercase_payload({
                            "COD_EMPRESA": settings.horus_company,
                            "COD_FILIAL": settings.horus_branch,
                            "COD_CLI": cod_cli_final,
                            "COD_PEDIDO_ORIGEM": cod_origem_remessa,
                            "LIMIT": 5,
                            "OFFSET": 0,
                        })
                        existing_rem_res = await horus_clients.get("Busca_PedidosVenda", params=check_rem_params)  # type: ignore[attr-defined]
                        if existing_rem_res and isinstance(existing_rem_res, list):
                            for r_item in existing_rem_res:
                                if not r_item.get("Falha") and str(r_item.get("COD_PEDIDO_ORIGEM") or "").strip().upper() == cod_origem_remessa:
                                    found_rem = str(r_item.get("COD_PED_VENDA") or "").strip()
                                    if found_rem:
                                        cod_ped_remessa = found_rem
                                        remessa_existing_items_count = int(r_item.get("QTD_ITENS_TOTAL") or 0)
                                        remessa_existing_status = str(r_item.get("STATUS_PEDIDO_VENDA") or "").strip().upper()
                                        log.info(
                                            f"[Dropship] Remessa #{cod_ped_remessa} recuperada no Hórus por COD_PEDIDO_ORIGEM={cod_origem_remessa} "
                                            f"(itens={remessa_existing_items_count}, status={remessa_existing_status})"
                                        )
                                        break
                    except Exception as _chk_rem_err:
                        log.warning(f"[Dropship] Verificação prévia de Remessa ignorada: {_chk_rem_err}")

                if not cod_ped_remessa:
                    obs_remessa = (
                        f"DROPSHIP ERDOS | PEDIDO ERDOS #{order.external_order_id} | REF: {order.external_reference or order.external_order_id} "
                        f"| CLIENTE: {customer_data.get('nome', 'N/A')} "
                        f"| CPF: {customer_data.get('cpf_cnpj', 'N/A')} "
                        f"| CEP: {customer_data.get('cep', 'N/A')}"
                    ).upper()
                    remessa_params: Dict[str, Any] = {
                        "TIPO_PEDIDO_V_T_D": "L",
                        "COD_PARAM_FISCAL": fiscal_remessa,
                        "COD_PEDIDO_ORIGEM": cod_origem_remessa,
                        "OBS_PEDIDO": obs_remessa,
                    }
                    if settings.horus_company:
                        remessa_params["COD_EMPRESA"] = settings.horus_company
                    if settings.horus_branch:
                        remessa_params["COD_FILIAL"] = settings.horus_branch
                    if cod_cli_final:
                        remessa_params["COD_CLI"] = cod_cli_final
                    if config.horus_cod_metodo:
                        remessa_params["COD_METODO"] = config.horus_cod_metodo
                    if config.horus_cod_endereco:
                        remessa_params["COD_TPO_END"] = config.horus_cod_endereco
                    if config.horus_cod_transp:
                        remessa_params["COD_TRANSP"] = config.horus_cod_transp
                    if config.horus_frete_emit_dest:
                        remessa_params["FRETE_EMIT_DEST"] = str(config.horus_frete_emit_dest).strip().upper()

                    remessa_params = _uppercase_payload(remessa_params)
                    remessa_result = await horus_clients.get("InsPedidoVenda", params=remessa_params)  # type: ignore[attr-defined]

                    if remessa_result and isinstance(remessa_result, list):
                        if remessa_result[0].get("Falha"):
                            msg_horus = remessa_result[0].get("Mensagem", "Erro desconhecido no Hórus")
                            return _fail(
                                422,
                                {
                                    "mensagem": "Falha ao criar o Pedido de Remessa no Hórus. O Pedido de Venda NÃO foi enviado.",
                                    "erros": [f"Remessa (InsPedidoVenda): {msg_horus}"],
                                },
                                f"Remessa (InsPedidoVenda): {msg_horus}",
                            )
                        else:
                            cod_ped_remessa = str(remessa_result[0].get("COD_PED_VENDA") or "").strip() or None
                elif remessa_existing_items_count == 0 or not remessa_existing_status:
                    # Reconcilia contagem real de itens e status atual no Hórus quando veio do checkpoint local
                    remessa_existing_items_count, remessa_existing_status = await _fetch_horus_order_summary(
                        horus_clients=horus_clients,
                        cod_empresa=settings.horus_company,
                        cod_filial=settings.horus_branch,
                        cod_ped_venda=cod_ped_remessa,
                        cod_cli=cod_cli_final,
                    )
                    if remessa_existing_items_count == 0:
                        try:
                            rem_items_exist = await horus_orders.get_order_items(cod_ped_remessa, limit=50)
                            if rem_items_exist and isinstance(rem_items_exist, list) and not rem_items_exist[0].get("Falha"):
                                remessa_existing_items_count = len(rem_items_exist)
                        except Exception:
                            pass
                    log.info(
                        f"[Dropship] Remessa #{cod_ped_remessa} reconciliada do checkpoint "
                        f"(itens={remessa_existing_items_count}, status={remessa_existing_status})"
                    )

                if not cod_ped_remessa:
                    msg_empty = "Hórus não retornou o código do Pedido de Remessa."
                    return _fail(
                        422,
                        {
                            "mensagem": "Hórus não retornou o código do Pedido de Remessa. O Pedido de Venda NÃO foi enviado.",
                            "erros": ["Verifique os parâmetros enviados e tente novamente."],
                        },
                        msg_empty,
                    )

                # Checkpoint imediato da Remessa criada no banco (evita duplicidade futura)
                if order.horus_pedido_remessa != str(cod_ped_remessa):
                    order.horus_pedido_remessa = str(cod_ped_remessa)
                    db.commit()

                # Inserir itens na Remessa somente se ainda não houver itens inseridos
                if remessa_existing_items_count == 0:
                    for item in itens:
                        isbn = (
                            item.get("sku") or item.get("sku_fornecedor")
                            or item.get("isbn") or item.get("barras_isbn") or ""
                        ).strip().upper()
                        qty = int(item.get("quantidade") or item.get("qty") or 1)
                        if not isbn:
                            errors.append(f"Item sem SKU/ISBN: {item}")
                            continue

                        info = item_info_map.get(isbn, {})
                        cod_item = info.get("cod_item")
                        vlr_capa = info.get("vlr_capa", 0.0)

                        if not cod_item:
                            errors.append(f"COD_ITEM não encontrado para ISBN={isbn} — item não inserido na remessa")
                            continue

                        perc_desc = float(config.perc_desconto_remessa or 0)
                        vlr_liq = round(vlr_capa * (1 - perc_desc / 100), 2) if perc_desc > 0 else float(vlr_capa)
                        item_params_remessa: Dict[str, Any] = {
                            "COD_PED_VENDA": cod_ped_remessa,
                            "COD_ITEM": cod_item,
                            "QTD_PEDIDA": qty,
                            "VLR_LIQUIDO": vlr_liq,
                        }
                        if settings.horus_company:
                            item_params_remessa["COD_EMPRESA"] = settings.horus_company
                        if settings.horus_branch:
                            item_params_remessa["COD_FILIAL"] = settings.horus_branch
                        if cod_cli_final:
                            item_params_remessa["COD_CLI"] = cod_cli_final

                        item_params_remessa = _uppercase_payload(item_params_remessa)
                        try:
                            res_rem_item = await horus_clients.get("InsItensPedidoVenda", params=item_params_remessa)  # type: ignore[attr-defined]
                            if res_rem_item and isinstance(res_rem_item, list) and len(res_rem_item) > 0:
                                item_r0 = res_rem_item[0]
                                if item_r0.get("Falha") or item_r0.get("FALHA") == "S":
                                    msg_ri = item_r0.get("Mensagem") or item_r0.get("MENSAGEM") or str(item_r0)
                                    errors.append(f"Remessa item {isbn}: {msg_ri}")
                        except Exception as e_rem_item:
                            if await _check_horus_item_inserted(horus_orders, cod_ped_remessa, isbn, cod_item=cod_item):
                                log.warning(
                                    f"[Dropship] Timeout/erro em InsItensPedidoVenda Remessa #{cod_ped_remessa} "
                                    f"(ISBN={isbn}), mas o item já foi gravado no Hórus ({e_rem_item}). Prosseguindo."
                                )
                            else:
                                raise

                # Muda status Remessa → AltStatus_Pedido (target: LEX ou config) se ainda estiver NOV/desconhecido
                target_status = (config.horus_status_envio_erp or "LEX").strip().upper()
                if cod_ped_remessa and remessa_existing_status in ("", "NOV"):
                    alt_status_params: Dict[str, Any] = {
                        "COD_EMPRESA": settings.horus_company,
                        "COD_FILIAL": settings.horus_branch,
                        "COD_CLI": cod_cli_final,
                        "COD_PED_VENDA": cod_ped_remessa,
                        "STA_PEDIDO": target_status,
                    }
                    alt_status_params = _uppercase_payload(
                        {k: v for k, v in alt_status_params.items() if v is not None and v != ""}
                    )
                    try:
                        alt_res = await horus_clients.get("AltStatus_Pedido", params=alt_status_params)  # type: ignore[attr-defined]
                        log.info(f"[Dropship] AltStatus_Pedido remessa resposta: {alt_res}")
                        if alt_res and isinstance(alt_res, list) and len(alt_res) > 0:
                            item_alt = alt_res[0]
                            if item_alt.get("Falha") or item_alt.get("FALHA") == "S":
                                msg_alt = item_alt.get("Mensagem") or item_alt.get("MENSAGEM") or str(item_alt)
                                errors.append(f"AltStatus_Pedido Remessa ({target_status}): {msg_alt}")
                        elif alt_res and isinstance(alt_res, dict):
                            if alt_res.get("Falha") or alt_res.get("FALHA") == "S":
                                msg_alt = alt_res.get("Mensagem") or alt_res.get("MENSAGEM") or str(alt_res)
                                errors.append(f"AltStatus_Pedido Remessa ({target_status}): {msg_alt}")
                    except Exception as _e:
                        _, status_rem_now = await _fetch_horus_order_summary(
                            horus_clients=horus_clients,
                            cod_empresa=settings.horus_company,
                            cod_filial=settings.horus_branch,
                            cod_ped_venda=cod_ped_remessa,
                            cod_cli=cod_cli_final,
                        )
                        if status_rem_now in (target_status, "LEX", "FAT", "ENT"):
                            log.warning(
                                f"[Dropship] AltStatus_Pedido Remessa #{cod_ped_remessa} teve erro ({_e}), "
                                f"mas já está com status={status_rem_now} no Hórus. Prosseguindo."
                            )
                        else:
                            log.error(f"[Dropship] AltStatus_Pedido remessa falhou: {_e}")
                            errors.append(f"AltStatus_Pedido Remessa ({target_status}): {_e}")

            # ─────────────────────────────────────────────────────────────────────────
            # PEDIDO 2 — VENDA (CFOP 6.118): customer ERDOS → LAP → LFT (CAIXA ALTA)
            # ─────────────────────────────────────────────────────────────────────────
            _update_send_state(True, 75, "Criando pedido de Venda (6.118) e avançando status...")
            venda_existing_items_count = 0
            venda_existing_status = ""

            if not cod_ped_venda:
                try:
                    check_vd_params = _uppercase_payload({
                        "ID_DOC": id_doc_erdos,
                        "ID_GUID": id_guid_erdos,
                        "CNPJ_DESTINO": cnpj_destino,
                        "COD_PEDIDO_ORIGEM": cod_origem_venda,
                        "LIMIT": 5,
                        "OFFSET": 0,
                    })
                    existing_vd_res = await horus_orders.get("Busca_PedidosVenda", params=check_vd_params)  # type: ignore[attr-defined]
                    if existing_vd_res and isinstance(existing_vd_res, list):
                        for v_item in existing_vd_res:
                            if not v_item.get("Falha") and str(v_item.get("COD_PEDIDO_ORIGEM") or "").strip().upper() == cod_origem_venda:
                                found_vd = str(v_item.get("COD_PED_VENDA") or "").strip()
                                if found_vd:
                                    cod_ped_venda = found_vd
                                    venda_existing_items_count = int(v_item.get("QTD_ITENS_TOTAL") or 0)
                                    venda_existing_status = str(v_item.get("STATUS_PEDIDO_VENDA") or "").strip().upper()
                                    log.info(
                                        f"[Dropship] Venda #{cod_ped_venda} recuperada no Hórus por COD_PEDIDO_ORIGEM={cod_origem_venda} "
                                        f"(itens={venda_existing_items_count}, status={venda_existing_status})"
                                    )
                                    break
                except Exception as _chk_vd_err:
                    log.warning(f"[Dropship] Verificação prévia de Venda ignorada: {_chk_vd_err}")

            if not cod_ped_venda:
                if usar_remessa:
                    obs_venda = (
                        f"DROPSHIP VENDA ERDOS | PEDIDO ERDOS #{order.external_order_id} | REF: {order.external_reference or order.external_order_id}"
                    ).upper()
                else:
                    c = customer_data
                    end_partes = [
                        c.get("endereco", ""),
                        c.get("numero", ""),
                        c.get("complemento") or "",
                    ]
                    end_str = ", ".join(p for p in end_partes if p).rstrip(", ")
                    localidade = f"{c.get('cidade', '')} - {c.get('uf', '')}".strip(" -")
                    bairro = c.get("bairro", "")
                    cep = f"CEP: {c.get('cep', '')}".strip() if c.get("cep") else ""
                    obs_venda = (
                        f"DROPSHIP VENDA ERDOS | REF: {order.external_reference or order.external_order_id} "
                        f"| CLIENTE: {c.get('nome', 'N/A')} | CPF/CNPJ: {c.get('cpf_cnpj', 'N/A')} "
                        f"| END: {end_str} - {bairro} - {localidade} - {cep}"
                    ).replace(" -  - ", " - ").strip(" |").upper()

                venda_params: Dict[str, Any] = {
                    "ID_DOC": id_doc_erdos,
                    "ID_GUID": id_guid_erdos,
                    "CNPJ_DESTINO": cnpj_destino,
                    "TIPO_PEDIDO_V_T_D": "L",
                    "COD_PEDIDO_ORIGEM": cod_origem_venda,
                    "COD_PARAM_FISCAL": fiscal_venda,
                    "OBS_PEDIDO": obs_venda,
                }
                taxa_frete = float(config.vlr_taxa_frete or 0)
                if taxa_frete > 0:
                    venda_params["VLR_FRETE"] = round(taxa_frete, 2)

                venda_params = _uppercase_payload(venda_params)
                venda_result = await horus_orders.get("InsPedidoVenda", params=venda_params)  # type: ignore[attr-defined]

                if venda_result and isinstance(venda_result, list):
                    if venda_result[0].get("Falha"):
                        errors.append(f"Venda: {venda_result[0].get('Mensagem', 'Erro desconhecido')}")
                    else:
                        cod_ped_venda = str(venda_result[0].get("COD_PED_VENDA") or "").strip() or None
            elif venda_existing_items_count == 0 or not venda_existing_status:
                venda_existing_items_count, venda_existing_status = await _fetch_horus_order_summary(
                    horus_clients=horus_clients,
                    cod_empresa=settings.horus_company,
                    cod_filial=settings.horus_branch,
                    cod_ped_venda=cod_ped_venda,
                    cod_cli=cod_cli_erdos,
                )
                if venda_existing_items_count == 0:
                    try:
                        vd_items_exist = await horus_orders.get_order_items(cod_ped_venda, limit=50)
                        if vd_items_exist and isinstance(vd_items_exist, list) and not vd_items_exist[0].get("Falha"):
                            venda_existing_items_count = len(vd_items_exist)
                    except Exception:
                        pass
                log.info(
                    f"[Dropship] Venda #{cod_ped_venda} reconciliada do checkpoint "
                    f"(itens={venda_existing_items_count}, status={venda_existing_status})"
                )

            if cod_ped_venda:
                # Checkpoint imediato da Venda no banco
                if order.horus_pedido_venda != str(cod_ped_venda):
                    order.horus_pedido_venda = str(cod_ped_venda)
                    db.commit()

                if venda_existing_items_count == 0:
                    for item in itens:
                        isbn = (
                            item.get("sku") or item.get("sku_fornecedor")
                            or item.get("isbn") or item.get("barras_isbn") or ""
                        ).strip().upper()
                        qty = int(item.get("quantidade") or item.get("qty") or 1)
                        if not isbn:
                            continue

                        info = item_info_map.get(isbn, {})
                        vlr_capa = info.get("vlr_capa", 0.0)

                        price_entry = db.query(DropshipPriceTable).filter(
                            DropshipPriceTable.company_id == company_id,
                            DropshipPriceTable.erdos_credential_id == order.erdos_credential_id,
                            DropshipPriceTable.isbn == isbn,
                            DropshipPriceTable.data_validade >= date.today(),
                        ).first()

                        if price_entry and vlr_capa:
                            desc_pct = float(price_entry.desconto or 0)
                            vlr_liquido_venda = round(float(vlr_capa) * (1 - desc_pct / 100), 2)
                            price_to_send: Optional[float] = vlr_liquido_venda
                        else:
                            price_to_send = None

                        try:
                            res_item = await horus_orders.send_order_item(  # type: ignore[attr-defined]
                                id_doc=id_doc_erdos,
                                id_guid=id_guid_erdos,
                                cnpj_destino=cnpj_destino,
                                cod_pedido_origem=cod_origem_venda,
                                isbn=isbn,
                                qty=qty,
                                price=price_to_send,
                            )
                            log.info(f"[Dropship] InsItensPedidoVenda (Venda B2B) resposta p/ ISBN={isbn}: {res_item}")
                            if res_item and isinstance(res_item, list) and len(res_item) > 0:
                                msg_item = res_item[0].get("Mensagem") or res_item[0].get("MENSAGEM") or ""
                                if res_item[0].get("Falha") or (msg_item and msg_item != "REGISTRO ENVIADO COM SUCESSO!"):
                                    errors.append(f"Venda item {isbn}: {msg_item or 'Falha ao inserir item'}")
                        except Exception as e_vd_item:
                            if await _check_horus_item_inserted(
                                horus_orders,
                                cod_ped_venda,
                                isbn,
                                cod_item=info.get("cod_item"),
                            ):
                                log.warning(
                                    f"[Dropship] Timeout/erro em InsItensPedidoVenda Venda #{cod_ped_venda} "
                                    f"(ISBN={isbn}), mas o item já foi gravado no Hórus ({e_vd_item}). Prosseguindo p/ LAP/LFT."
                                )
                            else:
                                raise

                if venda_existing_status not in ("LFT", "LEX", "FAT", "ENT"):
                    # STEP 1: AltStatus → LAP
                    if venda_existing_status in ("", "NOV"):
                        try:
                            alt_venda_params: Dict[str, Any] = {
                                "COD_PED_VENDA": cod_ped_venda,
                                "STA_PEDIDO": "LAP",
                            }
                            if settings.horus_company:
                                alt_venda_params["COD_EMPRESA"] = settings.horus_company
                            if settings.horus_branch:
                                alt_venda_params["COD_FILIAL"] = settings.horus_branch
                            if cod_cli_erdos:
                                alt_venda_params["COD_CLI"] = cod_cli_erdos

                            alt_venda_params = _uppercase_payload(alt_venda_params)
                            res_alt_venda = await horus_clients.get("AltStatus_Pedido", params=alt_venda_params)  # type: ignore[attr-defined]
                            log.info(f"[Dropship] AltStatus_Pedido venda B2B resposta: {res_alt_venda}")
                            if res_alt_venda and isinstance(res_alt_venda, list) and len(res_alt_venda) > 0:
                                item_alt = res_alt_venda[0]
                                if item_alt.get("Falha") or item_alt.get("FALHA") == "S":
                                    msg_alt = item_alt.get("Mensagem") or item_alt.get("MENSAGEM") or str(item_alt)
                                    errors.append(f"Venda AltStatus (LAP): {msg_alt}")
                        except Exception as e_lap:
                            _, status_vd_now = await _fetch_horus_order_summary(
                                horus_clients=horus_clients,
                                cod_empresa=settings.horus_company,
                                cod_filial=settings.horus_branch,
                                cod_ped_venda=cod_ped_venda,
                                cod_cli=cod_cli_erdos,
                            )
                            if status_vd_now in ("LAP", "LFT", "LEX", "FAT", "ENT"):
                                log.warning(
                                    f"[Dropship] AltStatus (LAP) Venda #{cod_ped_venda} teve erro ({e_lap}), "
                                    f"mas já está com status={status_vd_now} no Hórus. Prosseguindo."
                                )
                                venda_existing_status = status_vd_now
                            else:
                                errors.append(f"Venda AltStatus (LAP): {str(e_lap)}")

                    # STEP 2: Pular_expedicao → LFT
                    if venda_existing_status not in ("LFT", "LEX", "FAT", "ENT"):
                        try:
                            cod_local_val = getattr(settings, "horus_stock_local", None)
                            if not cod_local_val or str(cod_local_val).strip() == "":
                                cod_local_val = 0

                            pular_params: Dict[str, Any] = {
                                "COD_PED_VENDA": cod_ped_venda,
                                "COD_LOCAL": cod_local_val,
                            }
                            if settings.horus_company:
                                pular_params["COD_EMPRESA"] = settings.horus_company
                            if settings.horus_branch:
                                pular_params["COD_FILIAL"] = settings.horus_branch
                            if cod_cli_erdos:
                                pular_params["COD_CLI"] = cod_cli_erdos

                            pular_params = _uppercase_payload(pular_params)
                            res_pular = await horus_clients.get("Pular_expedicao", params=pular_params)  # type: ignore[attr-defined]
                            log.info(f"[Dropship] Pular_expedicao venda B2B resposta: {res_pular}")
                            if res_pular and isinstance(res_pular, list) and len(res_pular) > 0:
                                item_p = res_pular[0]
                                if item_p.get("Falha") or item_p.get("FALHA") == "S":
                                    msg_p = item_p.get("Mensagem") or item_p.get("MENSAGEM") or str(item_p)
                                    errors.append(f"Venda Pular_expedicao (LFT): {msg_p}")
                        except Exception as e_pular:
                            _, status_vd_now = await _fetch_horus_order_summary(
                                horus_clients=horus_clients,
                                cod_empresa=settings.horus_company,
                                cod_filial=settings.horus_branch,
                                cod_ped_venda=cod_ped_venda,
                                cod_cli=cod_cli_erdos,
                            )
                            if status_vd_now in ("LFT", "LEX", "FAT", "ENT"):
                                log.warning(
                                    f"[Dropship] Pular_expedicao Venda #{cod_ped_venda} teve erro ({e_pular}), "
                                    f"mas já está com status={status_vd_now} no Hórus. Prosseguindo."
                                )
                            else:
                                errors.append(f"Venda Pular_expedicao (LFT): {str(e_pular)}")

                    # STEP 3 (sem remessa): AltStatus final da Venda
                    if not usar_remessa:
                        target_status_venda = (getattr(config, "horus_status_pedido_venda", None) or "LEX").strip().upper()
                        try:
                            alt_venda_final_params: Dict[str, Any] = {
                                "COD_PED_VENDA": cod_ped_venda,
                                "STA_PEDIDO": target_status_venda,
                            }
                            if settings.horus_company:
                                alt_venda_final_params["COD_EMPRESA"] = settings.horus_company
                            if settings.horus_branch:
                                alt_venda_final_params["COD_FILIAL"] = settings.horus_branch
                            if cod_cli_erdos:
                                alt_venda_final_params["COD_CLI"] = cod_cli_erdos

                            alt_venda_final_params = _uppercase_payload(alt_venda_final_params)
                            res_alt_final = await horus_clients.get("AltStatus_Pedido", params=alt_venda_final_params)  # type: ignore[attr-defined]
                            log.info(f"[Dropship] AltStatus_Pedido venda (sem remessa) {target_status_venda}: {res_alt_final}")
                            if res_alt_final and isinstance(res_alt_final, list) and len(res_alt_final) > 0:
                                item_af = res_alt_final[0]
                                if item_af.get("Falha") or item_af.get("FALHA") == "S":
                                    msg_af = item_af.get("Mensagem") or item_af.get("MENSAGEM") or str(item_af)
                                    errors.append(f"AltStatus Venda ({target_status_venda}): {msg_af}")
                        except Exception as e_alt_final:
                            log.error(f"[Dropship] AltStatus Venda final falhou: {e_alt_final}")
                            errors.append(f"AltStatus Venda ({target_status_venda}): {str(e_alt_final)}")

        except HTTPException:
            raise
        except Exception as e:
            return _fail(500, f"Erro na integração Hórus: {str(e)}", f"Erro na integração Hórus: {str(e)}")
        finally:
            await horus_orders.close()  # type: ignore[attr-defined]
            await horus_clients.close()  # type: ignore[attr-defined]

        # Se usa remessa e não conseguiu gerar os dois, mantém PENDING para permitir retomada segura
        if usar_remessa and cod_ped_remessa and not cod_ped_venda:
            err_summary = " | ".join(errors) if errors else "Remessa criada no Hórus, mas o pedido de Venda não foi gerado."
            return _fail(
                422,
                {"mensagem": f"Remessa #{cod_ped_remessa} gerada, porém Venda falhou. Reenvie para completar apenas a Venda.", "erros": errors or [err_summary]},
                err_summary,
            )

        if cod_ped_remessa or cod_ped_venda:
            _update_send_state(True, 95, "Finalizando e notificando Hub-Erdos...")
            order.status = "SENT_TO_HORUS"
            order.horus_pedido_remessa = cod_ped_remessa
            order.horus_pedido_venda = cod_ped_venda
            order.horus_cod_cli_final = cod_cli_final
            order.sent_to_horus_at = datetime.utcnow()
            order.last_sync_error = " | ".join(errors)[:1000] if errors else None
            order.last_sync_error_at = datetime.utcnow() if errors else None

            current_logs = list(order.logs or [])
            current_logs.append({
                "at": datetime.utcnow().isoformat(),
                "event": "SENT_TO_HORUS",
                "local_status_before": "PENDING",
                "local_status_after": "SENT_TO_HORUS",
                "detail": (
                    f"Remessa #{cod_ped_remessa or '-'} | Venda #{cod_ped_venda or '-'}"
                    + (f" (Alertas: {' | '.join(errors)})" if errors else "")
                ),
            })
            order.logs = current_logs
            db.commit()

            # Notificar Erdos usando o token da credencial do pedido (corrige 404 em multi-token)
            try:
                config_obj = db.query(DropshipConfig).filter(DropshipConfig.id == order.config_id).first()
                if config_obj:
                    erdos_cli = (
                        _build_erdos_client_from_cred(config_obj, cred)
                        if cred else _build_erdos_client(config_obj)
                    )
                    try:
                        await erdos_cli.update_order_status(
                            id_pedido_erdos=order.external_order_id,
                            status="preparando",
                        )
                    finally:
                        await erdos_cli.close()
            except Exception as _erd_err:
                log.warning(f"[Dropship] PATCH preparando no Erdos (não bloqueante) order={order.id}: {_erd_err}")

            _update_send_state(
                False,
                100,
                "Concluído com avisos" if errors else "Enviado ao Hórus com sucesso!",
                state_status="partial" if errors else "ok",
                error=" | ".join(errors)[:1000] if errors else None,
                err_list=errors,
            )

            return {
                "status": "ok" if not errors else "partial",
                "order_id": order.id,
                "horus_pedido_remessa": cod_ped_remessa,
                "horus_pedido_venda": cod_ped_venda,
                "horus_cod_cli_final": cod_cli_final,
                "errors": errors,
            }

        # Nenhum pedido foi gerado no Hórus
        err_summary = " | ".join(errors) if errors else "Nenhum pedido gerado no Hórus."
        return _fail(422, {"mensagem": "Falha ao enviar pedido para o Hórus.", "erros": errors}, err_summary)

    finally:
        try:
            db.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": order_lock_key})
            db.commit()
        except Exception as unlock_err:
            log.warning(f"[Dropship] Falha ao liberar advisory lock order={order.id}: {unlock_err}")


async def do_order_sync_and_send(
    config: DropshipConfig,
    db: Session,
    triggered_by: str = "manual",
    credential_id: Optional[int] = None,
    send_to_horus: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Executa o ciclo completo de pedidos Dropship:
      1) Recebe novos pedidos do Hub-Erdos (todas credenciais ativas ou filtro)
      2) Envia os pedidos PENDING ao Hórus ERP (se habilitado)
      3) Registra log consolidado em dsp_order_sync_log e atualiza order_sync_last_run
    """
    company_id = config.company_id
    lock_key = 9100000 + int(company_id)

    acquired = db.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": lock_key}).scalar()
    if not acquired:
        log.info(f"[OrderSync] company_id={company_id}: execução já em andamento em outro worker, pulando.")
        return {
            "status": "already_running",
            "message": "Sincronização de pedidos já está em execução para esta empresa.",
        }

    run_time = datetime.utcnow()
    should_send = getattr(config, "order_auto_send_horus", True) if send_to_horus is None else bool(send_to_horus)

    # Expurgo automático de logs > 60 dias (e logs vazios > 7 dias)
    try:
        cutoff_60d = run_time - timedelta(days=60)
        cutoff_7d = run_time - timedelta(days=7)
        db.query(DropshipOrderSyncLog).filter(
            DropshipOrderSyncLog.company_id == company_id,
            DropshipOrderSyncLog.executed_at < cutoff_60d,
        ).delete(synchronize_session=False)
        db.query(DropshipOrderSyncLog).filter(
            DropshipOrderSyncLog.company_id == company_id,
            DropshipOrderSyncLog.status == "no_items",
            DropshipOrderSyncLog.executed_at < cutoff_7d,
        ).delete(synchronize_session=False)
        db.commit()
    except Exception as cleanup_err:
        log.warning(f"[OrderSync] Erro ao expurgar logs antigos: {cleanup_err}")
        db.rollback()

    try:
        # ── Etapa 1: Recebimento do Hub-Erdos ────────────────────────────────
        try:
            sync_res = await execute_sync_orders(config, db, credential_id=credential_id)
        except Exception as sync_err:
            err_msg = f"Erro ao receber pedidos do Hub-Erdos: {sync_err}"
            log.error(f"[OrderSync] company_id={company_id} {err_msg}", exc_info=True)
            entry = DropshipOrderSyncLog(
                company_id=company_id,
                erdos_credential_id=credential_id,
                triggered_by=triggered_by,
                status="error",
                credentials_checked=0,
                orders_received=0,
                orders_updated=0,
                orders_sent_horus=0,
                orders_partial_horus=0,
                orders_failed=0,
                error_msg=err_msg,
            )
            db.add(entry)
            db.commit()
            raise

        orders_received = sync_res["synced"]
        orders_updated = sync_res["updated"]
        receive_errors = sync_res["errors"]
        credentials_checked = sync_res["credentials_synced"]
        received_map = {item["order_id"]: item for item in sync_res.get("received_items", [])}

        # ── Etapa 2: Envio automático dos pedidos PENDING para o Hórus ───────
        orders_sent_horus = 0
        orders_partial_horus = 0
        orders_failed = 0
        order_details: List[Dict[str, Any]] = []
        processed_order_ids = set()

        if should_send:
            pending_q = (
                db.query(DropshipOrder)
                .filter(
                    DropshipOrder.company_id == company_id,
                    DropshipOrder.status == "PENDING",
                )
            )
            if credential_id:
                pending_q = pending_q.filter(DropshipOrder.erdos_credential_id == credential_id)

            pending_orders = pending_q.order_by(
                DropshipOrder.released_at.asc().nullslast(),
                DropshipOrder.id.asc(),
            ).all()

            for pending_order in pending_orders:
                processed_order_ids.add(pending_order.id)
                rec_info = received_map.get(pending_order.id)
                cred_label = (
                    pending_order.erdos_credential.label
                    if pending_order.erdos_credential
                    else (rec_info.get("erdos_credential_label") if rec_info else None)
                )

                try:
                    send_res = await execute_send_order_to_horus(
                        order=pending_order,
                        config=config,
                        db=db,
                        raise_http_errors=False,
                    )
                except Exception as exc_send:
                    db.rollback()
                    send_res = {
                        "status": "error",
                        "error": str(exc_send),
                        "errors": [str(exc_send)],
                    }

                st = send_res.get("status")
                if st == "ok":
                    orders_sent_horus += 1
                    horus_status_label = "sent_ok"
                    msg = f"Remessa #{send_res.get('horus_pedido_remessa') or '-'} | Venda #{send_res.get('horus_pedido_venda') or '-'}"
                elif st == "partial":
                    orders_partial_horus += 1
                    horus_status_label = "sent_partial"
                    msg = (
                        f"Remessa #{send_res.get('horus_pedido_remessa') or '-'} | Venda #{send_res.get('horus_pedido_venda') or '-'} "
                        f"· Alertas: {' | '.join(send_res.get('errors') or [])}"
                    )
                else:
                    orders_failed += 1
                    horus_status_label = "error"
                    msg = send_res.get("error") or "Falha ao enviar para o Hórus"

                order_details.append({
                    "order_id": pending_order.id,
                    "external_order_id": pending_order.external_order_id,
                    "external_reference": pending_order.external_reference,
                    "erdos_credential_id": pending_order.erdos_credential_id,
                    "erdos_credential_label": cred_label,
                    "receive_status": rec_info["receive_status"] if rec_info else "existing_pending",
                    "horus_status": horus_status_label,
                    "horus_pedido_remessa": send_res.get("horus_pedido_remessa"),
                    "horus_pedido_venda": send_res.get("horus_pedido_venda"),
                    "message": msg,
                })

        # Inclui pedidos recém-recebidos caso envio automático esteja desativado
        for oid, rec_info in received_map.items():
            if oid not in processed_order_ids:
                order_details.append({
                    "order_id": oid,
                    "external_order_id": rec_info["external_order_id"],
                    "external_reference": rec_info["external_reference"],
                    "erdos_credential_id": rec_info["erdos_credential_id"],
                    "erdos_credential_label": rec_info["erdos_credential_label"],
                    "receive_status": rec_info["receive_status"],
                    "horus_status": "skipped",
                    "horus_pedido_remessa": None,
                    "horus_pedido_venda": None,
                    "message": "Recebido e mantido em Pendente (envio automático ao Hórus desativado).",
                })

        has_activity = bool(
            orders_received or orders_updated or orders_sent_horus or orders_partial_horus or orders_failed or receive_errors
        )

        if not has_activity:
            final_status = "no_items"
        elif (orders_failed > 0 or receive_errors) and (orders_received + orders_sent_horus + orders_partial_horus == 0):
            final_status = "error"
        elif orders_failed > 0 or orders_partial_horus > 0 or receive_errors:
            final_status = "partial"
        else:
            final_status = "ok"

        # Atualiza last_run sempre que não deu erro completo na coleta
        if not (receive_errors and orders_received == 0 and orders_sent_horus == 0):
            config.order_sync_last_run = run_time
            db.commit()

        # Grava log se houve movimentação/erro OU se foi execução manual
        should_log = has_activity or triggered_by == "manual"
        log_id = None
        if should_log:
            err_summary = None
            if receive_errors:
                err_summary = " | ".join(
                    f"[{e.get('credential', '-')}] {e.get('error', '')}" for e in receive_errors
                )
            elif orders_failed > 0 and orders_sent_horus == 0:
                err_summary = f"{orders_failed} pedido(s) falharam ao enviar ao Hórus."

            log_entry = DropshipOrderSyncLog(
                company_id=company_id,
                erdos_credential_id=credential_id,
                triggered_by=triggered_by,
                status=final_status,
                credentials_checked=credentials_checked,
                orders_received=orders_received,
                orders_updated=orders_updated,
                orders_sent_horus=orders_sent_horus,
                orders_partial_horus=orders_partial_horus,
                orders_failed=orders_failed,
                details_payload={
                    "orders": order_details,
                    "by_credential": sync_res.get("by_credential", []),
                    "receive_errors": receive_errors,
                },
                error_msg=err_summary,
            )
            db.add(log_entry)
            db.commit()
            db.refresh(log_entry)
            log_id = log_entry.id

        log.info(
            f"[OrderSync] company_id={company_id} trigger={triggered_by} status={final_status} "
            f"recebidos={orders_received} enviados_horus={orders_sent_horus} "
            f"parciais={orders_partial_horus} falhas={orders_failed}"
        )

        return {
            "status": final_status,
            "log_id": log_id,
            "triggered_by": triggered_by,
            "credentials_checked": credentials_checked,
            "orders_received": orders_received,
            "orders_updated": orders_updated,
            "orders_sent_horus": orders_sent_horus,
            "orders_partial_horus": orders_partial_horus,
            "orders_failed": orders_failed,
            "by_credential": sync_res.get("by_credential", []),
            "receive_errors": receive_errors,
            "orders": order_details,
        }

    finally:
        try:
            db.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": lock_key})
            db.commit()
        except Exception as unlock_err:
            log.warning(f"[OrderSync] Falha ao liberar advisory lock {lock_key}: {unlock_err}")


def run_dropship_orders_sync_job() -> None:
    """
    Função síncrona executada pelo APScheduler a cada 5 min.
    Verifica todos os sellers com Dropship ativo e order_sync_enabled=True
    e dispara recebimento + envio ao Hórus quando order_sync_interval_min for atingido.
    """
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        configs: List[DropshipConfig] = (
            db.query(DropshipConfig)
            .filter(
                DropshipConfig.enabled == True,  # noqa: E712
                DropshipConfig.order_sync_enabled == True,  # noqa: E712
            )
            .all()
        )

        if not configs:
            return

        log.info(f"[OrderSync] Verificando {len(configs)} seller(s) com automação de pedidos ativa.")

        for config in configs:
            interval_min: int = config.order_sync_interval_min or 30
            now = datetime.utcnow()
            last = config.order_sync_last_run

            if last is not None:
                last_naive = last.replace(tzinfo=None) if hasattr(last, "tzinfo") and last.tzinfo else last
                elapsed_min = (now - last_naive).total_seconds() / 60
                if elapsed_min < interval_min:
                    log.debug(
                        f"[OrderSync] company_id={config.company_id} intervalo não atingido "
                        f"({elapsed_min:.1f} / {interval_min} min)"
                    )
                    continue

            log.info(
                f"[OrderSync] Iniciando ciclo automático de pedidos para company_id={config.company_id} "
                f"(interval={interval_min} min)"
            )
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                try:
                    loop.run_until_complete(
                        do_order_sync_and_send(
                            config=config,
                            db=db,
                            triggered_by="scheduler",
                            send_to_horus=config.order_auto_send_horus,
                        )
                    )
                finally:
                    loop.close()
            except Exception as err:
                log.error(
                    f"[OrderSync] Falha no job automático company_id={config.company_id}: {err}",
                    exc_info=True,
                )
    finally:
        db.close()
