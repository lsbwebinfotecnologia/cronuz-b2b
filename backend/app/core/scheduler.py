from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload
from app.db.session import SessionLocal

from app.models.order import Order
from app.models.company_settings import CompanySettings
from app.models.company import Company
from app.models.customer import Customer

import asyncio
import json
import logging
import os
from app.tasks.nfse_worker import process_nfse_queue_jobs
from app.jobs.bookinfo_purchase_job import run_bookinfo_purchase_job
from app.jobs.dropship_stock_job import run_dropship_stock_sync_job
from app.jobs.dropship_orders_job import run_dropship_orders_sync_job
from app.integrators.horus_sql_client import cleanup_expired_pool_connections

logger = logging.getLogger("background_jobs")
logger.setLevel(logging.INFO)

# Create a file handler for jobs logging
log_file = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "jobs.log")
fh = logging.FileHandler(log_file)
fh.setLevel(logging.INFO)

formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
fh.setFormatter(formatter)
logger.addHandler(fh)

# Temporary: For later refactoring to share HTTP client
import httpx

def get_db_session():
    return SessionLocal()

def run_async(coro):
    """Utility to run async functions synchronously in APScheduler threads"""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)

# -----------------
# JOB 3: Sincronização de Status (Horus -> Cronuz)
# -----------------
def sync_horus_order_status():
    """
    Job 3: Busca pedidos no Cronuz que foram enviados para o Horus (SENT_TO_HORUS / DISPATCH),
    consulta a API do Horus, e se o status for FATURADO (FAT), atualiza a NFe no Cronuz.
    """
    logger.info("Executando Job 3: Sincronização Horus -> Cronuz...")
    db = get_db_session()
    try:
        from app.integrators.horus_orders import HorusOrders
        from app.models.integrator import Integrator

        # 1. Busca quais empresas têm a integração e sincronização automática Bookinfo ATIVAS
        active_settings = db.query(CompanySettings).filter(
            CompanySettings.horus_enabled == True,
            CompanySettings.bookinfo_sync_enabled == True
        ).all()

        if not active_settings:
            return

        active_company_ids = [s.company_id for s in active_settings]
        
        # Valida que também possui o integrador Bookinfo ativo
        valid_integrators = db.query(Integrator).filter(
            Integrator.platform == "BOOKINFO",
            Integrator.active == True,
            Integrator.company_id.in_(active_company_ids)
        ).all()
        enabled_company_ids = {i.company_id for i in valid_integrators}

        if not enabled_company_ids:
            return

        # 2. Filtra apenas pedidos recentes (últimos 7 dias) das empresas autorizadas, com código Hórus preenchido e não cancelados
        from datetime import timedelta, datetime, timezone
        cutoff_date = datetime.now(timezone.utc) - timedelta(days=7)

        orders = db.query(Order).options(
            joinedload(Order.customer),
            joinedload(Order.company)
        ).filter(
            Order.company_id.in_(enabled_company_ids),
            Order.company_id != 8, # Segurança: Nunca executar varredura automática em massa no Horus da WMF Editora
            Order.origin == "bookinfo",
            Order.invoice_xml.is_(None),
            Order.status != "CANCELLED",
            Order.horus_pedido_venda.isnot(None),
            func.trim(Order.horus_pedido_venda) != "",
            Order.created_at >= cutoff_date
        ).limit(20).all()

        if not orders:
            return

        settings_cache = {s.company_id: s for s in active_settings}
        failed_companies = set()

        for order in orders:
            if order.company_id in failed_companies:
                continue

            settings = settings_cache.get(order.company_id)
            if not settings or not settings.horus_enabled:
                continue

            customer = order.customer
            company = order.company

            comp_name = company.name if company else f"#{order.company_id}"
            logger.info(f"[Job 3] [Empresa {order.company_id} - {comp_name}] Consultando status Horus do pedido #{order.id} (ERP: {order.horus_pedido_venda})...")

            async def _fetch_horus_status():
                horus_client = HorusOrders(db, order.company_id)
                horus_data = await horus_client.get_order(
                    id_doc=customer.document if customer else None,
                    id_guid=customer.id_guid if customer else None,
                    cnpj_destino=company.document if company else None,
                    cod_pedido_origem=None if order.origin == "bookinfo" else (order.customer_order_ref if order.customer_order_ref else order.id),
                    cod_ped_venda=str(order.horus_pedido_venda).strip() if order.horus_pedido_venda else None,
                    ignore_customer_context=(order.origin == "bookinfo")
                )
                await horus_client.close()
                return horus_data

            try:
                raw_horus_data = run_async(_fetch_horus_status())
            except Exception as e:
                # Se a API da empresa cair (502, timeout, etc.), adiciona ao failed_companies para não bombardear nos outros pedidos deste ciclo
                logger.warning(f"[Job 3] [Empresa {order.company_id} - {comp_name}] Falha na API ao consultar pedido {order.id}: {e}. Interrompendo ciclo para esta empresa.")
                failed_companies.add(order.company_id)
                continue
                
            horus_order = None
            if raw_horus_data and isinstance(raw_horus_data, dict) and not raw_horus_data.get("Falha"):
                horus_order = raw_horus_data
            elif raw_horus_data and isinstance(raw_horus_data, list) and len(raw_horus_data) > 0 and not raw_horus_data[0].get("Falha"):
                horus_order = raw_horus_data[0]

            if horus_order:
                status_venda = horus_order.get("STATUS_PEDIDO_VENDA", "")
                if status_venda == "FAT":
                    nf = horus_order.get("NOTA_FISCAL")
                    if nf and isinstance(nf, dict):
                        xml_base64 = nf.get("XML_Base64")
                        nro_nf = nf.get("NRO_NOTA_FISCAL")
                        chave_nfe = nf.get("CHAVE_ACESSO_NFE")
                        
                        if xml_base64 and order.invoice_xml != xml_base64:
                            order.invoice_xml = xml_base64
                            order.invoice_number = nro_nf
                            order.invoice_key = chave_nfe
                            order.status = "INVOICED"
                            logger.info(f"[Job 3] [Empresa {order.company_id} - {comp_name}] Pedido {order.id} marcado como FATURADO com NF {nro_nf}")
                            db.commit()

    except Exception as e:
        logger.error(f"Erro geral no Job 3: {str(e)}")
    finally:
        db.close()


