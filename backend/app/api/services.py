from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import and_
from sqlalchemy.orm import Session, joinedload
from typing import List, Optional
from datetime import datetime, date

from app.db.session import get_db
from app.models.user import User
from app.core.dependencies import get_current_user

from app.models.service import Service, ServiceOrder, ServiceOrderStatus, ServiceOrderNfseStatus
from app.schemas.service import (
    ServiceCreate, ServiceUpdate, ServiceResponse,
    ServiceOrderCreate, ServiceOrderUpdate, ServiceOrderResponse,
    ServiceOrderBillRequest, ServiceOrderBulkStatusRequest, ServiceOrderBulkBillRequest, ServiceOrderBulkDeleteRequest,
    ServiceOrderBulkDateRequest, ServiceOrderSplitRequest, ServiceOrderGroupRequest
)
from fastapi.responses import StreamingResponse

router = APIRouter(tags=["services"])

@router.post("/services", response_model=ServiceResponse)
def create_service(
    service_in: ServiceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    new_service = Service(**service_in.model_dump(), company_id=current_user.company_id)
    db.add(new_service)
    db.commit()
    db.refresh(new_service)
    return new_service

@router.get("/services", response_model=dict)
def get_services(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    search: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = db.query(Service).filter(Service.company_id == current_user.company_id)
    if search:
        query = query.filter(Service.name.ilike(f"%{search}%"))
        
    total = query.count()
    items = query.order_by(Service.name).offset(skip).limit(limit).all()
    
    return {
        "items": [ServiceResponse.model_validate(i).model_dump() for i in items],
        "total": total,
        "page": (skip // limit) + 1,
        "pages": (total + limit - 1) // limit
    }

@router.get("/services/{service_id}", response_model=ServiceResponse)
def get_service(
    service_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    service = db.query(Service).filter(Service.id == service_id, Service.company_id == current_user.company_id).first()
    if not service:
        raise HTTPException(status_code=404, detail="Serviço não encontrado.")
    return service

@router.put("/services/{service_id}", response_model=ServiceResponse)
def update_service(
    service_id: int,
    service_in: ServiceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    service = db.query(Service).filter(Service.id == service_id, Service.company_id == current_user.company_id).first()
    if not service:
        raise HTTPException(status_code=404, detail="Serviço não encontrado.")
        
    for key, value in service_in.model_dump(exclude_unset=True).items():
        setattr(service, key, value)
        
    db.commit()
    db.refresh(service)
    return service

@router.post("/service-orders", response_model=ServiceOrderResponse)
def create_service_order(
    order_in: ServiceOrderCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.customer import Customer
    customer = db.query(Customer).filter(Customer.id == order_in.customer_id, Customer.company_id == current_user.company_id).first()
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente não encontrado.")
    base_data = order_in.model_dump()
    merge_mode = base_data.pop("merge_mode", "NONE")
    target_order_ids = base_data.pop("target_order_ids", None)
    is_recurrent = base_data.get("is_recurrent", False)
    end_date = base_data.get("recurrence_end_date")
        
    from sqlalchemy import func
    from dateutil.relativedelta import relativedelta
    max_local_id = db.query(func.max(ServiceOrder.local_id)).filter(ServiceOrder.company_id == current_user.company_id).scalar() or 0

    if merge_mode == "DISTRIBUTE_MONTHLY":
        from app.models.service import Service, ServiceOrderStatus, ServiceOrderNfseStatus
        
        # 1. Gera lista de datas mensais que o novo serviço contempla
        dates_to_process = [order_in.execution_date]
        if is_recurrent and end_date:
            curr = order_in.execution_date + relativedelta(months=1)
            while curr <= end_date:
                dates_to_process.append(curr)
                curr = curr + relativedelta(months=1)
        
        # 2. Busca O.S. pendentes do cliente
        query_pending = db.query(ServiceOrder).filter(
            ServiceOrder.company_id == current_user.company_id,
            ServiceOrder.customer_id == order_in.customer_id,
            ServiceOrder.status.in_([ServiceOrderStatus.PENDING, ServiceOrderStatus.IN_PROGRESS]),
            ServiceOrder.status_nfse.in_([ServiceOrderNfseStatus.NOT_ISSUED, ServiceOrderNfseStatus.ERROR])
        )
        if target_order_ids:
            query_pending = query_pending.filter(ServiceOrder.id.in_(target_order_ids))
        pending_list = query_pending.order_by(ServiceOrder.execution_date.asc(), ServiceOrder.id.asc()).all()
        
        # Mapeia por (ano, mês)
        pending_by_month = {}
        for po in pending_list:
            if po.execution_date:
                k = (po.execution_date.year, po.execution_date.month)
                if k not in pending_by_month:
                    pending_by_month[k] = po

        service_obj = db.query(Service).filter(Service.id == order_in.service_id).first()
        service_name = service_obj.name if service_obj else "Serviço Adicional"
        
        primary_order = None
        for dt in dates_to_process:
            k = (dt.year, dt.month)
            if k in pending_by_month:
                # Soma na O.S. existente
                existing_os = pending_by_month.pop(k)
                existing_os.negotiated_value = round(existing_os.negotiated_value + order_in.negotiated_value, 2)
                
                tag_desc = f"+ {service_name} (R$ {order_in.negotiated_value:,.2f})"
                if order_in.custom_description:
                    tag_desc += f": {order_in.custom_description}"
                if existing_os.custom_description:
                    existing_os.custom_description = f"{existing_os.custom_description}\n• {tag_desc}"
                else:
                    existing_os.custom_description = tag_desc
                    
                if not primary_order:
                    primary_order = existing_os
            else:
                # Cria nova O.S. para mês que não tinha projeção
                max_local_id += 1
                child_data = base_data.copy()
                child_data["execution_date"] = dt
                child_data["is_recurrent"] = False
                child_data["recurrence_end_date"] = None
                child_order = ServiceOrder(**child_data, company_id=current_user.company_id, local_id=max_local_id)
                db.add(child_order)
                if not primary_order:
                    primary_order = child_order
                    
        db.commit()
        if primary_order:
            db.refresh(primary_order)
            return primary_order

    new_order = ServiceOrder(**base_data, company_id=current_user.company_id, local_id=max_local_id + 1)
    db.add(new_order)
    db.commit()
    db.refresh(new_order)
    
    if is_recurrent and end_date:
        current_date = order_in.execution_date + relativedelta(months=1)
        current_local_id = max_local_id + 1
        
        while current_date <= end_date:
            child_data = base_data.copy()
            child_data["execution_date"] = current_date
            current_local_id += 1
            
            child_order = ServiceOrder(**child_data, company_id=current_user.company_id, local_id=current_local_id)
            db.add(child_order)
            
            current_date = current_date + relativedelta(months=1)
            
        db.commit()
    
    return new_order

@router.get("/service-orders", response_model=dict)
def get_service_orders(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    search: Optional[str] = None,
    customer_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = db.query(ServiceOrder).options(joinedload(ServiceOrder.customer), joinedload(ServiceOrder.service)).filter(ServiceOrder.company_id == current_user.company_id)
    
    if start_date:
        query = query.filter(ServiceOrder.execution_date >= start_date)
    if end_date:
        query = query.filter(ServiceOrder.execution_date <= end_date)
    if search:
        if search.isdigit():
            query = query.filter(ServiceOrder.id == int(search))
    if customer_id:
        query = query.filter(ServiceOrder.customer_id == customer_id)
        
    total = query.count()
    
    from sqlalchemy import func, case, and_
    from app.models.service import ServiceOrderStatus
    stats_query = db.query(
        func.sum(case((ServiceOrder.status.in_([ServiceOrderStatus.PENDING, ServiceOrderStatus.IN_PROGRESS]), ServiceOrder.negotiated_value), else_=0)).label("total_pending"),
        func.sum(case((ServiceOrder.status == ServiceOrderStatus.COMPLETED, ServiceOrder.negotiated_value), else_=0)).label("total_completed"),
        func.sum(case((and_(ServiceOrder.status == ServiceOrderStatus.CANCELLED, ServiceOrder.grouped_in_id.is_(None)), ServiceOrder.negotiated_value), else_=0)).label("total_cancelled")
    ).filter(ServiceOrder.company_id == current_user.company_id)
    
    if start_date:
        stats_query = stats_query.filter(ServiceOrder.execution_date >= start_date)
    if end_date:
        stats_query = stats_query.filter(ServiceOrder.execution_date <= end_date)
    if search and search.isdigit():
        stats_query = stats_query.filter(ServiceOrder.id == int(search))
    if customer_id:
        stats_query = stats_query.filter(ServiceOrder.customer_id == customer_id)
        
    stats_res = stats_query.first()
    total_pending = float(stats_res.total_pending or 0.0)
    total_completed = float(stats_res.total_completed or 0.0)
    total_cancelled = float(stats_res.total_cancelled or 0.0)

    items = query.order_by(ServiceOrder.execution_date.asc()).offset(skip).limit(limit).all()
    
    results = []
    from app.models.nfse import NFSeQueue

    for o in items:
        resp = ServiceOrderResponse.model_validate(o).model_dump()
        resp["customer_name"] = o.customer.name if o.customer else None
        resp["service_name"] = o.service.name if o.service else None
        
        nfse_q = db.query(NFSeQueue).filter(NFSeQueue.service_order_id == o.id).order_by(NFSeQueue.created_at.desc()).first()
        resp["pdf_url"] = nfse_q.pdf_url_link if nfse_q else None
        resp["nfse_number"] = nfse_q.xml_protocol_id if nfse_q else None
        
        from app.models.financial import FinancialTransaction, FinancialInstallment
        has_boleto = db.query(FinancialInstallment).join(FinancialTransaction).filter(
            FinancialTransaction.company_id == current_user.company_id,
            FinancialTransaction.description.like(f"%OS #{o.id}%"),
            FinancialInstallment.bank_slip_nosso_numero.isnot(None)
        ).first() is not None
        
        resp["has_boleto"] = has_boleto
        
        results.append(resp)
        
    return {
        "items": results,
        "total": total,
        "total_expected": total_pending,
        "total_completed": total_completed,
        "total_cancelled": total_cancelled,
        "page": (skip // limit) + 1,
        "pages": (total + limit - 1) // limit
    }

from fastapi.responses import Response, JSONResponse

@router.get("/service-orders/{order_id}/pdf")
def get_service_order_pdf(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.nfse import NFSeQueue
    order = db.query(ServiceOrder).filter(ServiceOrder.id == order_id, ServiceOrder.company_id == current_user.company_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Service order not found")
        
    nfse_q = db.query(NFSeQueue).filter(NFSeQueue.service_order_id == order_id).order_by(NFSeQueue.created_at.desc()).first()
    if not nfse_q:
        raise HTTPException(status_code=404, detail="NFS-e queue record not found")
        
    # Get XML directly from DB (saved by the worker after SEFAZ authorization)
    if not nfse_q.xml_retorno:
        raise HTTPException(
            status_code=400, 
            detail="A nota ainda está em processamento na SEFAZ. Aguarde a conversão para Emitida."
        )
        
    if order.company.nfse_enabled and nfse_q.status == "SUCCESS" and nfse_q.xml_protocol_id:
        chave_str = str(nfse_q.xml_protocol_id).strip()
        import re
        if not re.match(r'^\d{50}$', chave_str):
            return JSONResponse(status_code=400, content={"error": "Chave de acesso inválida (não possui 50 dígitos). A nota deve ser autorizada no padrão nacional."})
            
        from app.integrators.nfse.factory import NFSeFactory
        import asyncio
        client = NFSeFactory.get_provider(order.company)
        
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
        res = loop.run_until_complete(client.baixar_pdf_danfse(chave_str))
        if res.get("success") and res.get("pdf_bytes"):
            return Response(
                content=res["pdf_bytes"], 
                media_type="application/pdf",
                headers={"Content-Disposition": f"inline; filename=NFSe_{order_id}.pdf"}
            )
        else:
            # Falha no download do PDF da Sefaz (ex: erro 502). Vamos usar o gerador local de PDF como fallback.
            pass
            
    xml_content = nfse_q.xml_retorno
        
    prestador_nome = order.company.razao_social or order.company.name
    prestador_email = order.company.domain or ""
    tomador_nome = order.customer.name
    tomador_email = order.customer.email or ""
    
    from app.core.danfse_generator import DanfseGenerator
    generator = DanfseGenerator(
        xml_content=xml_content,
        prestador_nome=prestador_nome,
        prestador_email=prestador_email,
        tomador_nome=tomador_nome,
        tomador_email=tomador_email
    )
    
    pdf_bytes = generator.generate_pdf()
    
    return Response(content=bytes(pdf_bytes), media_type="application/pdf")

@router.delete("/service-orders/{order_id}")
def delete_service_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    order = db.query(ServiceOrder).filter(
        ServiceOrder.id == order_id,
        ServiceOrder.company_id == current_user.company_id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Ordem de Serviço não encontrada")
        
    # Trava Fiscal
    from app.models.service import ServiceOrderNfseStatus
    if order.status_nfse in [ServiceOrderNfseStatus.ISSUED, ServiceOrderNfseStatus.PROCESSING]:
        raise HTTPException(status_code=400, detail="Não é permitido excluir uma O.S. que já possui processamento fiscal (NFS-e) ativo.")
        
    # Trava Financeira
    from app.models.financial import FinancialTransaction
    has_financials = db.query(FinancialTransaction).filter(
        FinancialTransaction.company_id == current_user.company_id,
        FinancialTransaction.description.like(f"%OS #{order.id}%"),
        FinancialTransaction.transaction_status != "CANCELADO"
    ).first()
    
    if has_financials:
        raise HTTPException(status_code=400, detail="Não é permitido excluir uma O.S. que já possui faturamento atrelado. Cancele o faturamento atual primeiro.")

    db.delete(order)
    db.commit()
    return {"status": "success", "message": "Ordem de Serviço excluída"}

@router.put("/service-orders/{order_id}")
def update_service_order(
    order_id: int,
    req: ServiceOrderUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    order = db.query(ServiceOrder).filter(
        ServiceOrder.id == order_id,
        ServiceOrder.company_id == current_user.company_id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Ordem de Serviço não encontrada")
        
    update_data = req.model_dump(exclude_unset=True)
    
    # Restrição de Alterações
    needs_financial_check = False
    
    if "negotiated_value" in update_data and update_data["negotiated_value"] != order.negotiated_value:
        needs_financial_check = True

    if ("service_id" in update_data and update_data["service_id"] != order.service_id) or \
       ("custom_description" in update_data and (update_data["custom_description"] or "") != (order.custom_description or "")):
        # Trava Fiscal
        from app.models.service import ServiceOrderNfseStatus
        if order.status_nfse in [ServiceOrderNfseStatus.ISSUED, ServiceOrderNfseStatus.PROCESSING]:
            raise HTTPException(status_code=400, detail="Não é permitido alterar dados fundamentais da O.S. (serviço, observações ou valor) com NFS-e emitida ou em processamento.")
        needs_financial_check = True
        
    if needs_financial_check:
        # Regra: bloquear alteração SOMENTE quando há NFS-e emitida ou em processamento.
        # Transações financeiras abertas/pendentes NÃO bloqueiam — seller pode ajustar
        # valor e serviço enquanto não houver nota fiscal emitida.
        from app.models.service import ServiceOrderNfseStatus
        if order.status_nfse in [ServiceOrderNfseStatus.ISSUED, ServiceOrderNfseStatus.PROCESSING]:
            raise HTTPException(status_code=400, detail="Não é permitido alterar o valor de uma O.S. que já possui NFS-e emitida ou em processamento.")

    for field, value in update_data.items():
        setattr(order, field, value)
        
    db.commit()
    return ServiceOrderResponse.model_validate(order)

@router.patch("/service-orders/bulk/status")
def update_bulk_service_order_status(
    bulk_req: ServiceOrderBulkStatusRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    orders = db.query(ServiceOrder).filter(
        ServiceOrder.id.in_(bulk_req.order_ids),
        ServiceOrder.company_id == current_user.company_id
    ).all()
    for order in orders:
        order.status = bulk_req.status
    db.commit()
    return {"status": "success", "updated": len(orders)}

@router.patch("/service-orders/bulk/execution-date")
def update_bulk_service_order_date(
    bulk_req: ServiceOrderBulkDateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    orders = db.query(ServiceOrder).filter(
        ServiceOrder.id.in_(bulk_req.order_ids),
        ServiceOrder.company_id == current_user.company_id
    ).all()
    for order in orders:
        order.execution_date = bulk_req.execution_date
    db.commit()
    return {"status": "success", "updated": len(orders)}


class ServiceOrderBulkRecurrenceDayRequest(BaseModel):
    order_ids: List[int]
    fixed_day: int  # 1-28


@router.patch("/service-orders/bulk/recurrence-day")
def update_bulk_recurrence_day(
    bulk_req: ServiceOrderBulkRecurrenceDayRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Altera o dia fixo de vencimento mensal das O.S. recorrentes selecionadas.
    Recalcula o execution_date de cada OS para o novo dia no seu respectivo mês.
    """
    if not (1 <= bulk_req.fixed_day <= 28):
        raise HTTPException(status_code=400, detail="O dia de vencimento deve ser entre 1 e 28.")

    import calendar
    from datetime import date

    orders = db.query(ServiceOrder).filter(
        ServiceOrder.id.in_(bulk_req.order_ids),
        ServiceOrder.company_id == current_user.company_id,
        ServiceOrder.is_recurrent == True
    ).all()

    if not orders:
        raise HTTPException(status_code=404, detail="Nenhuma O.S. recorrente encontrada entre as selecionadas.")

    updated = 0
    for order in orders:
        # Calcula o máximo de dias do mês atual da OS para evitar datas inválidas
        current_exec = order.execution_date
        max_day = calendar.monthrange(current_exec.year, current_exec.month)[1]
        new_day = min(bulk_req.fixed_day, max_day)

        order.execution_date = date(current_exec.year, current_exec.month, new_day)
        order.recurrence_fixed_day = bulk_req.fixed_day
        updated += 1

    db.commit()
    return {"status": "success", "updated": updated}


@router.patch("/service-orders/{order_id:int}/status")
def update_service_order_status(
    order_id: int,
    status: ServiceOrderStatus,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    order = db.query(ServiceOrder).filter(ServiceOrder.id == order_id, ServiceOrder.company_id == current_user.company_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Ordem de Serviço não encontrada.")
        
    order.status = status
    db.commit()
    return {"status": "success"}

@router.post("/service-orders/{order_id:int}/bill")
def bill_service_order(
    order_id: int,
    bill_req: ServiceOrderBillRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.financial import FinancialTransaction, FinancialInstallment
    
    order = db.query(ServiceOrder).options(joinedload(ServiceOrder.service)).filter(
        ServiceOrder.id == order_id, 
        ServiceOrder.company_id == current_user.company_id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Ordem de Serviço não encontrada.")
        
    if order.status != ServiceOrderStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="Somente Ordens de Serviço com status 'Concluido' podem ser faturadas.")
        
    # Check if a transaction already exists for this order. We'll map OS to order_id temporarily or rely on custom description.
    # We will simulate the bill creation
    service_name = order.service.name if order.service else "Ordem de Serviço"
    
    transaction = FinancialTransaction(
        company_id=current_user.company_id,
        description=f"Faturamento OS #{order.id} - {service_name}",
        category_id=order.service.category_id if order.service else None,
        type="RECEIVABLE",
        transaction_status="CONFIRMADO",
        total_amount=order.negotiated_value,
        issue_date=date.today(),
        first_due_date=bill_req.first_due_date,
        customer_id=order.customer_id,
        order_id=None # We might need a service_order_id in FinancialTransaction in the future, but we keep it None for now since order_id maps to B2B orders.
    )
    
    db.add(transaction)
    db.commit()
    db.refresh(transaction)
    
    from dateutil.relativedelta import relativedelta
    
    base_installment = round(order.negotiated_value / bill_req.installments_count, 2)
    last_installment = order.negotiated_value - (base_installment * (bill_req.installments_count - 1))
    
    for i in range(bill_req.installments_count):
        amount = last_installment if i == bill_req.installments_count - 1 else base_installment
        due_d = bill_req.first_due_date + relativedelta(months=i)
        
        inst = FinancialInstallment(
            transaction_id=transaction.id,
            number=i + 1,
            due_date=due_d,
            amount=amount,
            status="PENDING",
            account_id=bill_req.account_id
        )
        db.add(inst)
        
    db.commit()
    
    from app.models.service import ServiceOrderNfseStatus
    order.status_nfse = ServiceOrderNfseStatus.PROCESSING
    
    msg = "Faturamento gerado com sucesso."
    if bill_req.print_point_id:
        from app.models.nfse import NFSeQueue
        new_queue_item = NFSeQueue(
            company_id=current_user.company_id,
            service_order_id=order.id,
            print_point_id=bill_req.print_point_id,
            status="PENDING"
        )
        db.add(new_queue_item)
        db.commit()
        db.refresh(new_queue_item)
        
        # Modo Direta Síncrona: Executa imediatamente ignorando o worker e retorna status bruto
        import asyncio
        from app.integrators.nfse.factory import NFSeFactory
        
        try:
            client = NFSeFactory.get_provider(current_user.company)
        except ValueError as e:
            q = new_queue_item
            q.status = "REJECTED"
            q.error_message = str(e)
            order.status_nfse = ServiceOrderNfseStatus.ERROR
            db.commit()
            return {
                "status": "error",
                "message": str(e),
                "status_sefaz": 400,
                "resposta_bruta": str(e),
                "xml_enviado": ""
            }
        
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
        emit_result = loop.run_until_complete(
            client.emitir_nota(
                order, 
                order.service, 
                order.customer, 
                order.customer.addresses[0] if order.customer and order.customer.addresses else None, 
                new_queue_item.print_point
            )
        )
        
        status_sefaz = emit_result.get("status_code", 500)
        raw_body = emit_result.get("raw_body", str(emit_result.get("error", "")))
        xml_enviado = emit_result.get("xml", "")

        q = new_queue_item
        if emit_result.get("success"):
            q.status = "SUCCESS"
            q.xml_protocol_id = emit_result.get("protocol_id", "")
            q.nfse_response_json = emit_result.get("response", {})
            q.xml_retorno = xml_enviado
            order.status_nfse = ServiceOrderNfseStatus.ISSUED
            if q.print_point:
                q.print_point.current_number += 1
            msg = "Faturamento e Emissão realizados com sucesso."
        else:
            q.status = "REJECTED"
            q.error_message = f"HTTP {status_sefaz}: {raw_body}"
            order.status_nfse = ServiceOrderNfseStatus.ERROR
            msg = f"HTTP {status_sefaz}: Emissão não finalizada."

        db.commit()

        return {
            "status": "success", 
            "message": msg, 
            "transaction_id": getattr(transaction, "id", None),
            "status_sefaz": status_sefaz,
            "resposta_bruta": raw_body,
            "xml_enviado": xml_enviado
        }
    else:
        db.commit()
        
    return {"status": "success", "message": msg, "transaction_id": getattr(transaction, "id", None)}

@router.post("/service-orders/bulk/bill")
def bulk_bill_service_orders(
    bulk_req: ServiceOrderBulkBillRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.financial import FinancialTransaction, FinancialInstallment
    from app.models.service import ServiceOrderNfseStatus
    
    orders = db.query(ServiceOrder).options(
        joinedload(ServiceOrder.service),
        joinedload(ServiceOrder.customer)
    ).filter(
        ServiceOrder.id.in_(bulk_req.order_ids),
        ServiceOrder.company_id == current_user.company_id
    ).all()
    
    if not orders:
        raise HTTPException(status_code=404, detail="Nenhuma Ordem de Serviço encontrada.")
        
    for order in orders:
        if order.status != ServiceOrderStatus.COMPLETED:
            raise HTTPException(status_code=400, detail=f"OS #{order.local_id or order.id} não está Concluída.")
        if order.status_nfse not in [ServiceOrderNfseStatus.NOT_ISSUED, ServiceOrderNfseStatus.ERROR]:
            raise HTTPException(status_code=400, detail=f"OS #{order.local_id or order.id} já possui faturamento vinculado.")
    customer_ids = set(order.customer_id for order in orders)
    if len(customer_ids) > 1:
        raise HTTPException(status_code=400, detail="Todas as Ordens agrupadas devem pertencer ao mesmo Cliente.")
        
    sorted_orders = sorted(orders, key=lambda x: (x.execution_date, x.id))
    target_order = sorted_orders[0]
    other_orders = [o for o in sorted_orders if o.id != target_order.id]

    customer_id = target_order.customer_id
    total_negotiated = round(sum(order.negotiated_value for order in sorted_orders), 2)
    category_id = target_order.service.category_id if target_order.service else None
    service_name = target_order.service.name if target_order.service else "Ordem de Serviço"
    
    order_ids_str = ", ".join(f"#{o.local_id or o.id}" for o in sorted_orders)

    # Se houver 2 ou mais O.S., consolida valores e discriminações na O.S. mestre para emitir 1 única NFS-e
    if len(sorted_orders) > 1:
        desc_parts = []
        for o in sorted_orders:
            srv_title = o.service.name if o.service else "Serviço"
            obs = (o.custom_description or "").strip()
            if obs:
                desc_parts.append(f"OS #{o.local_id or o.id} ({srv_title} - R$ {o.negotiated_value:,.2f}): {obs}")
            else:
                desc_parts.append(f"OS #{o.local_id or o.id} ({srv_title} - R$ {o.negotiated_value:,.2f})")
        target_order.custom_description = " | ".join(desc_parts)
        target_order.negotiated_value = total_negotiated

        for o in other_orders:
            o.status = ServiceOrderStatus.CANCELLED
            o.grouped_in_id = target_order.id
            tag = f"[AGRUPADA NA OS #{target_order.local_id or target_order.id}]"
            if not o.custom_description or tag not in o.custom_description:
                o.custom_description = f"{tag} {o.custom_description or ''}".strip()
    
    transaction = FinancialTransaction(
        company_id=current_user.company_id,
        description=f"Faturamento Agrupado OS #{target_order.id} ({order_ids_str}) - {service_name}",
        category_id=category_id,
        type="RECEIVABLE",
        transaction_status="CONFIRMADO",
        total_amount=total_negotiated,
        issue_date=date.today(),
        first_due_date=bulk_req.first_due_date,
        customer_id=customer_id,
        order_id=None
    )
    
    db.add(transaction)
    db.commit()
    db.refresh(transaction)
    
    from dateutil.relativedelta import relativedelta
    
    base_installment = round(total_negotiated / bulk_req.installments_count, 2)
    last_installment = round(total_negotiated - (base_installment * (bulk_req.installments_count - 1)), 2)
    
    for i in range(bulk_req.installments_count):
        amount = last_installment if i == bulk_req.installments_count - 1 else base_installment
        due_d = bulk_req.first_due_date + relativedelta(months=i)
        
        inst = FinancialInstallment(
            transaction_id=transaction.id,
            number=i + 1,
            due_date=due_d,
            amount=amount,
            status="PENDING",
            account_id=bulk_req.account_id
        )
        db.add(inst)
        
    target_order.status_nfse = ServiceOrderNfseStatus.PROCESSING
    db.commit()
        
    msg = "Faturamento agrupado gerado com sucesso."
    if bulk_req.print_point_id:
        from app.models.nfse import NFSeQueue
        new_queue_item = NFSeQueue(
            company_id=current_user.company_id,
            service_order_id=target_order.id,
            print_point_id=bulk_req.print_point_id,
            status="PENDING"
        )
        db.add(new_queue_item)
        db.commit()
        db.refresh(new_queue_item)
        
        import asyncio
        from app.integrators.nfse.factory import NFSeFactory
        
        try:
            client = NFSeFactory.get_provider(current_user.company)
        except ValueError as e:
            q = new_queue_item
            q.status = "REJECTED"
            q.error_message = str(e)
            target_order.status_nfse = ServiceOrderNfseStatus.ERROR
            db.commit()
            return {
                "status": "error",
                "message": str(e),
                "status_sefaz": 400,
                "resposta_bruta": str(e),
                "xml_enviado": ""
            }
            
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
        emit_result = loop.run_until_complete(
            client.emitir_nota(
                target_order,
                target_order.service,
                target_order.customer,
                target_order.customer.addresses[0] if target_order.customer and target_order.customer.addresses else None,
                new_queue_item.print_point
            )
        )
        
        status_sefaz = emit_result.get("status_code", 500)
        raw_body = emit_result.get("raw_body", str(emit_result.get("error", "")))
        xml_enviado = emit_result.get("xml", "")
        
        q = new_queue_item
        if emit_result.get("success"):
            q.status = "SUCCESS"
            q.xml_protocol_id = emit_result.get("protocol_id", "")
            q.nfse_response_json = emit_result.get("response", {})
            q.xml_retorno = xml_enviado
            target_order.status_nfse = ServiceOrderNfseStatus.ISSUED
            if q.print_point:
                q.print_point.current_number += 1
            msg = "Faturamento agrupado e Emissão de NFS-e única realizados com sucesso."
        else:
            q.status = "REJECTED"
            q.error_message = f"HTTP {status_sefaz}: {raw_body}"
            target_order.status_nfse = ServiceOrderNfseStatus.ERROR
            msg = f"HTTP {status_sefaz}: Emissão não finalizada."
            
        db.commit()
        return {
            "status": "success",
            "message": msg,
            "transaction_id": transaction.id,
            "status_sefaz": status_sefaz,
            "resposta_bruta": raw_body,
            "xml_enviado": xml_enviado
        }
    
    return {"status": "success", "message": msg, "transaction_id": transaction.id}

@router.post("/service-orders/bulk/bill-individual")
def bulk_bill_individual_service_orders(
    bulk_req: ServiceOrderBulkBillRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.financial import FinancialTransaction, FinancialInstallment
    from app.models.service import ServiceOrderNfseStatus
    
    orders = db.query(ServiceOrder).options(joinedload(ServiceOrder.service)).filter(
        ServiceOrder.id.in_(bulk_req.order_ids),
        ServiceOrder.company_id == current_user.company_id
    ).all()
    
    if not orders:
        raise HTTPException(status_code=404, detail="Nenhuma Ordem de Serviço encontrada.")
        
    for order in orders:
        if order.status != ServiceOrderStatus.COMPLETED:
            raise HTTPException(status_code=400, detail=f"OS #{order.id} não está Concluída.")
        if order.status_nfse not in [ServiceOrderNfseStatus.NOT_ISSUED, ServiceOrderNfseStatus.ERROR]:
            raise HTTPException(status_code=400, detail=f"OS #{order.id} já possui faturamento vinculado.")
    from dateutil.relativedelta import relativedelta
    
    transaction_ids = []
    
    for order in orders:
        service_name = order.service.name if order.service else "Ordem de Serviço"
        category_id = order.service.category_id if order.service else None
        
        transaction = FinancialTransaction(
            company_id=current_user.company_id,
            description=f"Faturamento OS #{order.id} - {service_name}",
            category_id=category_id,
            type="RECEIVABLE",
            transaction_status="CONFIRMADO",
            total_amount=order.negotiated_value,
            issue_date=date.today(),
            first_due_date=bulk_req.first_due_date,
            customer_id=order.customer_id,
            order_id=None
        )
        db.add(transaction)
        db.flush()
        transaction_ids.append(transaction.id)
        
        base_installment = round(order.negotiated_value / bulk_req.installments_count, 2)
        last_installment = order.negotiated_value - (base_installment * (bulk_req.installments_count - 1))
        
        for i in range(bulk_req.installments_count):
            amount = last_installment if i == bulk_req.installments_count - 1 else base_installment
            due_d = bulk_req.first_due_date + relativedelta(months=i)
            
            inst = FinancialInstallment(
                transaction_id=transaction.id,
                number=i + 1,
                due_date=due_d,
                amount=amount,
                status="PENDING",
                account_id=bulk_req.account_id
            )
            db.add(inst)
            
        order.status_nfse = ServiceOrderNfseStatus.PROCESSING

    msg = f"{len(orders)} faturamentos gerados com sucesso."
    if bulk_req.print_point_id:
        from app.models.nfse import NFSeQueue
        for order in orders:
            new_queue_item = NFSeQueue(
                company_id=current_user.company_id,
                service_order_id=order.id,
                print_point_id=bulk_req.print_point_id,
                status="PENDING"
            )
            db.add(new_queue_item)
        db.commit()
        
        from app.tasks.nfse_worker import process_nfse_queue_jobs
        process_nfse_queue_jobs()
        
        db.expire_all()
        failed_orders = []
        for order in orders:
            db.refresh(order)
            q = db.query(NFSeQueue).filter(NFSeQueue.service_order_id == order.id).order_by(NFSeQueue.id.desc()).first()
            if q and q.status.value == "REJECTED":
                err = q.error_message if q.error_message else "Falha de validação ou Certificado não encontrado"
                failed_orders.append(f"OS #{order.id}: {err}")
        
        if failed_orders:
            raise HTTPException(status_code=400, detail="Faturado, mas com erros na emissão:\n" + "\n".join(failed_orders))
            
        msg = f"{len(orders)} faturamentos agrupados e Emissões realizados com sucesso."
    else:
        db.commit()
        
    return {"status": "success", "message": msg}




from pydantic import BaseModel
from typing import List, Optional
from app.models.print_point import PrintPoint

class BulkIssueRequest(BaseModel):
    order_ids: List[int]
    print_point_id: Optional[int] = None

@router.post("/service-orders/bulk/issue-nf")
def bulk_issue_service_order_nf(
    bulk_req: BulkIssueRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.nfse import NFSeQueue
    from app.models.company import Company
    from app.models.service import ServiceOrderNfseStatus
    
    orders = db.query(ServiceOrder).filter(
        ServiceOrder.id.in_(bulk_req.order_ids), 
        ServiceOrder.company_id == current_user.company_id
    ).all()
    
    if not orders:
        raise HTTPException(status_code=404, detail="Nenhuma Ordem de Serviço encontrada.")
        
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    if not company or not company.nfse_enabled:
        raise HTTPException(status_code=400, detail="Módulo NFS-e Nacional não está ativado nas configurações da empresa.")
        
    print_point_id = bulk_req.print_point_id or company.nfse_default_print_point_id
    if not print_point_id:
        raise HTTPException(status_code=400, detail="Nenhum Ponto de Impressão selecionado ou padrão definido. Configure em Ajustes -> NFS-e.")
        
    point = db.query(PrintPoint).filter(PrintPoint.id == print_point_id, PrintPoint.company_id == company.id).first()
    if not point:
        raise HTTPException(status_code=400, detail="Ponto de Impressão inválido.")
    if not point.is_service:
        raise HTTPException(status_code=400, detail="Ponto de Impressão selecionado é exclusivo para Produtos, não pode emitir NFS-e.")
        
    # Extra check if electronic is required for this action
    if not point.is_electronic:
        raise HTTPException(status_code=400, detail="A emissão Nacional exige um ponto eletrônico.")
        
    import asyncio
    from app.integrators.nfse.factory import NFSeFactory
    from fastapi.responses import JSONResponse
    
    try:
        client = NFSeFactory.get_provider(company)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
    for order in orders:
        if order.status_nfse == ServiceOrderNfseStatus.ISSUED:
            continue
            
        order.status_nfse = ServiceOrderNfseStatus.PROCESSING
        
        new_queue_item = NFSeQueue(
            company_id=company.id,
            service_order_id=order.id,
            print_point_id=print_point_id,
            status="PENDING"
        )
        db.add(new_queue_item)
        db.commit()
        db.refresh(new_queue_item)
        
        emit_result = loop.run_until_complete(
            client.emitir_nota(
                order, 
                order.service, 
                order.customer, 
                order.customer.addresses[0] if order.customer and order.customer.addresses else None, 
                new_queue_item.print_point
            )
        )
        
        status_sefaz = emit_result.get("status_code", 500)
        raw_body = emit_result.get("raw_body", str(emit_result.get("error", "")))
        xml_enviado = emit_result.get("xml", "")

        q = new_queue_item
        if emit_result.get("success"):
            q.status = "SUCCESS"
            q.xml_protocol_id = emit_result.get("protocol_id", "")
            q.nfse_response_json = emit_result.get("response", {})
            q.xml_retorno = xml_enviado
            order.status_nfse = ServiceOrderNfseStatus.ISSUED
            if q.print_point:
                q.print_point.current_number += 1
            db.commit()
        else:
            q.status = "REJECTED"
            q.error_message = f"HTTP {status_sefaz}: {raw_body}"
            order.status_nfse = ServiceOrderNfseStatus.ERROR
            db.commit()
            
            return JSONResponse(status_code=400, content={
                "status_sefaz": status_sefaz,
                "resposta_bruta": raw_body,
                "xml_enviado": xml_enviado,
                "detail": f"Erro na emissão: {status_sefaz}"
            })

    db.commit()
    
    # Se formos processar lote 100% com sucesso, retornamos o primeiro emit_result ou info basica
    return {
        "status": "success", 
        "message": f"{len(orders)} notas emitidas com sucesso."
    }

class CancelNfseRequest(BaseModel):
    codigo_cancelamento: str
    motivo: str

@router.post("/service-orders/{order_id}/nfse/cancel")
def cancel_service_order_nfse(
    order_id: int,
    req: CancelNfseRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.service import ServiceOrderNfseStatus
    from app.models.nfse import NFSeQueue
    from app.integrators.nfse.factory import NFSeFactory
    import asyncio
    
    order = db.query(ServiceOrder).filter(
        ServiceOrder.id == order_id,
        ServiceOrder.company_id == current_user.company_id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Ordem de Serviço não encontrada.")
    
    if order.status_nfse != ServiceOrderNfseStatus.ISSUED:
        raise HTTPException(status_code=400, detail="Apenas notas Emitidas podem ser canceladas.")
        
    nfse_queue = db.query(NFSeQueue).filter(
        NFSeQueue.service_order_id == order.id,
        NFSeQueue.status == "SUCCESS"
    ).order_by(NFSeQueue.id.desc()).first()
    
    if not nfse_queue or not nfse_queue.xml_protocol_id:
        raise HTTPException(status_code=400, detail="Chave de Acesso da NFS-e não encontrada para realizar o cancelamento.")
        
    try:
        client = NFSeFactory.get_provider(order.company)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
        
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
    chave_acesso = nfse_queue.xml_protocol_id
    result = loop.run_until_complete(
        client.cancelar_nota(chave_acesso, req.codigo_cancelamento, req.motivo)
    )
    
    if result.get("success"):
        order.status_nfse = "Cancelado"  # Se existir no Enum, ou trataremos pelo Cancelado na transaction
        # actually, ServiceOrderNfseStatus only has NOT_ISSUED, PROCESSING, ISSUED, ERROR.
        # Sefin cancels the bill, but the OS can revert its nfse back to NOT_ISSUED or ERROR
        order.status_nfse = ServiceOrderNfseStatus.ERROR # Temporary representation until we add CANCELLED
        
        # update financial transaction to CANCELLED if we want
        from app.models.financial import FinancialTransaction
        tx = db.query(FinancialTransaction).filter(
            FinancialTransaction.description.like(f"%OS #{order.id}%"),
            FinancialTransaction.company_id == current_user.company_id
        ).first()
        if tx:
            tx.transaction_status = "CANCELADO"
            for installment in tx.installments:
                installment.status = "CANCELLED"
                
        # save the cancel context
        nfse_queue.error_message = f"CANCELADA. Motivo: {req.codigo_cancelamento} - {req.motivo}"
        db.commit()
        return {"status": "success", "message": "NFS-e Cancelada com sucesso na Sefin Nacional.", "response": result.get("response")}
    else:
        raise HTTPException(status_code=400, detail=f"Erro ao cancelar NFS-e: {result.get('error')}")

@router.get("/service-orders/{order_id}/nfse/consult")
def consult_service_order_nfse(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.nfse import NFSeQueue
    from app.integrators.nfse.factory import NFSeFactory
    from app.models.service import ServiceOrderNfseStatus
    import asyncio
    
    order = db.query(ServiceOrder).filter(
        ServiceOrder.id == order_id,
        ServiceOrder.company_id == current_user.company_id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Ordem de Serviço não encontrada.")
        
    nfse_queue = db.query(NFSeQueue).filter(
        NFSeQueue.service_order_id == order.id,
        NFSeQueue.status.in_(["SUCCESS", "PROCESSING"])
    ).order_by(NFSeQueue.id.desc()).first()
    
    if not nfse_queue or not nfse_queue.xml_protocol_id:
        raise HTTPException(status_code=400, detail="Chave de Acesso/Protocolo não encontrada para consulta.")
        
    try:
        client = NFSeFactory.get_provider(order.company)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
        
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
    protocol_dps = nfse_queue.xml_protocol_id
    # Se for DPS 45 posicoes, é chave, senao é protocolo
    if protocol_dps and len(protocol_dps) >= 50:
        result = loop.run_until_complete(
            client.consultar_nota_por_chave(protocol_dps)
        )
    else:
        result = loop.run_until_complete(
            client.consultar_dps_por_protocolo(protocol_dps)
        )
    
    if result.get("success"):
        data = result.get("response", {})
        cancelado = result.get("is_cancelled", False)
        
        message_ret = "NFS-e Consultado"
        if cancelado and order.status_nfse != ServiceOrderNfseStatus.ERROR:
            # Auto-sync
            from app.models.service import ServiceOrderStatus
            from app.models.financial import FinancialTransaction
            
            order.status_nfse = ServiceOrderNfseStatus.ERROR
            nfse_queue.error_message = "Sincronizado via Consulta: Nota marcada como CANCELADA na base Federal."
            order.status = ServiceOrderStatus.CANCELLED
            
            txs = db.query(FinancialTransaction).filter(
                FinancialTransaction.description.like(f"%OS #{order.id}%"),
                FinancialTransaction.company_id == current_user.company_id
            ).all()
            for tx in txs:
                tx.transaction_status = "CANCELADO"
                for installment in tx.installments:
                    installment.status = "CANCELLED"
                    
            db.commit()
            message_ret = "NFS-e Cancelada! Venda Cronuz e Financeiro foram estornados automaticamente."
            
        return {"status": "success", "message": message_ret, "data": data, "xml_legivel": result.get("xml_legivel", ""), "situacao": result.get("status_serpro"), "is_cancelado": cancelado}
    else:
        print(f"SEFIN NA CONSULTA ERROU: {result}")
        raise HTTPException(status_code=400, detail=f"Erro na consulta: {result.get('error')}")

@router.post("/service-orders/{order_id}/nfse/sync")
def sync_service_order_nfse_status(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.nfse import NFSeQueue
    from app.models.service import ServiceOrderNfseStatus, ServiceOrderStatus
    from app.integrators.nfse.factory import NFSeFactory
    from app.models.financial import FinancialTransaction
    import asyncio
    
    order = db.query(ServiceOrder).filter(
        ServiceOrder.id == order_id,
        ServiceOrder.company_id == current_user.company_id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Ordem de Serviço não encontrada.")
        
    nfse_queue = db.query(NFSeQueue).filter(
        NFSeQueue.service_order_id == order.id,
        NFSeQueue.status.in_(["SUCCESS", "PROCESSING"])
    ).order_by(NFSeQueue.id.desc()).first()
    
    if not nfse_queue or not nfse_queue.xml_protocol_id:
        raise HTTPException(status_code=400, detail="Chave de Acesso/Protocolo não encontrada para consulta.")
        
    try:
        client = NFSeFactory.get_provider(order.company)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
        
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
    protocol_dps = nfse_queue.xml_protocol_id
    if protocol_dps and len(protocol_dps) >= 50:
        result = loop.run_until_complete(client.consultar_nota_por_chave(protocol_dps))
    else:
        result = loop.run_until_complete(client.consultar_dps_por_protocolo(protocol_dps))
        
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=f"Erro na consulta com Serpro/Sefin Nacional: {result.get('error')}")
        
    data = result.get("response", {})
    cancelado = result.get("is_cancelled", False)
    
    if cancelado:
        # 1. Update NFSe status
        order.status_nfse = ServiceOrderNfseStatus.ERROR
        nfse_queue.error_message = "Sincronizado: Nota marcada como CANCELADA na base."
        
        # 2. Cancel Service Order
        order.status = ServiceOrderStatus.CANCELLED
        
        # 3. Cancel Financial Transactions associated through description pattern
        txs = db.query(FinancialTransaction).filter(
            FinancialTransaction.description.like(f"%OS #{order.id}%"),
            FinancialTransaction.company_id == current_user.company_id
        ).all()
        for tx in txs:
            tx.transaction_status = "CANCELADO"
            for installment in tx.installments:
                installment.status = "CANCELLED"
                
        db.commit()
        return {"status": "success", "message": "Ordem de Serviço, NFS-e e Faturamento cancelados via Sincronização Sefin"}
    else:
        return {"status": "success", "message": "Nenhuma alteração de status detectada. O Governo não acusou cancelamento."}

@router.get("/service-orders/{order_id}/details")
def get_service_order_details(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from sqlalchemy.orm import joinedload
    order = db.query(ServiceOrder).options(
        joinedload(ServiceOrder.customer),
        joinedload(ServiceOrder.service)
    ).filter(
        ServiceOrder.id == order_id,
        ServiceOrder.company_id == current_user.company_id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Service Order not found")
        
    from app.models.nfse import NFSeQueue
    from app.models.financial import FinancialTransaction
    
    nfse_history = db.query(NFSeQueue).filter(NFSeQueue.service_order_id == order.id).order_by(NFSeQueue.created_at.desc()).all()
    txs = db.query(FinancialTransaction).filter(
        FinancialTransaction.description.op('~')(f'OS #' + str(order.id) + r'(\s|\)|,|$)'),
        FinancialTransaction.company_id == current_user.company_id
    ).all()
    
    from app.schemas.service import ServiceOrderResponse
    resp = ServiceOrderResponse.model_validate(order).model_dump()
    resp["customer"] = {"id": order.customer.id, "name": order.customer.name, "document_number": order.customer.document, "email": order.customer.email, "billing_emails": order.customer.billing_emails} if order.customer else None
    resp["service_details"] = {"id": order.service.id, "name": order.service.name} if order.service else None
    
    resp["txs"] = [
        {
            "id": tx.id,
            "status": tx.transaction_status,
            "amount": tx.total_amount,
            "installments_count": len(tx.installments),
            "installments": [
                {
                    "id": inst.id,
                    "number": inst.number,
                    "amount": inst.amount,
                    "due_date": inst.due_date.isoformat() if inst.due_date else None,
                    "status": inst.status,
                    "bank_slip_pdf_url": inst.bank_slip_pdf_url,
                    "bank_slip_nosso_numero": inst.bank_slip_nosso_numero,
                    "is_conciliated": inst.is_conciliated
                } for inst in tx.installments
            ]
        } for tx in txs
    ]
    
    resp["nfse_history"] = [
        {
            "id": q.id,
            "status": q.status,
            "xml_protocol_id": q.xml_protocol_id,
            "pdf_url_link": q.pdf_url_link,
            "error_message": q.error_message,
            "created_at": q.created_at.isoformat() if q.created_at else None
        } for q in nfse_history
    ]
    
    return {"status": "success", "data": resp}

@router.post("/service-orders/{order_id}/cancel-local")
def cancel_local_service_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    order = db.query(ServiceOrder).filter(
        ServiceOrder.id == order_id, 
        ServiceOrder.company_id == current_user.company_id
    ).first()
    if not order:
        raise HTTPException(status_code=404, detail="Service Order not found")
        
    from app.models.service import ServiceOrderNfseStatus
    if order.status_nfse in [ServiceOrderNfseStatus.ISSUED, ServiceOrderNfseStatus.PROCESSING]:
        raise HTTPException(status_code=400, detail="Esta ordem é eletrônica e possui trâmite Sefaz ativo, deve ser cancelada adequadamente pelo Governo, não localmente.")
        
    from app.models.service import ServiceOrderStatus
    from app.models.financial import FinancialTransaction
    
    if order.status == ServiceOrderStatus.CANCELLED:
        return {"status": "success", "message": "O.S já estava cancelada localmente."}
        
    order.status = ServiceOrderStatus.CANCELLED
    
    txs = db.query(FinancialTransaction).filter(
        FinancialTransaction.description.like(f"%OS #{order.id}%"),
        FinancialTransaction.company_id == current_user.company_id
    ).all()
    for tx in txs:
        tx.transaction_status = "CANCELADO"
        for installment in tx.installments:
            installment.status = "CANCELLED"
            
    db.commit()
    return {"status": "success", "message": "Ordem avulsa e faturamento cancelados com sucesso localmente."}

@router.post("/service-orders/bulk/delete")
def bulk_delete_service_orders(
    bulk_req: ServiceOrderBulkDeleteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.service import ServiceOrderNfseStatus
    from app.models.financial import FinancialTransaction
    
    orders = db.query(ServiceOrder).filter(
        ServiceOrder.id.in_(bulk_req.order_ids),
        ServiceOrder.company_id == current_user.company_id
    ).all()
    
    if not orders:
        raise HTTPException(status_code=404, detail="Nenhuma Ordem de Serviço encontrada.")
        
    for order in orders:
        if order.status_nfse in [ServiceOrderNfseStatus.ISSUED, ServiceOrderNfseStatus.PROCESSING]:
            raise HTTPException(status_code=400, detail=f"OS #{order.id} possui processamento fiscal ativo e não pode ser excluída.")
            
        has_financials = db.query(FinancialTransaction).filter(
            FinancialTransaction.company_id == current_user.company_id,
            FinancialTransaction.description.like(f"%OS #{order.id}%"),
            FinancialTransaction.transaction_status != "CANCELADO"
        ).first()
        
        if has_financials:
            raise HTTPException(status_code=400, detail=f"OS #{order.id} possui faturamento atrelado. Cancele-o primeiro.")
            
        db.delete(order)
        
    db.commit()
    return {"status": "success", "message": f"{len(orders)} Ordens de Serviço excluídas"}

from pydantic import BaseModel

class SendEmailRequest(BaseModel):
    subject: str
    body: str
    to_emails: str
    attach_invoice: bool = False
    attach_boletos: bool = False

@router.post("/services/orders/{order_id}/send-email", response_model=dict)
async def send_service_order_email(
    order_id: int,
    payload: SendEmailRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.company_settings import CompanySettings
    from app.core.email import send_smtp_email
    import os
    import base64
    
    order = db.query(ServiceOrder).filter(
        ServiceOrder.id == order_id, 
        ServiceOrder.company_id == current_user.company_id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Ordem de Serviço não encontrada.")
        
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    
    if not settings or not settings.smtp_host or not settings.smtp_username:
        raise HTTPException(status_code=400, detail="Configurações de SMTP não definidas para esta empresa.")
        
    customer = order.customer
    if not payload.to_emails:
        raise HTTPException(status_code=400, detail="Nenhum destinatário informado para o e-mail.")
        
    attachments = []
    
    if payload.attach_invoice and order.invoice_pdf_url:
        local_path_suffix = order.invoice_pdf_url.replace("/uploads/", "", 1)
        from app.api.upload import UPLOADS_DIR
        local_pdf_path = UPLOADS_DIR / local_path_suffix
        
        if local_pdf_path.exists():
            with open(local_pdf_path, "rb") as f:
                pdf_content = f.read()
            attachments.append({
                "filename": f"Nota_Fiscal_OS_{order.local_id}.pdf",
                "content": pdf_content,
                "maintype": "application",
                "subtype": "pdf"
            })
            
    if payload.attach_boletos:
        from app.api.billing_portal import _find_transactions_for_order
        transactions = _find_transactions_for_order(db, order, current_user.company_id)
        
        if transactions:
            from app.integrators.inter_client import BancoInterClient
            inter_client = None
            if settings.inter_enabled and ((settings.inter_cert_path and settings.inter_key_path) or (settings.inter_cert_content and settings.inter_key_content)):
                inter_client = BancoInterClient(
                    client_id=settings.inter_client_id,
                    client_secret=settings.inter_client_secret,
                    cert_path=settings.inter_cert_path,
                    key_path=settings.inter_key_path,
                    cert_content=settings.inter_cert_content,
                    key_content=settings.inter_key_content,
                    sandbox=settings.inter_sandbox,
                    api_version=settings.inter_api_version
                )
                
            for tx in transactions:
                for inst in tx.installments:
                    if getattr(inst, "bank_slip_pdf_url", None):
                        from app.api.upload import UPLOADS_DIR
                        local_path_suffix = inst.bank_slip_pdf_url.replace("/uploads/", "", 1)
                        local_pdf_path = UPLOADS_DIR / local_path_suffix
                        if local_pdf_path.exists():
                            with open(local_pdf_path, "rb") as f:
                                pdf_bytes = f.read()
                            attachments.append({
                                "filename": f"Boleto_{inst.number or 1}_OS_{order.local_id or order.id}.pdf",
                                "content": pdf_bytes,
                                "maintype": "application",
                                "subtype": "pdf"
                            })
                            continue
                    if inst.bank_slip_nosso_numero and inter_client:
                        try:
                            nosso_numero = inst.bank_slip_nosso_numero
                            if nosso_numero.startswith("V3_REQ|"):
                                parts = nosso_numero.split("|")
                                target_id = parts[1] if len(parts) >= 2 else nosso_numero
                            else:
                                target_id = nosso_numero
                                
                            pdf_base64 = inter_client.get_boleto_pdf(target_id)
                            if pdf_base64:
                                pdf_bytes = base64.b64decode(pdf_base64)
                                attachments.append({
                                    "filename": f"Boleto_{inst.number or 1}_OS_{order.local_id or order.id}.pdf",
                                    "content": pdf_bytes,
                                    "maintype": "application",
                                    "subtype": "pdf"
                                })
                        except Exception as e:
                            print(f"Erro ao baixar boleto {inst.id}: {str(e)}")
                            pass
                            
    import uuid
    import json
    from app.api.billing_portal import (
        create_billing_token,
        resolve_public_urls,
        build_trackable_billing_email_html,
        build_trackable_billing_email_plain,
    )
    from app.models.company import Company

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    company_display_name = (company.name if company else "Financeiro").strip()

    tracking_id = uuid.uuid4().hex[:12]
    portal_token = create_billing_token("os", order.id, order.company_id, tracking_id=tracking_id)
    front_base, api_base = resolve_public_urls(request)
    portal_url = f"{front_base}/public/fatura/{portal_token}"
    pixel_url = f"{api_base}/public/billing-track/{portal_token}/pixel.gif"

    val_fmt = f"R$ {float(order.negotiated_value or 0.0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    ref_label = f"OS #{order.local_id or order.id}"

    html_body = build_trackable_billing_email_html(
        raw_body_text=payload.body,
        portal_url=portal_url,
        pixel_url=pixel_url,
        company_name=company_display_name,
        reference_label=ref_label,
        total_formatted=val_fmt,
    )
    plain_body = build_trackable_billing_email_plain(
        raw_body_text=payload.body,
        portal_url=portal_url,
        reference_label=ref_label,
        total_formatted=val_fmt,
    )
    brevo_custom_header = json.dumps({
        "entity_type": "os",
        "entity_id": order.id,
        "company_id": order.company_id,
        "tracking_id": tracking_id,
    })

    try:
        message_id = send_smtp_email(
            smtp_host=settings.smtp_host,
            smtp_port=settings.smtp_port,
            smtp_username=settings.smtp_username,
            smtp_password=settings.smtp_password,
            smtp_from=settings.smtp_from_email or settings.smtp_username,
            to_email=payload.to_emails,
            subject=payload.subject,
            html_content=html_body,
            use_ssl=settings.smtp_use_ssl,
            bcc_email=settings.smtp_bcc_email,
            attachments=attachments,
            sender_name=f"{company_display_name} - Financeiro",
            plain_text=plain_body,
            custom_headers={"X-Mailin-custom": brevo_custom_header},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao enviar o e-mail: {str(e)}")
        
    from datetime import datetime
    import copy
    from sqlalchemy.orm.attributes import flag_modified
    
    now = datetime.utcnow()
    order.email_sent_at = now
    
    current_logs = copy.deepcopy(order.email_logs) if order.email_logs else []
    current_logs.append({
        "sent_at": now.isoformat(),
        "to": payload.to_emails,
        "subject": payload.subject,
        "user": current_user.name,
        "status": "SENT",
        "tracking_id": tracking_id,
        "message_id": message_id,
        "portal_url": portal_url,
        "attachments_count": len(attachments),
    })
    order.email_logs = current_logs
    flag_modified(order, "email_logs")
    
    try:
        db.commit()
    except Exception as e:
        db.rollback()
        
    return {
        "message": "E-mail enviado com sucesso.",
        "tracking_id": tracking_id,
        "portal_url": portal_url,
        "message_id": message_id,
    }


@router.post("/service-orders/{order_id}/split")
def split_service_order(
    order_id: int,
    payload: ServiceOrderSplitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    # 1. Fetch the original service order
    original = db.query(ServiceOrder).filter(
        ServiceOrder.id == order_id,
        ServiceOrder.company_id == current_user.company_id
    ).first()

    if not original:
        raise HTTPException(status_code=404, detail="Ordem de Serviço não encontrada.")

    # 2. Check if NFSe has already been issued
    if original.status_nfse in [ServiceOrderNfseStatus.ISSUED, ServiceOrderNfseStatus.PROCESSING]:
        raise HTTPException(
            status_code=400,
            detail="Não é possível dividir um serviço que já possui nota fiscal emitida ou em processamento."
        )

    # 3. Validate split items
    if len(payload.splits) < 2:
        raise HTTPException(
            status_code=400,
            detail="É necessário especificar pelo menos duas divisões para dividir um serviço."
        )

    # 4. Check the sum of values matches the original (allowing minor delta)
    total_splits_value = sum(item.negotiated_value for item in payload.splits)
    if abs(total_splits_value - original.negotiated_value) > 0.02:
        raise HTTPException(
            status_code=400,
            detail=f"A soma dos valores das divisões (R$ {total_splits_value:.2f}) deve ser igual ao valor original do serviço (R$ {original.negotiated_value:.2f})."
        )

    from sqlalchemy import func
    # 5. Apply the first split to the original service order
    first_split = payload.splits[0]
    original.negotiated_value = first_split.negotiated_value
    original.execution_date = first_split.execution_date
    if first_split.custom_description:
        original.custom_description = first_split.custom_description
    
    db.flush()

    new_orders = [original]

    # 6. Insert the remaining splits as new ServiceOrders
    for split_item in payload.splits[1:]:
        max_so_local_id = db.query(func.max(ServiceOrder.local_id)).filter(
            ServiceOrder.company_id == current_user.company_id
        ).scalar() or 0
        so_local_id = max_so_local_id + 1

        new_so = ServiceOrder(
            local_id=so_local_id,
            company_id=original.company_id,
            customer_id=original.customer_id,
            service_id=original.service_id,
            negotiated_value=split_item.negotiated_value,
            custom_description=split_item.custom_description or original.custom_description,
            execution_date=split_item.execution_date,
            status=original.status,
            status_nfse=original.status_nfse,
            proposal_id=original.proposal_id,
            is_recurrent=original.is_recurrent,
            recurrence_end_date=original.recurrence_end_date
        )
        db.add(new_so)
        db.flush()
        new_orders.append(new_so)

    db.commit()

    return {
        "status": "success",
        "message": f"Serviço desmembrado em {len(payload.splits)} partes com sucesso.",
        "service_order_ids": [o.id for o in new_orders]
    }


@router.post("/service-orders/group")
def group_service_orders(
    payload: ServiceOrderGroupRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Agrupa múltiplas Ordens de Serviço do mesmo cliente, consolidando valores e observações.
    As O.S. absorvidas são marcadas como Canceladas com rastreabilidade auditável.
    """
    if len(payload.order_ids) < 2:
        raise HTTPException(
            status_code=400,
            detail="É necessário selecionar pelo menos duas Ordens de Serviço para agrupar."
        )

    orders = db.query(ServiceOrder).options(
        joinedload(ServiceOrder.service),
        joinedload(ServiceOrder.customer)
    ).filter(
        ServiceOrder.id.in_(payload.order_ids),
        ServiceOrder.company_id == current_user.company_id
    ).all()

    if len(orders) != len(payload.order_ids):
        raise HTTPException(status_code=404, detail="Uma ou mais Ordens de Serviço não foram encontradas.")

    # 1. Valida se todas pertencem ao mesmo cliente
    customer_ids = {o.customer_id for o in orders}
    if len(customer_ids) > 1:
        raise HTTPException(
            status_code=400,
            detail="Não é possível agrupar Ordens de Serviço de clientes diferentes."
        )

    # 2. Valida segurança fiscal e contábil
    for o in orders:
        if o.status_nfse in [ServiceOrderNfseStatus.ISSUED, ServiceOrderNfseStatus.PROCESSING]:
            raise HTTPException(
                status_code=400,
                detail=f"A O.S. #{o.local_id or o.id} já possui nota fiscal emitida ou em processamento e não pode ser agrupada."
            )
        if o.status == ServiceOrderStatus.CANCELLED:
            raise HTTPException(
                status_code=400,
                detail=f"A O.S. #{o.local_id or o.id} está Cancelada e não pode ser agrupada."
            )

    # 3. Determina O.S. mestre
    target_order = None
    if payload.target_order_id:
        target_order = next((o for o in orders if o.id == payload.target_order_id), None)
    if not target_order:
        sorted_orders = sorted(orders, key=lambda x: (x.execution_date, x.id))
        target_order = sorted_orders[0]

    other_orders = [o for o in orders if o.id != target_order.id]

    # Se alguma das O.S. agrupadas já estava Concluída, mantém a O.S. mestre como Concluída
    if any(o.status == ServiceOrderStatus.COMPLETED for o in orders):
        target_order.status = ServiceOrderStatus.COMPLETED

    # 4. Soma dos valores negociados
    total_value = sum(o.negotiated_value for o in orders)

    # 5. Composição de observação descritiva
    if payload.custom_description and payload.custom_description.strip():
        new_description = payload.custom_description.strip()
    else:
        desc_parts = []
        for o in orders:
            srv_title = o.service.name if o.service else "Serviço"
            obs = (o.custom_description or "").strip()
            if obs:
                desc_parts.append(f"OS #{o.local_id or o.id} ({srv_title} - R$ {o.negotiated_value:,.2f}): {obs}")
            else:
                desc_parts.append(f"OS #{o.local_id or o.id} ({srv_title} - R$ {o.negotiated_value:,.2f})")
        new_description = " | ".join(desc_parts)

    target_order.negotiated_value = round(total_value, 2)
    if payload.execution_date:
        target_order.execution_date = payload.execution_date
    target_order.custom_description = new_description

    # 6. Rastreabilidade nas O.S. absorvidas
    for o in other_orders:
        o.status = ServiceOrderStatus.CANCELLED
        o.grouped_in_id = target_order.id
        tag = f"[AGRUPADA NA OS #{target_order.local_id or target_order.id}]"
        if not o.custom_description or tag not in o.custom_description:
            o.custom_description = f"{tag} {o.custom_description or ''}".strip()

    db.commit()
    db.refresh(target_order)

    return {
        "status": "success",
        "message": f"{len(orders)} Ordens de Serviço agrupadas com sucesso na OS #{target_order.local_id or target_order.id}.",
        "target_order_id": target_order.id,
        "target_local_id": target_order.local_id,
        "total_value": target_order.negotiated_value,
        "custom_description": target_order.custom_description
    }


@router.get("/service-orders/pending-by-customer/{customer_id:int}")
def get_pending_orders_by_customer(
    customer_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Retorna as O.S. pendentes e não faturadas de um determinado cliente para permitir
    ao usuário agrupar/somar projeções de serviços durante a criação.
    """
    orders = db.query(ServiceOrder).options(
        joinedload(ServiceOrder.service)
    ).filter(
        ServiceOrder.company_id == current_user.company_id,
        ServiceOrder.customer_id == customer_id,
        ServiceOrder.status.in_([ServiceOrderStatus.PENDING, ServiceOrderStatus.IN_PROGRESS]),
        ServiceOrder.status_nfse.in_([ServiceOrderNfseStatus.NOT_ISSUED, ServiceOrderNfseStatus.ERROR])
    ).order_by(ServiceOrder.execution_date.asc(), ServiceOrder.id.asc()).all()

    return [
        {
            "id": o.id,
            "local_id": o.local_id,
            "service_name": o.service.name if o.service else "Serviço",
            "negotiated_value": o.negotiated_value,
            "execution_date": str(o.execution_date) if o.execution_date else None,
            "custom_description": o.custom_description,
            "status": o.status.value if hasattr(o.status, 'value') else str(o.status),
            "status_nfse": o.status_nfse.value if hasattr(o.status_nfse, 'value') else str(o.status_nfse)
        }
        for o in orders
    ]


def _build_services_by_customer_data(
    company_id: int,
    start_date: Optional[date],
    end_date: Optional[date],
    customer_id: Optional[int],
    status: Optional[str],
    db: Session
):
    """Helper que agrupa os dados de serviços por cliente correlacionando pagamentos."""
    from app.models.customer import Customer
    from app.models.financial import FinancialTransaction, FinancialInstallment, FinancialAccount

    query = db.query(ServiceOrder).options(
        joinedload(ServiceOrder.service),
        joinedload(ServiceOrder.customer)
    ).filter(
        ServiceOrder.company_id == company_id
    )

    if customer_id:
        query = query.filter(ServiceOrder.customer_id == customer_id)
    if start_date:
        query = query.filter(ServiceOrder.execution_date >= start_date)
    if end_date:
        query = query.filter(ServiceOrder.execution_date <= end_date)
    if status:
        query = query.filter(ServiceOrder.status == status)

    orders = query.order_by(ServiceOrder.customer_id, ServiceOrder.execution_date.asc(), ServiceOrder.id.asc()).all()

    # Prepara mapa de pagamentos para O.S. faturadas/concluídas
    completed_order_ids = [o.id for o in orders if o.status == ServiceOrderStatus.COMPLETED]
    payments_map = {}
    if completed_order_ids:
        # Busca transações financeiras vinculadas a essas OSs
        # Padrão: "Faturamento OS #{order.id}" ou customer_id + data
        ft_query = db.query(
            FinancialTransaction.id,
            FinancialTransaction.description,
            FinancialInstallment.payment_date,
            FinancialInstallment.amount_paid,
            FinancialInstallment.status,
            FinancialAccount.name.label("account_name")
        ).join(
            FinancialInstallment, FinancialInstallment.transaction_id == FinancialTransaction.id
        ).outerjoin(
            FinancialAccount, FinancialInstallment.account_id == FinancialAccount.id
        ).filter(
            FinancialTransaction.company_id == company_id,
            FinancialInstallment.status == "PAID"
        ).all()

        for row in ft_query:
            desc = row.description or ""
            for o_id in completed_order_ids:
                if f"OS #{o_id}" in desc or f"OS {o_id}" in desc:
                    dt_str = row.payment_date.strftime("%d/%m/%Y") if row.payment_date else None
                    payments_map[o_id] = {
                        "payment_date": dt_str,
                        "account_name": row.account_name or "Caixa/Banco",
                        "amount_paid": row.amount_paid
                    }
                    break

    # Agrupa por cliente
    customer_dict = {}
    for o in orders:
        c_id = o.customer_id
        if c_id not in customer_dict:
            c_name = o.customer.name if o.customer else "Sem Cliente"
            c_doc = (o.customer.document or "") if o.customer else ""
            customer_dict[c_id] = {
                "customer_id": c_id,
                "customer_name": c_name,
                "customer_document": c_doc,
                "total_previsto": 0.0,
                "total_concluido": 0.0,
                "total_cliente": 0.0,
                "items": []
            }

        st_val = o.status.value if hasattr(o.status, 'value') else str(o.status)
        val = float(o.negotiated_value or 0.0)

        pay_info = payments_map.get(o.id, {})
        pay_date = pay_info.get("payment_date")
        acc_name = pay_info.get("account_name")

        if st_val == "Concluido":
            customer_dict[c_id]["total_concluido"] += val
        elif st_val in ["Pendente", "Em Execucao"]:
            customer_dict[c_id]["total_previsto"] += val
        customer_dict[c_id]["total_cliente"] += val

        customer_dict[c_id]["items"].append({
            "id": o.id,
            "local_id": o.local_id,
            "service_name": o.service.name if o.service else "Serviço",
            "execution_date": o.execution_date.strftime("%d/%m/%Y") if o.execution_date else "-",
            "status": st_val,
            "status_nfse": o.status_nfse.value if hasattr(o.status_nfse, 'value') else str(o.status_nfse),
            "negotiated_value": val,
            "payment_date": pay_date,
            "account_name": acc_name,
            "custom_description": o.custom_description or ""
        })

    return list(customer_dict.values())


@router.get("/service-orders/reports/by-customer")
def get_services_report_by_customer(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    customer_id: Optional[int] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Retorna dados estruturados de serviços agrupados por cliente para visualização em tela."""
    groups = _build_services_by_customer_data(
        company_id=current_user.company_id,
        start_date=start_date,
        end_date=end_date,
        customer_id=customer_id,
        status=status,
        db=db
    )

    grand_total_previsto = sum(g["total_previsto"] for g in groups)
    grand_total_concluido = sum(g["total_concluido"] for g in groups)
    grand_total_geral = sum(g["total_cliente"] for g in groups)

    return {
        "groups": groups,
        "grand_total_previsto": grand_total_previsto,
        "grand_total_concluido": grand_total_concluido,
        "grand_total_geral": grand_total_geral,
        "total_customers": len(groups)
    }


@router.get("/service-orders/reports/by-customer/export")
def export_services_report_by_customer(
    format: str = Query("excel", pattern="^(excel|pdf)$"),
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    customer_id: Optional[int] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Exporta o relatório de serviços por cliente em formato Excel (.xlsx) ou PDF (.pdf)."""
    from app.services.services_exports import export_services_by_customer_excel, export_services_by_customer_pdf
    from app.models.company import Company

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    company_name = company.name if company else "Cronuz"

    groups = _build_services_by_customer_data(
        company_id=current_user.company_id,
        start_date=start_date,
        end_date=end_date,
        customer_id=customer_id,
        status=status,
        db=db
    )

    period_parts = []
    if start_date:
        period_parts.append(f"De {start_date.strftime('%d/%m/%Y')}")
    if end_date:
        period_parts.append(f"Até {end_date.strftime('%d/%m/%Y')}")
    period_label = " - ".join(period_parts) if period_parts else "Geral (Todos os Períodos)"

    now_str = datetime.now().strftime("%Y%m%d_%H%M")
    if format == "excel":
        buffer = export_services_by_customer_excel(
            customer_groups=groups,
            company_name=company_name,
            period_label=period_label
        )
        filename = f"Relatorio_Servicos_Por_Cliente_{now_str}.xlsx"
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        buffer = export_services_by_customer_pdf(
            customer_groups=groups,
            company_name=company_name,
            period_label=period_label
        )
        filename = f"Relatorio_Servicos_Por_Cliente_{now_str}.pdf"
        media_type = "application/pdf"

    return StreamingResponse(
        buffer,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@router.get("/service-orders/projection-chart")
def get_service_orders_projection_chart(
    year: Optional[int] = Query(None, description="Ano de referência (ex: 2026). Se omitido, usa o ano corrente."),
    customer_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Retorna histórico e projeção dos 12 meses do ano selecionado (Jan a Dez),
    além do comparativo do mesmo mês no ano anterior (YoY), para permitir
    análise de projeção de serviços e meta de faturamento.
    """
    from dateutil.relativedelta import relativedelta
    from sqlalchemy import func, case, and_
    import calendar

    PT_MONTHS = ["", "Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]

    today = date.today()
    target_year = year if year else today.year
    current_year_month_key = today.strftime("%Y-%m")

    # Início e fim do ano selecionado: 01/01/{target_year} até 31/12/{target_year}
    start_date = date(target_year, 1, 1)
    end_date = date(target_year, 12, 31)

    # Início e fim do ano anterior: 01/01/{target_year - 1} até 31/12/{target_year - 1}
    prev_start_date = date(target_year - 1, 1, 1)
    prev_end_date = date(target_year - 1, 12, 31)

    # Coleta os anos disponíveis no banco de dados para o dropdown no frontend
    years_query = db.query(
        func.distinct(func.extract('year', ServiceOrder.execution_date))
    ).filter(
        ServiceOrder.company_id == current_user.company_id,
        ServiceOrder.execution_date.isnot(None)
    ).all()
    
    available_years = sorted(list({int(y[0]) for y in years_query if y[0] is not None} | {today.year, target_year, target_year + 1}))

    # Helper de agregação SQL por mês
    month_col = func.to_char(ServiceOrder.execution_date, 'YYYY-MM')

    def query_period_stats(dt_start: date, dt_end: date):
        q = db.query(
            month_col.label("month_key"),
            func.sum(case((ServiceOrder.status == ServiceOrderStatus.COMPLETED, ServiceOrder.negotiated_value), else_=0.0)).label("total_completed"),
            func.sum(case((ServiceOrder.status.in_([ServiceOrderStatus.PENDING, ServiceOrderStatus.IN_PROGRESS]), ServiceOrder.negotiated_value), else_=0.0)).label("total_pending"),
            func.sum(case((and_(ServiceOrder.status == ServiceOrderStatus.CANCELLED, ServiceOrder.grouped_in_id.is_(None)), ServiceOrder.negotiated_value), else_=0.0)).label("total_cancelled"),
            func.sum(case((ServiceOrder.grouped_in_id.is_(None), ServiceOrder.negotiated_value), else_=0.0)).label("total_all"),
            func.count(case((ServiceOrder.status == ServiceOrderStatus.COMPLETED, 1))).label("count_completed"),
            func.count(case((ServiceOrder.status.in_([ServiceOrderStatus.PENDING, ServiceOrderStatus.IN_PROGRESS]), 1))).label("count_pending"),
            func.count(case((ServiceOrder.grouped_in_id.is_(None), 1))).label("count_total")
        ).filter(
            ServiceOrder.company_id == current_user.company_id,
            ServiceOrder.execution_date >= dt_start,
            ServiceOrder.execution_date <= dt_end
        )
        if customer_id:
            q = q.filter(ServiceOrder.customer_id == customer_id)
        return {r.month_key: r for r in q.group_by(month_col).all()}

    # Executa agregação para o ano selecionado e para o ano anterior
    current_year_map = query_period_stats(start_date, end_date)
    prev_year_map = query_period_stats(prev_start_date, prev_end_date)

    series = []
    
    year_completed_sum = 0.0
    year_pending_sum = 0.0
    prev_year_completed_sum = 0.0
    prev_year_total_sum = 0.0

    current_month_total = 0.0
    current_month_completed = 0.0
    current_month_pending = 0.0
    current_month_prev_year = 0.0

    for m in range(1, 13):
        m_date = date(target_year, m, 1)
        key = m_date.strftime("%Y-%m")
        prev_key = f"{target_year - 1}-{m:02d}"
        
        row = current_year_map.get(key)
        prev_row = prev_year_map.get(prev_key)

        completed_val = float(row.total_completed or 0.0) if row else 0.0
        pending_val = float(row.total_pending or 0.0) if row else 0.0
        cancelled_val = float(row.total_cancelled or 0.0) if row else 0.0
        count_completed = int(row.count_completed or 0) if row else 0
        count_pending = int(row.count_pending or 0) if row else 0
        count_total = int(row.count_total or 0) if row else 0

        # Ano anterior correspondente
        prev_completed = float(prev_row.total_completed or 0.0) if prev_row else 0.0
        prev_pending = float(prev_row.total_pending or 0.0) if prev_row else 0.0
        prev_total = prev_completed + prev_pending
        prev_count_completed = int(prev_row.count_completed or 0) if prev_row else 0

        is_current = (key == current_year_month_key)
        is_past = (m_date < today.replace(day=1))
        is_future = (m_date > today.replace(day=1))

        year_completed_sum += completed_val
        year_pending_sum += pending_val
        prev_year_completed_sum += prev_completed
        prev_year_total_sum += prev_total

        if is_current:
            current_month_completed = completed_val
            current_month_pending = pending_val
            current_month_total = completed_val + pending_val
            current_month_prev_year = prev_completed

        # Variação em relação ao mesmo mês do ano anterior (YoY)
        current_active = completed_val + pending_val
        diff_val = current_active - prev_completed
        growth_pct = round(((current_active - prev_completed) / prev_completed) * 100, 1) if prev_completed > 0 else (100.0 if current_active > 0 else 0.0)

        series.append({
            "key": key,
            "label": f"{PT_MONTHS[m]}/{str(target_year)[2:]}",
            "month_name": PT_MONTHS[m],
            "year": target_year,
            "month": m,
            "is_current": is_current,
            "is_past": is_past,
            "is_future": is_future,
            "completed": completed_val,
            "pending": pending_val,
            "cancelled": cancelled_val,
            "total_active": current_active,
            "count_completed": count_completed,
            "count_pending": count_pending,
            "count_total": count_total,
            # Comparativo ano anterior
            "prev_year_key": prev_key,
            "prev_year_completed": prev_completed,
            "prev_year_total": prev_total,
            "prev_year_count_completed": prev_count_completed,
            "diff_prev_year": round(diff_val, 2),
            "growth_prev_year_pct": growth_pct
        })

    year_total_active = year_completed_sum + year_pending_sum
    year_diff_prev = year_total_active - prev_year_completed_sum
    year_growth_pct = round((year_diff_prev / prev_year_completed_sum) * 100, 1) if prev_year_completed_sum > 0 else (100.0 if year_total_active > 0 else 0.0)

    return {
        "year": target_year,
        "available_years": available_years,
        "series": series,
        "summary": {
            "target_year": target_year,
            "prev_year": target_year - 1,
            "year_completed_total": round(year_completed_sum, 2),
            "year_pending_total": round(year_pending_sum, 2),
            "year_total_active": round(year_total_active, 2),
            "year_monthly_avg": round(year_total_active / 12, 2),
            "prev_year_completed_total": round(prev_year_completed_sum, 2),
            "prev_year_monthly_avg": round(prev_year_completed_sum / 12, 2),
            "year_diff_prev": round(year_diff_prev, 2),
            "year_growth_pct": year_growth_pct,
            "current_month_completed": current_month_completed,
            "current_month_pending": current_month_pending,
            "current_month_total": current_month_total,
            "current_month_prev_year": current_month_prev_year
        }
    }



