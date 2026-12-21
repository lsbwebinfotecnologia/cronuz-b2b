from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload
from typing import List, Optional
from pydantic import BaseModel
from datetime import datetime

from app.db.session import get_db
from app.models.user import User
from app.core.dependencies import get_current_user
from app.models.order import Order
from app.schemas.order import OrderResponse, PDVOrderCreate

router = APIRouter(tags=["orders"])

async def send_order_to_horus(
    order: Order,
    db: Session,
    use_order_discount: bool = False,
    supervisor_authorized_by: Optional[str] = None,
    prefetched_bookinfo_data: Optional[dict] = None,
) -> dict:
    from decimal import Decimal, ROUND_HALF_UP
    from app.models.company_settings import CompanySettings
    from app.models.company import Company
    from app.models.customer import Customer
    from app.models.order import OrderItem
    from app.models.order_log import OrderLog
    from app.models.product import Product
    from app.integrators.horus_orders import HorusOrders

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == order.company_id).first()
    if not settings or not settings.horus_enabled or getattr(settings, "horus_api_mode", "B2B") != "B2B":
        return {
            "success": False,
            "is_horus": False,
            "reason": "not_horus_company",
            "detail": "Empresa não possui integração Hórus B2B ativa. Pedido mantido no Cronuz."
        }

    customer = db.query(Customer).filter(Customer.id == order.customer_id).first()
    if not customer or not customer.id_guid:
        return {
            "success": False,
            "is_horus": False,
            "reason": "cronuz_customer",
            "detail": "Cliente não possui cadastro no Hórus (ID_GUID ausente). Pedido mantido no Cronuz."
        }

    company = db.query(Company).filter(Company.id == order.company_id).first()
    if not company or not company.document:
        return {
            "success": False,
            "is_horus": True,
            "reason": "company_missing_doc",
            "detail": "CNPJ da empresa não configurado para envio ao Hórus."
        }

    # Se já foi integrado previamente, não reenvia cabeçalho
    if order.horus_pedido_venda:
        return {
            "success": True,
            "is_horus": True,
            "horus_id": order.horus_pedido_venda,
            "detail": f"Pedido já integrado ao Hórus (#{order.horus_pedido_venda})."
        }

    horus_client = HorusOrders(db, order.company_id)
    try:
        # Se tiver número do cliente / REF (ex: Bookinfo Ref), envia ele como cod_pedido_origem; senão, envia o id do Cronuz
        cod_origem = str(order.customer_order_ref or order.partner_reference or order.id).strip()

        if order.origin == "bookinfo":
            detail_order = ""
            detail_invoice = ""
            bk_data = prefetched_bookinfo_data if isinstance(prefetched_bookinfo_data, dict) else None
            if bk_data is None and order.external_id and not order.customer_order_ref:
                try:
                    from app.api.bookinfo_hub import get_bookinfo_client
                    async with get_bookinfo_client(order.company_id, db) as bk_client:
                        resp = await bk_client.get(f"/pedido/{order.external_id}", timeout=6.0)
                        if resp.status_code == 200:
                            bk_data = resp.json()
                except Exception as _e:
                    print(f"[send_order_to_horus] Aviso ao obter detalhes adicionais Bookinfo: {_e}")
            if isinstance(bk_data, dict):
                detail_order = str(bk_data.get("observacao") or "").strip()
                detail_invoice = str(bk_data.get("obsNotaFiscal") or "").strip()
                ref_cliente = str(
                    bk_data.get("pedidoCliente") or
                    bk_data.get("numero") or
                    bk_data.get("idReference") or
                    bk_data.get("referencia") or
                    ""
                ).strip()
                if ref_cliente and not order.customer_order_ref:
                    order.customer_order_ref = ref_cliente
                    cod_origem = ref_cliente

            # Monta OBS_PEDIDO no padrão: detailOrder | detailInvoice | idOrderPartner | pedido cliente:idOrderClient
            obs_parts = []
            if detail_order:
                obs_parts.append(detail_order)
            if detail_invoice:
                obs_parts.append(detail_invoice)
            obs_parts.append(str(order.external_id or order.id))
            obs_parts.append(f"pedido cliente:{cod_origem}")
            obs_texto = " | ".join(obs_parts)
        elif order.origin == "intake_desk":
            obs_parts = [f"MESA PEDIDOS #{order.id}"]
            if order.customer_order_ref:
                obs_parts.append(f"pedido cliente:{order.customer_order_ref}")
            if order.partner_reference:
                obs_parts.append(f"canal:{order.partner_reference}")
            try:
                note_msgs = [i.message.strip() for i in (order.interactions or []) if i.user_type == "ORDER_NOTE" and i.message]
                if note_msgs:
                    obs_parts.append(" - ".join(note_msgs))
            except Exception:
                pass
            obs_texto = " | ".join(obs_parts)
        else:
            obs_texto = f"PDV VENDA {order.id}"

        # Pré-carrega itens e produtos em lote (evita N+1 queries) + pré-validação estrita de VLR_LIQUIDO ANTES de criar cabeçalho no Hórus
        items = db.query(OrderItem).filter(OrderItem.order_id == order.id).all()
        product_ids = [it.product_id for it in items if it.product_id]
        products_by_id = {}
        if product_ids:
            for p in db.query(Product).filter(Product.id.in_(product_ids)).all():
                products_by_id[p.id] = p

        is_bookinfo_post_conference = (
            order.origin == "bookinfo"
            and getattr(settings, "bookinfo_analysis_timing", "BEFORE_CONFERENCE") == "AFTER_CONFERENCE"
        )
        cut_situations = [
            "sem_estoque",
            "esgotado",
            "fora_catalogo",
            "item_nao_comercializado",
            "item_rejeitado",
            "sem_cadastro_erp",
            "bloqueado_consignacao",
        ]

        prepared_items = []
        items_skipped_policy = 0
        missing_price_isbns = []

        for it in items:
            if is_bookinfo_post_conference:
                qty_to_send = it.quantity_requested if (it.quantity_requested and it.quantity_requested > 0) else (it.quantity or 0)
                if not qty_to_send or qty_to_send <= 0:
                    items_skipped_policy += 1
                    continue
            else:
                if not it.quantity or it.quantity <= 0:
                    items_skipped_policy += 1
                    continue
                if it.partner_situation and it.partner_situation.lower() in cut_situations:
                    items_skipped_policy += 1
                    continue
                qty_to_send = it.quantity

            isbn_or_sku = it.ean_isbn or it.sku
            if not isbn_or_sku and it.product_id and it.product_id in products_by_id:
                prod = products_by_id[it.product_id]
                isbn_or_sku = prod.ean_gtin or prod.sku

            if not isbn_or_sku:
                items_skipped_policy += 1
                continue

            # Cálculo auditável de VLR_LIQUIDO
            gross_dec = Decimal(str(it.price_gross or 0))
            disc_dec = Decimal(str(it.partner_discount or 0))
            if order.origin == "bookinfo" and not use_order_discount:
                item_price = None
            elif order.origin == "bookinfo" and use_order_discount:
                if gross_dec > 0:
                    net_dec = (gross_dec * (Decimal("1") - (disc_dec / Decimal("100")))).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    item_price = float(net_dec)
                elif it.unit_price and float(it.unit_price) > 0:
                    net_dec = Decimal(str(it.unit_price)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    item_price = float(net_dec)
                else:
                    item_price = None

                if item_price is None or item_price <= 0:
                    missing_price_isbns.append(str(isbn_or_sku))
                    continue
            else:
                item_price = it.unit_price
                if (not item_price or item_price <= 0) and gross_dec > 0:
                    net_dec = (gross_dec * (Decimal("1") - (disc_dec / Decimal("100")))).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    item_price = float(net_dec)
                if item_price is not None and item_price <= 0:
                    item_price = None

            prepared_items.append({
                "item": it,
                "isbn_or_sku": isbn_or_sku,
                "qty_to_send": int(qty_to_send),
                "item_price": item_price,
                "price_gross": float(gross_dec),
                "discount_pct": float(disc_dec),
            })

        # Segurança estrita: quando o operador exigiu enviar com desconto do pedido (VLR_LIQUIDO),
        # NUNCA permitir que itens elegíveis entrem sem preço líquido (o que faria o Hórus aplicar a regra errada!)
        if order.origin == "bookinfo" and use_order_discount and missing_price_isbns:
            sample_missing = ", ".join(missing_price_isbns[:5])
            extra_cnt = f" (+{len(missing_price_isbns) - 5} outro(s))" if len(missing_price_isbns) > 5 else ""
            return {
                "success": False,
                "is_horus": True,
                "reason": "missing_net_price",
                "detail": (
                    f"Envio com desconto do pedido bloqueado por segurança: {len(missing_price_isbns)} item(ns) "
                    f"estão sem preço capa/unitário para calcular o VLR_LIQUIDO ({sample_missing}{extra_cnt}). "
                    f"Execute 'Analisar Itens do Pedido' primeiro para buscar os preços de capa no Hórus."
                ),
            }

        if not prepared_items:
            return {
                "success": False,
                "is_horus": True,
                "reason": "no_active_items",
                "detail": "Nenhum item elegível para envio ao ERP Hórus.",
            }

        order_res = await horus_client.send_order(
            id_doc=customer.document,
            id_guid=customer.id_guid,
            cnpj_destino=company.document,
            cod_pedido_origem=cod_origem,
            type_order=order.type_order or "V",
            obs=obs_texto
        )

        if not order_res or order_res.get("error"):
            raw_err = order_res.get("msg") if order_res else "Resposta sem dados do Hórus"
            clean_horus_msg = raw_err.split(" [Enviado:")[0].strip() if isinstance(raw_err, str) else str(raw_err)
            log_err = OrderLog(order_id=order.id, old_status=order.status, new_status=order.status, note=f"Hórus recusou envio: {clean_horus_msg}")
            db.add(log_err)
            db.commit()
            return {
                "success": False,
                "is_horus": True,
                "reason": "horus_rejected",
                "detail": clean_horus_msg,
                "horus_raw_detail": raw_err,
                "horus_response": order_res.get("response") if isinstance(order_res, dict) else None
            }

        horus_ped_venda = order_res.get("COD_PED_VENDA")
        if not horus_ped_venda:
            err_msg = "Hórus não retornou o número do pedido (COD_PED_VENDA)."
            log_err = OrderLog(order_id=order.id, old_status=order.status, new_status=order.status, note=err_msg)
            db.add(log_err)
            db.commit()
            return {
                "success": False,
                "is_horus": True,
                "reason": "no_horus_id",
                "detail": err_msg
            }

        # CHECKPOINT IMEDIATO: salva horus_pedido_venda antes do loop de itens para impedir duplicação se houver lentidão/timeout
        order.horus_pedido_venda = str(horus_ped_venda).strip()
        db.commit()

        # Envia os itens
        items_sent = 0
        items_rejected_horus = []
        sent_items_audit = []
        total_net_sent = Decimal("0.00")

        for prep in prepared_items:
            it = prep["item"]
            isbn_or_sku = prep["isbn_or_sku"]
            qty_to_send = prep["qty_to_send"]
            item_price = prep["item_price"]

            try:
                res_item = await horus_client.send_order_item(
                    id_doc=customer.document,
                    id_guid=customer.id_guid,
                    cnpj_destino=company.document,
                    cod_pedido_origem=cod_origem,
                    isbn=isbn_or_sku,
                    qty=qty_to_send,
                    price=item_price
                )
                if res_item and isinstance(res_item, list) and len(res_item) > 0 and res_item[0].get("Falha"):
                    rej_msg = str(res_item[0].get("Mensagem") or "Item rejeitado pela API do Hórus").strip()
                    print(f"[send_order_to_horus] Aviso item {isbn_or_sku} rejeitado pelo Hórus: {rej_msg}")
                    items_rejected_horus.append({
                        "isbn": isbn_or_sku,
                        "title": it.name or "",
                        "qty": qty_to_send,
                        "horus_message": rej_msg
                    })
                    continue

                if use_order_discount and item_price is not None:
                    it.unit_price = float(item_price)
                    it.total_price = round(float(item_price) * qty_to_send, 2)
                    total_net_sent += Decimal(str(item_price)) * Decimal(str(qty_to_send))

                sent_items_audit.append({
                    "isbn": isbn_or_sku,
                    "title": it.name or "",
                    "qty": qty_to_send,
                    "price_gross": prep["price_gross"],
                    "discount_pct": prep["discount_pct"],
                    "vlr_liquido_enviado": item_price,
                })
                items_sent += 1
            except Exception as item_err:
                print(f"[send_order_to_horus] Exceção ao enviar item {isbn_or_sku} ao Hórus: {item_err}")
                items_rejected_horus.append({
                    "isbn": isbn_or_sku,
                    "title": it.name or "",
                    "qty": qty_to_send,
                    "horus_message": str(item_err)
                })
                if not is_bookinfo_post_conference and order.origin != "intake_desk":
                    raise

        if items_sent == 0:
            rej_summary = ""
            if items_rejected_horus:
                rej_summary = f" Último retorno do Hórus: {items_rejected_horus[0]['isbn']} — {items_rejected_horus[0]['horus_message']}"
            return {
                "success": False,
                "is_horus": True,
                "reason": "no_active_items",
                "horus_id": str(horus_ped_venda).strip(),
                "items_sent": 0,
                "items_skipped_policy": items_skipped_policy,
                "items_rejected_horus": items_rejected_horus,
                "detail": f"Nenhum item pôde ser inserido no pedido #{horus_ped_venda} do ERP Hórus.{rej_summary}"
            }

        # Atualiza status do pedido no Horus
        alt_status_msg = ""
        try:
            alt_res = await horus_client.alt_status_pedido(
                id_doc=customer.document,
                id_guid=customer.id_guid,
                cnpj_destino=company.document,
                cod_pedido_origem=cod_origem
            )
            if isinstance(alt_res, list) and len(alt_res) > 0 and isinstance(alt_res[0], dict):
                alt_status_msg = str(alt_res[0].get("Mensagem") or alt_res[0].get("STATUS_PEDIDO_VENDA") or "").strip()
        except Exception as e:
            print(f"Aviso ao chamar AltStatus_Pedido: {e}")
            alt_status_msg = f"Aviso AltStatus_Pedido: {e}"

        old_status = order.status
        order.horus_pedido_venda = str(horus_ped_venda).strip()
        if order.origin == "bookinfo":
            new_status = "SENT_TO_HORUS" if (is_bookinfo_post_conference and not order.validated_items_partner) else "PROCESSADO"
        else:
            new_status = "SENT_TO_HORUS"
        order.status = new_status
        if use_order_discount and total_net_sent > 0:
            order.subtotal = float(total_net_sent.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            order.total = order.subtotal

        rej_note = f", {len(items_rejected_horus)} rejeitado(s) pelo Hórus" if items_rejected_horus else ""
        override_note = (
            f" | EXCEÇÃO COMERCIAL (VLR_LIQUIDO c/ desconto do pedido autorizado por Supervisor Comercial"
            f"{f' — operador: {supervisor_authorized_by}' if supervisor_authorized_by else ''}"
            f" — total líquido enviado: R$ {total_net_sent:.2f})"
            if use_order_discount
            else ""
        )
        log_horus = OrderLog(
            order_id=order.id,
            old_status=old_status,
            new_status=new_status,
            note=f"Integrado ao Hórus: #{horus_ped_venda} ({items_sent} itens enviados, {items_skipped_policy} cortados pela política{rej_note}){override_note}"
        )
        db.add(log_horus)
        db.commit()

        return {
            "success": True,
            "is_horus": True,
            "horus_id": order.horus_pedido_venda,
            "items_sent": items_sent,
            "used_order_discount": bool(use_order_discount),
            "total_net_sent": float(total_net_sent.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if use_order_discount else None,
            "sent_items_audit": sent_items_audit,
            "items_skipped_policy": items_skipped_policy,
            "items_rejected_horus": items_rejected_horus,
            "alt_status_message": alt_status_msg,
            "detail": f"Pedido integrado ao Hórus ERP com sucesso (#{horus_ped_venda}). {items_sent} item(ns) aceito(s)."
        }
    except Exception as e:
        err_msg = str(e)
        print(f"Erro ao integrar pedido {order.id} ao Hórus: {err_msg}")
        log_err = OrderLog(order_id=order.id, old_status=order.status, new_status=order.status, note=f"Exceção integração Hórus: {err_msg}")
        db.add(log_err)
        db.commit()
        return {
            "success": False,
            "is_horus": True,
            "reason": "exception",
            "detail": err_msg
        }
    finally:
        await horus_client.close()


@router.post("/orders", response_model=dict)
async def create_pdv_order(
    payload: PDVOrderCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.company_settings import CompanySettings
    from app.models.company import Company
    from app.models.customer import Customer
    from app.models.product import Product
    from app.models.order import OrderItem
    from app.models.order_log import OrderLog
    
    if current_user.type not in ["MASTER", "SELLER", "AGENT"]:
        raise HTTPException(status_code=403, detail="Acesso não autorizado")

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    customer_query = db.query(Customer).filter(Customer.id == payload.customer_id)
    if current_user.type != "MASTER":
        customer_query = customer_query.filter(Customer.company_id == current_user.company_id)
    customer = customer_query.first()
    
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente não encontrado ou não pertence a esta empresa")
        
    if customer.crm_status == 'BLOCKED':
        raise HTTPException(status_code=403, detail="Cliente encontra-se pendente/bloqueado em nosso CRM. Criação de pedido negada.")

    # Local Order Creation or Draft Finalization
    order = None
    if payload.order_id:
        order = db.query(Order).filter(
            Order.id == payload.order_id,
            Order.company_id == current_user.company_id
        ).first()
        if not order:
            raise HTTPException(status_code=404, detail="Rascunho do pedido não encontrado")
        
        # Clear existing items for this order to rebuild them
        db.query(OrderItem).filter(OrderItem.order_id == order.id).delete()
        
        # Clean up any existing financial records for this order to avoid duplicates/residues
        from app.models.financial import FinancialTransaction, FinancialInstallment
        existing_transactions = db.query(FinancialTransaction).filter(FinancialTransaction.order_id == order.id).all()
        for tx in existing_transactions:
            db.query(FinancialInstallment).filter(FinancialInstallment.transaction_id == tx.id).delete()
            db.delete(tx)
        
        # Update attributes
        order.customer_id = payload.customer_id
        order.agent_id = current_user.id
        order.status = "PROCESSING"
        order.origin = payload.source
        order.type_order = payload.type_order or "V"
        order.subtotal = sum([i.quantity * i.unit_price for i in payload.items])
        order.discount = payload.discount_amount
        order.total = payload.total_amount
        order.customer_order_ref = getattr(payload, 'customer_order_ref', None) or order.customer_order_ref
        order.confirmed_at = datetime.utcnow()
    else:
        order = Order(
            company_id=current_user.company_id,
            customer_id=payload.customer_id,
            agent_id=current_user.id,
            status="PROCESSING",
            origin=payload.source,
            type_order=payload.type_order or "V",
            subtotal=sum([i.quantity * i.unit_price for i in payload.items]),
            discount=payload.discount_amount,
            total=payload.total_amount,
            customer_order_ref=getattr(payload, 'customer_order_ref', None),
            confirmed_at=datetime.utcnow()
        )
        db.add(order)
        
    db.commit()
    db.refresh(order)

    # Initial Log or Transition Log
    old_status = "NEW" if payload.order_id else None
    log_new = OrderLog(order_id=order.id, old_status=old_status, new_status="PROCESSING")
    db.add(log_new)
    db.commit()

    # Generate Financial Transactions for ALL orders
    from app.core.financial_service import generate_financial_for_order
    generate_financial_for_order(
        db=db, 
        company_id=current_user.company_id, 
        customer=customer, 
        order=order, 
        provided_payment_condition=payload.payment_condition
    )

    # Add Items
    for item in payload.items:
        prod_ref = None
        if item.product_id:
            prod_ref = db.query(Product).filter(Product.id == item.product_id).first()
            
        ean_isbn = item.ean_isbn or (prod_ref.ean_gtin if prod_ref else None)
        sku = item.sku or (prod_ref.sku if prod_ref else None)
        name = item.name or (prod_ref.name if prod_ref else f"Produto Horus" if item.ean_isbn else f"Produto Desconhecido")
        brand = prod_ref.brand if prod_ref else None

        new_item = OrderItem(
            order_id=order.id,
            product_id=item.product_id,
            ean_isbn=ean_isbn,
            sku=sku,
            name=name,
            brand=brand,
            quantity=item.quantity,
            quantity_requested=item.quantity,
            unit_price=item.unit_price,
            total_price=item.quantity * item.unit_price
        )
        db.add(new_item)
    db.commit()

    # Integração Hórus com verificação de segurança:
    # Se a empresa tem Hórus ativo e o cliente tem cadastro no Hórus (id_guid), integra automaticamente.
    # Caso contrário, o pedido é mantido com segurança exclusivamente no Cronuz.
    horus_result = None
    if settings and settings.horus_enabled and getattr(settings, "horus_api_mode", "B2B") == "B2B":
        if customer.id_guid:
            horus_result = await send_order_to_horus(order, db)
        else:
            log_cronuz = OrderLog(order_id=order.id, old_status="NEW", new_status=order.status, note="Venda mantida no Cronuz (cliente sem integração com Hórus)")
            db.add(log_cronuz)
            db.commit()
    else:
        log_cronuz = OrderLog(order_id=order.id, old_status="NEW", new_status=order.status, note="Venda mantida no Cronuz (empresa sem integração Hórus)")
        db.add(log_cronuz)
        db.commit()

    return {
        "status": "success",
        "order_id": order.id,
        "horus_id": order.horus_pedido_venda,
        "horus_result": horus_result
    }


@router.get("/orders", response_model=dict)
def get_orders(
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    search: Optional[str] = None,
    customer_id: Optional[int] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type not in ["MASTER", "SELLER", "AGENT"]:
        raise HTTPException(status_code=403, detail="Acesso não autorizado")
        
    from app.models.customer import Customer
    query = db.query(Order).options(joinedload(Order.customer))
    
    if current_user.type == "SELLER":
        query = query.filter(Order.company_id == current_user.company_id)
    elif current_user.type == "AGENT":
        query = query.filter(Order.company_id == current_user.company_id, Order.agent_id == current_user.id)
    elif current_user.type == "MASTER" and current_user.tenant_id and current_user.tenant_id != "cronuz":
        from app.models.company import Company
        query = query.join(Company, Order.company_id == Company.id)
        if False:
            query = query.filter(Company.module_horus_erp == True)
        else:
            query = query.filter(Company.tenant_id == current_user.tenant_id)
            
    if customer_id:
        query = query.filter(Order.customer_id == customer_id)
        
    if status:
        status_list = [s.strip() for s in status.split(',')]
        if len(status_list) > 1:
            query = query.filter(Order.status.in_(status_list))
        else:
            query = query.filter(Order.status == status)
    else:
        query = query.filter(Order.status != "NEW")
    
    if search:
        search_filter = f"%{search}%"
        query = query.join(Customer).filter(
            (Order.horus_pedido_venda.ilike(search_filter)) |
            (Customer.document.ilike(search_filter)) |
            (Customer.corporate_name.ilike(search_filter)) |
            (Customer.name.ilike(search_filter))
        )
        
    total = query.count()
    orders = query.order_by(Order.created_at.desc()).offset(skip).limit(limit).all()
    
    result_items = []
    for o in orders:
        order_dict = OrderResponse.model_validate(o).model_dump()
        if o.customer:
            order_dict["customer"] = {
                "id": o.customer.id,
                "corporate_name": o.customer.corporate_name,
                "fantasy_name": o.customer.name,
                "document": o.customer.document,
                "id_guid": o.customer.id_guid
            }
        result_items.append(order_dict)
    
    return {
        "items": result_items,
        "total": total,
        "page": (skip // limit) + 1,
        "pages": (total + limit - 1) // limit
    }

@router.delete("/orders/{order_id}")
def delete_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type not in ["MASTER", "SELLER", "AGENT"]:
        raise HTTPException(status_code=403, detail="Acesso não autorizado")
        
    query = db.query(Order).filter(Order.id == order_id)
    if current_user.type == "SELLER":
        query = query.filter(Order.company_id == current_user.company_id)
    elif current_user.type == "AGENT":
        query = query.filter(Order.company_id == current_user.company_id, Order.agent_id == current_user.id)
    
    order = query.first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
    
    if order.status != "NEW":
        raise HTTPException(status_code=400, detail="Somente pedidos novos (carrinhos) podem ser excluídos diretamente.")
        
    db.delete(order)
    db.commit()
    return {"status": "success", "message": "Carrinho removido com sucesso"}

@router.get("/orders/{order_id}", response_model=dict)
async def get_order_detail(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.customer import Customer
    from app.models.company_settings import CompanySettings
    from app.models.company import Company
    
    if current_user.type not in ["MASTER", "SELLER", "AGENT"]:
        raise HTTPException(status_code=403, detail="Acesso não autorizado")
        
    query = db.query(Order).filter(Order.id == order_id)
    if current_user.type == "SELLER":
        query = query.filter(Order.company_id == current_user.company_id)
    elif current_user.type == "AGENT":
        query = query.filter(Order.company_id == current_user.company_id, Order.agent_id == current_user.id)
    
    order = query.first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
        
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    
    skip_sync = order.origin == "bookinfo" or order.status in ["INVOICED", "COMPLETED", "DELIVERED", "CANCELLED"]
    
    if settings and settings.horus_enabled and order.horus_pedido_venda and not skip_sync:
        company = db.query(Company).filter(Company.id == current_user.company_id).first()
        customer = db.query(Customer).filter(Customer.id == order.customer_id).first()
        
        if company and customer and customer.id_guid:
            from app.integrators.horus_orders import HorusOrders
            horus_client = HorusOrders(db, current_user.company_id)
            try:
                cod_origem = order.partner_reference if order.origin == "bookinfo" else (order.customer_order_ref if order.customer_order_ref else order.id)

                # Horus B2B não aceita COD_PED_VENDA no Busca_PedidosVenda —
                # Consulta o pedido no Horus pelo identificador de origem ou pedido de venda ERP
                horus_data = await horus_client.get_order(
                    id_doc=customer.document,
                    id_guid=customer.id_guid,
                    cnpj_destino=company.document,
                    cod_pedido_origem=cod_origem,
                    cod_ped_venda=str(order.horus_pedido_venda).strip() if order.horus_pedido_venda else None
                )
                
                if horus_data and isinstance(horus_data, list) and len(horus_data) > 0:
                    horus_data = horus_data[0]
                    
                print(f"DEBUG HORUS SYNC SELLER (order {order.id}): {horus_data}")

                changed = False

                if horus_data and isinstance(horus_data, dict) and not horus_data.get("Falha"):
                    # Atualiza o COD_PED_VENDA caso tenha sido gerado ou localizado agora
                    new_horus_id = str(horus_data.get("COD_PED_VENDA", "")).strip()
                    if new_horus_id and (not order.horus_pedido_venda or str(order.horus_pedido_venda).strip() != new_horus_id):
                        order.horus_pedido_venda = new_horus_id
                        changed = True

                    status_api = str(horus_data.get("STATUS_PEDIDO_VENDA", "")).strip().upper()
                    status_mapping = {
                        "LEX": "DISPATCH",
                        "IMP": "DISPATCH",
                        "CON": "DISPATCH",
                        "LFT": "DISPATCH",
                        "NOV": "SENT_TO_HORUS",
                        "LAP": "SENT_TO_HORUS",
                        "FAT": "INVOICED",
                        "CAN": "CANCELLED"
                    }
                    new_status = status_mapping.get(status_api, order.status)

                    # Atualiza Nota Fiscal se presente
                    nf = horus_data.get("NOTA_FISCAL")
                    if nf and isinstance(nf, dict) and not nf.get("Falha"):
                        xml_base64 = nf.get("XML_Base64")
                        nro_nf = nf.get("NRO_NOTA_FISCAL")
                        chave_nfe = nf.get("CHAVE_ACESSO_NFE")
                        if xml_base64 and order.invoice_xml != xml_base64:
                            order.invoice_xml = xml_base64
                            changed = True
                        if nro_nf and order.invoice_number != str(nro_nf):
                            order.invoice_number = str(nro_nf)
                            changed = True
                        if chave_nfe and order.invoice_key != str(chave_nfe):
                            order.invoice_key = str(chave_nfe)
                            changed = True
                else:
                    # Se não obteve retorno válido do Horus (timeout, erro transitório ou não encontrado),
                    # preserva o status atual do pedido para NUNCA gerar cancelamento indevido!
                    new_status = order.status

                if new_status != order.status:
                    from app.models.order_log import OrderLog
                    log_entry = OrderLog(
                        order_id=order.id,
                        old_status=order.status,
                        new_status=new_status
                    )
                    db.add(log_entry)
                    order.status = new_status
                    changed = True
                    
                if changed:
                    db.commit()
                    db.refresh(order)
                        
                # Sync Items strictly with Horus (Add, Update, Remove)
                horus_items = await horus_client.get_order_items(order.horus_pedido_venda)
                if horus_items and isinstance(horus_items, list):
                    items_changed = False
                    
                    # Track what we saw from Horus
                    h_seen_identifiers = set()
                    
                    for h_item in horus_items:
                        h_isbn = h_item.get("COD_BARRA_ITEM") or h_item.get("COD_BARRA_ITEM_ALT") or h_item.get("COD_ISBN_ITEM")
                        h_sku = str(h_item.get("COD_ITEM", ""))
                        
                        try:
                            # Horus numbers
                            h_qty_req_raw = h_item.get("QTD_PEDIDA") if h_item.get("QTD_PEDIDA") is not None else h_item.get("QT_PEDIDA", 0)
                            h_qty_req = int(float(h_qty_req_raw))
                            h_qty_f = int(float(h_item.get("QTD_ATENDIDA", 0)))
                            
                            from app.core.utils import parse_horus_price
                            h_unit_price = parse_horus_price(h_item.get("VLR_LIQUIDO", "0"))
                        except (ValueError, TypeError):
                            continue
                            
                        # Identify local item
                        local_match = None
                        for local_item in order.items:
                            if (h_isbn and local_item.ean_isbn == h_isbn) or (h_sku and local_item.sku == h_sku):
                                local_match = local_item
                                break
                                
                        if local_match:
                            identifier = h_isbn or h_sku
                            h_seen_identifiers.add(identifier)
                            
                            # Update existing
                            if local_match.quantity != h_qty_req or \
                               local_match.quantity_requested != h_qty_req or \
                               local_match.quantity_fulfilled != h_qty_f or \
                               abs(local_match.unit_price - h_unit_price) > 0.01:
                                
                                local_match.quantity = h_qty_req
                                local_match.quantity_requested = h_qty_req 
                                local_match.quantity_fulfilled = h_qty_f
                                local_match.unit_price = h_unit_price
                                local_match.total_price = h_qty_req * h_unit_price
                                items_changed = True
                        else:
                            # Item exists in Horus but not locally. Add it.
                            from app.models.order import OrderItem
                            identifier = h_isbn or h_sku
                            h_seen_identifiers.add(identifier)
                            
                            new_item = OrderItem(
                                order_id=order.id,
                                ean_isbn=h_isbn,
                                sku=h_sku,
                                name=h_item.get("NOM_ITEM", "Produto Horus"),
                                quantity=h_qty_req,
                                quantity_requested=h_qty_req,
                                quantity_fulfilled=h_qty_f,
                                unit_price=h_unit_price,
                                total_price=h_qty_req * h_unit_price
                            )
                            db.add(new_item)
                            items_changed = True
                            
                    # Remove local items not returned by Horus anymore
                    for local_item in list(order.items):
                        identifier = local_item.ean_isbn or local_item.sku
                        if identifier not in h_seen_identifiers:
                            db.delete(local_item)
                            items_changed = True
                            
                    if items_changed:
                        order.sync_status = "SYNCED"
                        # Recalculate totals
                        db.commit() # commit once so order.items is refreshed if we added/removed
                        db.refresh(order)
                        
                        db.expire(order, ['items'])
                        
                        new_subtotal = sum(i.total_price for i in order.items)
                        order.subtotal = new_subtotal
                        order.total = new_subtotal - (order.discount or 0)
                        
                        db.commit()
                        db.refresh(order)
                        db.expire(order, ['items'])
            except Exception as e:
                print(f"Error syncing order {order.id} with Horus: {e}")
            finally:
                await horus_client.close()

    order_dict = OrderResponse.model_validate(order).model_dump()
    order_dict["invoice_xml_available"] = bool(order.invoice_xml)
    order_dict["tracking_code"] = order.tracking_code
    order_dict["external_id"] = order.external_id
    
    # Also fetch full customer details to display in the CRM
    if order.customer:
        order_dict["customer"] = {
            "id": order.customer.id,
            "corporate_name": order.customer.corporate_name,
            "fantasy_name": order.customer.name,
            "document": order.customer.document,
            "email": order.customer.email,
            "phone": order.customer.phone,
            "id_guid": order.customer.id_guid
        }

    # Fetch company settings for product images
    from app.models.company_settings import CompanySettings
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == order.company_id).first()
    order_dict["cover_image_base_url"] = settings.cover_image_base_url if settings else None
    order_dict["cover_image_secondary_base_url"] = settings.cover_image_secondary_base_url if settings else None

    return order_dict

from app.schemas.order import OrderInteractionCreate, OrderInteractionResponse
from app.models.order_interaction import OrderInteraction
from app.models.order_log import OrderLog

@router.post("/orders/{order_id}/interactions", response_model=OrderInteractionResponse)
def add_interaction(
    order_id: int,
    interaction_in: OrderInteractionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type not in ["MASTER", "SELLER", "AGENT"]:
        raise HTTPException(status_code=403, detail="Acesso não autorizado")
        
    query = db.query(Order).filter(Order.id == order_id)
    if current_user.type == "SELLER":
        query = query.filter(Order.company_id == current_user.company_id)
    elif current_user.type == "AGENT":
        query = query.filter(Order.company_id == current_user.company_id, Order.agent_id == current_user.id)
    order = query.first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
        
    if order.status in ["INVOICED", "CANCELLED"]:
        raise HTTPException(status_code=400, detail="Não é possível interagir com pedido faturado ou cancelado.")
        
    interaction = OrderInteraction(
        order_id=order.id,
        user_type="SELLER",
        user_id=current_user.id,
        message=interaction_in.message
    )
    
    db.add(interaction)
    db.commit()
    db.refresh(interaction)
    
    return interaction

@router.put("/orders/{order_id}/interactions/{interaction_id}/read", response_model=OrderInteractionResponse)
def mark_interaction_read(
    order_id: int,
    interaction_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type not in ["MASTER", "SELLER", "AGENT"]:
        raise HTTPException(status_code=403, detail="Acesso não autorizado")
        
    query = db.query(Order).filter(Order.id == order_id)
    if current_user.type == "SELLER":
        query = query.filter(Order.company_id == current_user.company_id)
    elif current_user.type == "AGENT":
        query = query.filter(Order.company_id == current_user.company_id, Order.agent_id == current_user.id)
    order = query.first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
        
    interaction = db.query(OrderInteraction).filter(
        OrderInteraction.id == interaction_id,
        OrderInteraction.order_id == order.id
    ).first()
    
    if not interaction:
        raise HTTPException(status_code=404, detail="Mensagem não encontrada.")
        
    from datetime import datetime, timezone
    interaction.read_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(interaction)
    
    return interaction


@router.get("/orders/{order_id}/horus-debug-preview", response_model=dict)
async def get_horus_debug_preview(
    order_id: int,
    search_type: str = Query("venda", description="Tipo de busca: 'venda' ou 'origem'"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.customer import Customer
    from app.models.company_settings import CompanySettings
    from app.models.company import Company
    
    if current_user.type not in ["MASTER", "SELLER", "AGENT"]:
        raise HTTPException(status_code=403, detail="Acesso não autorizado")
        
    query = db.query(Order).filter(Order.id == order_id)
    if current_user.type == "SELLER":
        query = query.filter(Order.company_id == current_user.company_id)
    elif current_user.type == "AGENT":
        query = query.filter(Order.company_id == current_user.company_id, Order.agent_id == current_user.id)
    order = query.first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
        
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == order.company_id).first()
    if not settings or not settings.horus_enabled:
        raise HTTPException(status_code=400, detail="Integração Horus desativada para a empresa.")
        
    company = db.query(Company).filter(Company.id == order.company_id).first()
    customer = db.query(Customer).filter(Customer.id == order.customer_id).first()
    
    horus_data = None
    horus_items_data = None
    request_params = {}
    
    if company and customer:
        from app.integrators.horus_orders import HorusOrders
        horus_client = HorusOrders(db, order.company_id)
        try:
            search_origem = order.partner_reference if order.origin == "bookinfo" else (order.customer_order_ref if order.customer_order_ref else order.id)
            raw_horus_data = await horus_client.get_order(
                id_doc=customer.document,
                id_guid=customer.id_guid,
                cnpj_destino=company.document,
                cod_pedido_origem=search_origem,
                cod_ped_venda=str(order.horus_pedido_venda).strip() if order.horus_pedido_venda else None,
                ignore_customer_context=False
            )
            if raw_horus_data and isinstance(raw_horus_data, list) and len(raw_horus_data) > 0:
                horus_data = raw_horus_data[0]
            else:
                horus_data = raw_horus_data
                
            horus_ped_venda = None
            if horus_data and isinstance(horus_data, dict):
                horus_ped_venda = horus_data.get("COD_PED_VENDA") or order.horus_pedido_venda
            else:
                horus_ped_venda = order.horus_pedido_venda

            if horus_ped_venda:
                try:
                    horus_items_data = await horus_client.get_order_items(horus_ped_venda)
                except Exception:
                    horus_items_data = None
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Erro retornado ao consultar Horus API: {str(e)}")
        finally:
            await horus_client.close()
            
            request_params = {
                "COD_EMPRESA": getattr(horus_client._settings, 'horus_company', None),
                "COD_FILIAL": getattr(horus_client._settings, 'horus_branch', None),
                "API_URL": getattr(horus_client._settings, 'horus_url', None),
                "API_USUARIO": getattr(horus_client._settings, 'horus_username', None),
                "API_SENHA_MASCARADA": "***" if getattr(horus_client._settings, 'horus_password', None) else None,
                "SELLER_COMPANY_ID": order.company_id,
                "ID_DOC": customer.document,
                "ID_GUID": customer.id_guid,
                "CNPJ_DESTINO": company.document,
                "COD_PEDIDO_ORIGEM": order.partner_reference if order.origin == "bookinfo" else (order.customer_order_ref if order.customer_order_ref else order.id),
                "COD_PED_VENDA": str(order.horus_pedido_venda).strip() if order.horus_pedido_venda else None
            }
            
    # Format status interpretation
    status_api = ""
    status_label = "Não localizado no Hórus / Sem retorno"
    if horus_data and isinstance(horus_data, dict):
        if horus_data.get("Falha"):
            status_label = f"Falha no Hórus: {horus_data.get('Falha')} - {horus_data.get('Mensagem', '')}"
        else:
            status_api = str(horus_data.get("STATUS_PEDIDO_VENDA", "")).strip().upper()
            mapping = {
                "LEX": "Em Separação (LEX)",
                "IMP": "Em Separação (IMP)",
                "CON": "Em Separação / Conferência (CON)",
                "LFT": "Lote Faturamento (LFT)",
                "NOV": "Novo / Em Processamento (NOV)",
                "LAP": "Liberado Aprovação (LAP)",
                "FAT": "Faturado (FAT)",
                "CAN": "Cancelado (CAN)"
            }
            status_label = mapping.get(status_api, f"Status: {status_api}")

    return {
        "success": bool(horus_data and isinstance(horus_data, dict) and not horus_data.get("Falha")),
        "status_horus_raw": status_api,
        "status_horus_label": status_label,
        "horus_pedido_venda": (horus_data.get("COD_PED_VENDA") if isinstance(horus_data, dict) else None) or order.horus_pedido_venda,
        "order_current_status": order.status,
        "nota_fiscal": horus_data.get("NOTA_FISCAL") if isinstance(horus_data, dict) else None,
        "params_enviados": request_params,
        "order_details": horus_data,
        "order_items": horus_items_data
    }


@router.post("/orders/{order_id}/sync-horus", response_model=dict)
async def manual_sync_horus(
    order_id: int,
    search_type: str = "venda",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.customer import Customer
    from app.models.company_settings import CompanySettings
    from app.models.company import Company
    
    if current_user.type not in ["MASTER", "SELLER", "AGENT"]:
        raise HTTPException(status_code=403, detail="Acesso não autorizado")
        
    query = db.query(Order).filter(Order.id == order_id)
    if current_user.type == "SELLER":
        query = query.filter(Order.company_id == current_user.company_id)
    elif current_user.type == "AGENT":
        query = query.filter(Order.company_id == current_user.company_id, Order.agent_id == current_user.id)
    order = query.first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
        
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == order.company_id).first()
    if not settings or not getattr(settings, 'horus_enabled', False):
        raise HTTPException(status_code=400, detail="Integração Horus desativada para a empresa.")
        
    company = db.query(Company).filter(Company.id == order.company_id).first()
    customer = db.query(Customer).filter(Customer.id == order.customer_id).first()
    
    if company and customer:
        from app.integrators.horus_orders import HorusOrders
        horus_client = HorusOrders(db, order.company_id)
        try:
            search_origem = order.partner_reference if order.origin == "bookinfo" else (order.customer_order_ref if order.customer_order_ref else order.id)
            
            raw_horus_data = await horus_client.get_order(
                id_doc=customer.document,
                id_guid=customer.id_guid,
                cnpj_destino=company.document,
                cod_pedido_origem=search_origem,
                cod_ped_venda=str(order.horus_pedido_venda).strip() if order.horus_pedido_venda else None,
                ignore_customer_context=False
            )
            
            horus_data = None
            if raw_horus_data and isinstance(raw_horus_data, list) and len(raw_horus_data) > 0:
                horus_data = raw_horus_data[0]
            elif raw_horus_data and isinstance(raw_horus_data, dict):
                horus_data = raw_horus_data
                
            changed = False
            
            if horus_data and isinstance(horus_data, dict) and not horus_data.get("Falha"):
                new_horus_id = str(horus_data.get("COD_PED_VENDA", "")).strip()
                if new_horus_id and new_horus_id != str(order.horus_pedido_venda).strip():
                    order.horus_pedido_venda = new_horus_id
                    changed = True

                status_api = str(horus_data.get("STATUS_PEDIDO_VENDA", "")).strip().upper()
                status_mapping = {
                    "LEX": "DISPATCH",
                    "IMP": "DISPATCH",
                    "CON": "DISPATCH",
                    "LFT": "DISPATCH",
                    "NOV": "SENT_TO_HORUS",
                    "LAP": "SENT_TO_HORUS",
                    "FAT": "INVOICED",
                    "CAN": "CANCELLED"
                }
                new_status = status_mapping.get(status_api, order.status)

                # Atualiza dados da NF
                nf = horus_data.get("NOTA_FISCAL")
                if nf and isinstance(nf, dict) and not nf.get("Falha"):
                    xml_base64 = nf.get("XML_Base64")
                    nro_nf = nf.get("NRO_NOTA_FISCAL")
                    chave_nfe = nf.get("CHAVE_ACESSO_NFE")
                    if xml_base64 and order.invoice_xml != xml_base64:
                        order.invoice_xml = xml_base64
                        changed = True
                    if nro_nf and order.invoice_number != str(nro_nf):
                        order.invoice_number = str(nro_nf)
                        changed = True
                    if chave_nfe and order.invoice_key != str(chave_nfe):
                        order.invoice_key = str(chave_nfe)
                        changed = True
            else:
                # Se não encontrou ou API falhou, não altera status arbitrariamente
                new_status = order.status
                
            if new_status != order.status:
                from app.models.order_log import OrderLog
                log_entry = OrderLog(order_id=order.id, old_status=order.status, new_status=new_status)
                db.add(log_entry)
                order.status = new_status
                changed = True
                
            if changed:
                db.commit()
                db.refresh(order)
                    
            if not order.horus_pedido_venda:
                raise Exception("Pedido não localizado no Horus mesmo consultando pela origem. Atualize o pedido com CSV.")
                
            horus_items = await horus_client.get_order_items(order.horus_pedido_venda)
            if horus_items and isinstance(horus_items, list):
                items_changed = False
                h_seen_identifiers = set()
                
                for h_item in horus_items:
                    h_isbn = h_item.get("COD_BARRA_ITEM") or h_item.get("COD_BARRA_ITEM_ALT") or h_item.get("COD_ISBN_ITEM")
                    h_sku = str(h_item.get("COD_ITEM", ""))
                    
                    try:
                        h_qty_req_raw = h_item.get("QTD_PEDIDA") if h_item.get("QTD_PEDIDA") is not None else h_item.get("QT_PEDIDA", 0)
                        h_qty_req = int(float(h_qty_req_raw))
                        h_qty_f = int(float(h_item.get("QTD_ATENDIDA", 0)))
                        raw_price = h_item.get("VLR_LIQUIDO", 0)
                        from app.core.utils import parse_horus_price
                        h_unit_price = parse_horus_price(raw_price)
                    except (ValueError, TypeError):
                        continue
                        
                    local_match = None
                    for local_item in order.items:
                        if (h_isbn and local_item.ean_isbn == h_isbn) or (h_sku and local_item.sku == h_sku):
                            local_match = local_item
                            break
                            
                    if local_match:
                        identifier = h_isbn or h_sku
                        h_seen_identifiers.add(identifier)
                        
                        # Fix floating point comparison using precise rounding (2 decimal places)
                        local_price_rnd = round(local_match.unit_price, 2)
                        h_price_rnd = round(h_unit_price, 2)
                        
                        if local_match.quantity != h_qty_req or local_match.quantity_requested != h_qty_req or local_match.quantity_fulfilled != h_qty_f or local_price_rnd != h_price_rnd:
                            local_match.quantity = h_qty_req
                            local_match.quantity_requested = h_qty_req 
                            local_match.quantity_fulfilled = h_qty_f
                            local_match.unit_price = h_unit_price
                            local_match.total_price = h_qty_req * h_unit_price
                            items_changed = True
                    else:
                        from app.models.order import OrderItem
                        identifier = h_isbn or h_sku
                        h_seen_identifiers.add(identifier)
                        
                        new_item = OrderItem(
                            order_id=order.id,
                            ean_isbn=h_isbn,
                            sku=h_sku,
                            name=h_item.get("NOM_ITEM", "Produto Horus"),
                            quantity=h_qty_req,
                            quantity_requested=h_qty_req,
                            quantity_fulfilled=h_qty_f,
                            unit_price=h_unit_price,
                            total_price=h_qty_req * h_unit_price
                        )
                        db.add(new_item)
                        items_changed = True
                        
                for local_item in list(order.items):
                    identifier = local_item.ean_isbn or local_item.sku
                    if identifier not in h_seen_identifiers:
                        db.delete(local_item)
                        items_changed = True
                        
                if items_changed:
                    order.sync_status = "SYNCED"
                    db.commit()
                    db.refresh(order)
                    
                    db.expire(order, ['items'])
                    
                    new_subtotal = sum(i.total_price for i in order.items)
                    order.subtotal = new_subtotal
                    order.total = new_subtotal - (order.discount or 0)
                    db.commit()
                    db.refresh(order)
                    db.expire(order, ['items'])
                    
            return {"status": "success", "message": "Sincronizado com sucesso."}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Erro ao consultar Horus: {str(e)}")
        finally:
            await horus_client.close()

    raise HTTPException(status_code=400, detail="Configurações Horus ou dados do cliente/empresa inválidos.")


@router.post("/orders/{order_id}/send-horus", response_model=dict)
async def manual_send_to_horus(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type not in ["MASTER", "SELLER", "AGENT"]:
        raise HTTPException(status_code=403, detail="Acesso não autorizado")

    query = db.query(Order).filter(Order.id == order_id)
    if current_user.type == "SELLER":
        query = query.filter(Order.company_id == current_user.company_id)
    elif current_user.type == "AGENT":
        query = query.filter(Order.company_id == current_user.company_id, Order.agent_id == current_user.id)
    order = query.first()

    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado")

    result = await send_order_to_horus(order, db)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("detail", "Falha ao enviar pedido ao Hórus"))
    return result


@router.get("/metrics")
def get_orders_metrics(
    days: int = Query(30, ge=1, le=365),
    start_date: str = Query(None, description="ISO YYYY-MM-DD"),
    end_date: str = Query(None, description="ISO YYYY-MM-DD"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from sqlalchemy import func
    from datetime import datetime, timedelta
    from app.models.order import Order, OrderItem
    from app.models.customer import Customer

    if current_user.type not in ["MASTER", "SELLER", "AGENT"]:
        raise HTTPException(status_code=403, detail="Acesso não autorizado")

    if start_date and end_date:
        try:
            start_dt = datetime.strptime(start_date, "%Y-%m-%d")
            # add one day to end_date to make it inclusive
            end_dt = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)
            date_filter = Order.created_at.between(start_dt, end_dt)
        except ValueError:
            raise HTTPException(status_code=400, detail="Datas inválidas")
    else:
        cutoff_date = datetime.utcnow() - timedelta(days=days)
        date_filter = Order.created_at >= cutoff_date

    query = db.query(Order).filter(date_filter)
    
    if current_user.type == "SELLER":
        query = query.filter(Order.company_id == current_user.company_id)
    elif current_user.type == "AGENT":
        query = query.filter(Order.company_id == current_user.company_id, Order.agent_id == current_user.id)

    # 1. Total Revenue and Top Items/Clients ONLY for INVOICED orders
    invoiced_query = query.filter(Order.status == "INVOICED")
    orders_in_period = invoiced_query.all()

    total_revenue = sum(o.total for o in orders_in_period)
    
    # Extract order IDs for aggregations
    order_ids = [o.id for o in orders_in_period]
    
    # 1. Top 5 Clients
    top_clients = []
    if order_ids:
        clients_agg = db.query(
            Order.customer_id,
            Customer.corporate_name,
            Customer.name,
            func.sum(Order.total).label('total_spent')
        ).join(Customer, Order.customer_id == Customer.id)\
         .filter(Order.id.in_(order_ids))\
         .group_by(Order.customer_id, Customer.corporate_name, Customer.name)\
         .order_by(func.sum(Order.total).desc())\
         .limit(5).all()

        top_clients = [{
            "id": c.customer_id,
            "corporate_name": c.corporate_name,
            "fantasy_name": c.name,
            "total_spent": float(c.total_spent or 0)
        } for c in clients_agg]

    # 2. Top 5 Items
    top_items = []
    if order_ids:
        items_agg = db.query(
            OrderItem.name,
            func.sum(OrderItem.quantity).label('qty_sold'),
            func.sum(OrderItem.total_price).label('revenue generated')
        ).filter(OrderItem.order_id.in_(order_ids))\
         .group_by(OrderItem.name)\
         .order_by(func.sum(OrderItem.quantity).desc())\
         .limit(5).all()

        top_items = [{
            "name": i.name,
            "qty_sold": int(i.qty_sold or 0)
        } for i in items_agg]

    # 3. Status Grouping
    status_counts = {}
    
    status_query = db.query(Order.status, func.count(Order.id).label('count')).filter(date_filter)
    
    if current_user.type == "SELLER":
        status_query = status_query.filter(Order.company_id == current_user.company_id)
    elif current_user.type == "AGENT":
        status_query = status_query.filter(Order.company_id == current_user.company_id, Order.agent_id == current_user.id)
        
    status_agg = status_query.group_by(Order.status).all()
    for st, count in status_agg:
        status_counts[st] = count
            
    pending_count = sum(status_counts.get(st, 0) for st in ["PROCESSING", "SENT_TO_HORUS", "DISPATCH"])
    draft_count = status_counts.get("NEW", 0)

    module_order_intake = False
    if current_user.company_id:
        from app.models.company import Company
        comp = db.query(Company).filter(Company.id == current_user.company_id).first()
        module_order_intake = bool(getattr(comp, "module_order_intake", False)) if comp else False
    elif current_user.type == "MASTER":
        module_order_intake = True

    return {
        "period_days": days,
        "total_revenue": total_revenue,
        "top_clients": top_clients,
        "top_items": top_items,
        "status_counts": status_counts,
        "pending_count": pending_count,
        "draft_count": draft_count,
        "module_order_intake": module_order_intake
    }