# -----------------
# JOB 4: Devolutiva Final (Cronuz -> Bookinfo)
# -----------------
def send_nfe_to_bookinfo():
    """
    Job 4: Pega os pedidos INVOICED no Cronuz (origin=bookinfo) que ainda não tiveram a NF
    enviada de volta para a Bookinfo, e dispara a requisição.
    """
    logger.info("Executando Job 4: Devolutiva de NF para Bookinfo...")
    db = get_db_session()
    try:
        from app.models.integrator import Integrator
        
        # Filtra os pedidos originários da bookinfo, já faturados, que não tiveram NF enviada
        orders = db.query(Order).filter(
            Order.origin == "bookinfo",
            Order.invoice_xml.isnot(None),
            Order.bookinfo_nfe_sent == False
        ).limit(50).all()

        integrator_cache = {}

        for order in orders:
            # Buscar configs da bookinfo via Integrator com cache por seller
            if order.company_id not in integrator_cache:
                integrator_cache[order.company_id] = db.query(Integrator).filter(
                    Integrator.company_id == order.company_id,
                    Integrator.platform == "BOOKINFO",
                    Integrator.active == True
                ).first()
            
            config = integrator_cache[order.company_id]
            
            if not config or not config.credentials:
                continue
                
            try:
                creds = json.loads(config.credentials) if isinstance(config.credentials, str) else config.credentials
            except Exception:
                continue
                
            env = creds.get("Ambiente", "PROD")
            token = creds.get("Token", "")
            if not token:
                continue
                
            base_url = "https://bookhub-api.bookinfo.com.br" if env == "PROD" else "https://bookhub-api-hml.bookinfo.com.br"
            bookinfo_pedido_id = order.tracking_code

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
                response = httpx.post(endpoint, headers=headers, json=payload, timeout=20.0, verify=False)
                if response.status_code in [200, 201, 204]:
                    order.bookinfo_nfe_sent = True
                    logger.info(f"[JOB 4] NFe enviada com sucesso para Bookinfo. ID Cronuz: {order.id}")
                    db.commit()
                else:
                    logger.error(f"[JOB 4] Falha ao enviar NFe para Bookinfo. Pedido {order.id}. Status: {response.status_code} - {response.text}")
            except Exception as e:
                logger.error(f"Erro ao disparar HTTP POST para Bookinfo: {str(e)}")

    except Exception as e:
        logger.error(f"Erro geral no Job 4: {str(e)}")
    finally:
        db.close()


# -----------------
# JOB CLEANUP: Limpeza de logs antigos (> 30 dias)
# -----------------
def cleanup_old_purchase_logs():
    """
    Deleta registros de spl_purchase_job_log com mais de 30 dias.
    Roda 1x por dia às 03:00 (horário de Brasília).
    """
    from app.models.bookinfo_purchase_log import BookinfoPurchaseJobLog
    from datetime import timedelta
    db = get_db_session()
    try:
        cutoff = __import__("datetime").datetime.utcnow() - timedelta(days=30)
        deleted = db.query(BookinfoPurchaseJobLog).filter(
            BookinfoPurchaseJobLog.run_at < cutoff
        ).delete(synchronize_session=False)
        db.commit()
        logger.info(f"[Cleanup] Logs antigos de compras removidos: {deleted} registros.")
    except Exception as e:
        logger.error(f"[Cleanup] Erro ao limpar logs antigos: {e}")
        db.rollback()
    finally:
        db.close()


def cleanup_old_logistics_logs():
    """
    Deleta registros de logistics_order_logs com mais de 30 dias.
    Roda 1x por dia às 03:30 (horário de Brasília).
    """
    from app.models.logistics_order_log import LogisticsOrderLog
    from datetime import timedelta
    db = get_db_session()
    try:
        cutoff = __import__("datetime").datetime.utcnow() - timedelta(days=30)
        deleted = db.query(LogisticsOrderLog).filter(
            LogisticsOrderLog.created_at < cutoff
        ).delete(synchronize_session=False)
        db.commit()
        logger.info(f"[Cleanup] Logs antigos de logística removidos: {deleted} registros.")
    except Exception as e:
        logger.error(f"[Cleanup] Erro ao limpar logs antigos de logística: {e}")
        db.rollback()
    finally:
        db.close()


# -----------------
# Schedulers init
# -----------------
scheduler = BackgroundScheduler(timezone="America/Sao_Paulo")

def start_scheduler():
    # NOTA: Rotinas automáticas de varredura de status em massa no Horus (job_sync_horus)
    # e devolutiva cega de NF (job_send_nfe_bookinfo) foram desativadas para evitar sobrecarga
    # e erro 502/travamento na API do ERP dos sellers (ex: WMF Editora).
    
    # NFSe Queue every 5 minutes
    scheduler.add_job(process_nfse_queue_jobs, IntervalTrigger(minutes=5), id="job_nfse_queue")

    # Pedidos de Compra Bookinfo — busca no Horus, envia, sincroniza retornos (a cada 5 min para checar intervalos por seller)
    scheduler.add_job(
        run_bookinfo_purchase_job,
        IntervalTrigger(minutes=5),
        id="job_bookinfo_purchase",
        max_instances=1,        # garante que uma execucao nao se sobreponha a anterior
        coalesce=True,          # se atrasar, roda apenas uma vez ao retomar
        misfire_grace_time=300, # tolera ate 5 minutos de atraso
    )

    # Sincronização automática de estoque Dropship: Hórus → Hub-Erdos
    # Roda a cada 5 min para verificar intervalo de cada seller (stock_sync_interval_min).
    # Só envia se (now - stock_sync_last_run) >= stock_sync_interval_min.
    scheduler.add_job(
        run_dropship_stock_sync_job,
        IntervalTrigger(minutes=5),
        id="job_sync_dropship_stock",
        max_instances=1,        # evita execuções sobrepostas
        coalesce=True,          # se atrasou, roda só uma vez
        misfire_grace_time=300, # tolera até 5 min de atraso
    )

    # Sincronização automática de pedidos Dropship: Hub-Erdos → Cronuz → Hórus ERP
    # Roda a cada 5 min para verificar intervalo de cada seller (order_sync_interval_min, padrão 30 min).
    scheduler.add_job(
        run_dropship_orders_sync_job,
        IntervalTrigger(minutes=5),
        id="job_sync_dropship_orders",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )

    # Limpeza diária de logs de compras com mais de 30 dias (todo dia às 03:00)
    from apscheduler.triggers.cron import CronTrigger
    scheduler.add_job(
        cleanup_old_purchase_logs,
        CronTrigger(hour=3, minute=0, timezone="America/Sao_Paulo"),
        id="job_cleanup_purchase_logs",
        max_instances=1,
        coalesce=True,
    )

    # Limpeza diária de logs de logística com mais de 30 dias (todo dia às 03:30)
    scheduler.add_job(
        cleanup_old_logistics_logs,
        CronTrigger(hour=3, minute=30, timezone="America/Sao_Paulo"),
        id="job_cleanup_logistics_logs",
        max_instances=1,
        coalesce=True,
    )

    # Limpeza de conexoes SQL expiradas do pool Horus SQL Direct (a cada 15 min)
    scheduler.add_job(
        cleanup_expired_pool_connections,
        IntervalTrigger(minutes=15),
        id="job_cleanup_horus_sql_pool",
        max_instances=1,
        coalesce=True,
    )

    # Envio automático de pedidos LEX para Logística WMS (a cada 15 min por padrão)
    from app.jobs.logistics_send_job import run_logistics_auto_send_job
    scheduler.add_job(
        run_logistics_auto_send_job,
        IntervalTrigger(minutes=15),
        id="job_logistics_auto_send",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )

    # Conferência automática WMS e liberação LFT (a cada 15 min por padrão)
    from app.jobs.logistics_check_job import run_logistics_check_job
    scheduler.add_job(
        run_logistics_check_job,
        IntervalTrigger(minutes=15),
        id="job_logistics_auto_check",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )

    # Envio automático de notas fiscais para Logística WMS (a cada 15 min por padrão)
    from app.jobs.logistics_invoice_job import run_logistics_invoice_job
    scheduler.add_job(
        run_logistics_invoice_job,
        IntervalTrigger(minutes=15),
        id="job_logistics_auto_invoice",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )

    # Hub de Pagamentos — conciliação de reserva das cobranças (fallback do webhook), a cada 30 min
    from app.jobs.payments_sync_job import run_payments_sync_job
    scheduler.add_job(
        run_payments_sync_job,
        IntervalTrigger(minutes=30),
        id="job_payments_sync",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
    )

    # Sincronização dinâmica e automática de SSL para Portais de Autores ativos (a cada 6 horas)
    try:
        from app.core.ssl_authors import sync_all_active_author_portals
        scheduler.add_job(
            sync_all_active_author_portals,
            IntervalTrigger(hours=6),
            id="job_sync_authors_ssl",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=600,
        )
    except Exception as _e_job_ssl:
        logger.warning(f"Falha ao registrar job de SSL para autores: {_e_job_ssl}")

    # Sincronização incremental leve de Estoque Horus (Produtos / Loja B2C) a cada 5 minutos
    try:
        from app.api.b2c_storefront import run_b2c_horus_stock_sync_job
        scheduler.add_job(
            run_b2c_horus_stock_sync_job,
            IntervalTrigger(minutes=5),
            id="job_b2c_horus_stock_sync",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )
    except Exception as _e_job_b2c_stock:
        logger.warning(f"Falha ao registrar job de estoque B2C Horus: {_e_job_b2c_stock}")

    # Sincronização Delta de Estoque Horus/Cronuz -> Mercado Livre (a cada 15 minutos)
    try:
        from app.api.mercadolivre import run_mercadolivre_stock_sync_job
        scheduler.add_job(
            run_mercadolivre_stock_sync_job,
            IntervalTrigger(minutes=15),
            id="job_mercadolivre_stock_sync",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )
    except Exception as _e_job_meli:
        logger.warning(f"Falha ao registrar job do Mercado Livre: {_e_job_meli}")

    # Sincronização Delta de Estoque/Preço + Fila -> Estante Virtual (a cada 15 minutos)
    try:
        from app.api.estantevirtual import run_estantevirtual_stock_sync_job
        scheduler.add_job(
            run_estantevirtual_stock_sync_job,
            IntervalTrigger(minutes=15),
            id="job_estantevirtual_stock_sync",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )
    except Exception as _e_job_ev:
        logger.warning(f"Falha ao registrar job da Estante Virtual: {_e_job_ev}")

    # Fila Segura de Disparo WhatsApp Anti-Bloqueio do Módulo Gerenciamento de Eventos (a cada 20s)
    try:
        from app.jobs.event_dispatch_job import run_event_whatsapp_dispatch_job
        scheduler.add_job(
            run_event_whatsapp_dispatch_job,
            IntervalTrigger(seconds=20),
            id="job_event_whatsapp_dispatch",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )
    except Exception as _e_job_evm:
        logger.warning(f"Falha ao registrar job de disparo de Eventos: {_e_job_evm}")

    scheduler.start()
    logger.info("Cronuz BG Scheduler Started - Jobs: NFSe Queue, Bookinfo Purchase Orders, Dropship Stock Sync, Log Cleanup, Horus SQL Pool Cleanup, Logistics Auto Send, Logistics Auto Check, Logistics Auto Invoice, Authors SSL Sync, B2C Horus Stock Sync")
