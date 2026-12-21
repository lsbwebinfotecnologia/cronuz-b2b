from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import datetime

from app.db.session import get_db
from app.core.dependencies import get_current_user
from app.core.commercial_supervisor import (
    has_commercial_supervisor_password,
    set_commercial_supervisor_password,
    verify_commercial_supervisor_password,
)
from app.models.company_settings import CompanySettings
from app.models.user import User
from app.models.commercial_policy import CommercialPolicy
from app.schemas.commercial_policy import CommercialPolicyCreate, CommercialPolicyResponse, CommercialPolicyUpdate

router = APIRouter()


class CommercialSupervisorPasswordSetRequest(BaseModel):
    password: str
    company_id: Optional[int] = None


class CommercialSupervisorPasswordVerifyRequest(BaseModel):
    password: str
    action_label: Optional[str] = None
    company_id: Optional[int] = None


def _resolve_target_company_id(current_user: User, company_id: Optional[int]) -> int:
    if current_user.type == "MASTER" and company_id:
        return int(company_id)
    if not current_user.company_id:
        raise HTTPException(status_code=400, detail="Empresa não vinculada ao usuário.")
    return int(current_user.company_id)


@router.get("/commercial-policies/supervisor-password/status")
def get_commercial_supervisor_password_status(
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.type not in ["MASTER", "SELLER"]:
        raise HTTPException(status_code=403, detail="Não autorizado")
    cid = _resolve_target_company_id(current_user, company_id)
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == cid).first()
    return {"configured": has_commercial_supervisor_password(settings)}


@router.put("/commercial-policies/supervisor-password")
def update_commercial_supervisor_password(
    payload: CommercialSupervisorPasswordSetRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.type not in ["MASTER", "SELLER"]:
        raise HTTPException(status_code=403, detail="Não autorizado")
    cid = _resolve_target_company_id(current_user, payload.company_id)
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == cid).first()
    if not settings:
        settings = CompanySettings(company_id=cid)
        db.add(settings)
    set_commercial_supervisor_password(settings, payload.password)
    db.commit()
    return {
        "configured": True,
        "message": "Senha de Supervisor Comercial salva com sucesso!",
    }


@router.delete("/commercial-policies/supervisor-password")
def clear_commercial_supervisor_password(
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.type not in ["MASTER", "SELLER"]:
        raise HTTPException(status_code=403, detail="Não autorizado")
    cid = _resolve_target_company_id(current_user, company_id)
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == cid).first()
    if settings:
        settings.commercial_supervisor_password_hash = None
        db.commit()
    return {"configured": False, "message": "Senha de Supervisor Comercial removida."}


@router.post("/commercial-policies/supervisor-password/verify")
def verify_commercial_supervisor_password_endpoint(
    payload: CommercialSupervisorPasswordVerifyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.type not in ["MASTER", "SELLER"]:
        raise HTTPException(status_code=403, detail="Não autorizado")
    cid = _resolve_target_company_id(current_user, payload.company_id)
    verify_commercial_supervisor_password(
        db=db,
        company_id=cid,
        raw_password=payload.password,
        action_label=payload.action_label or "esta ação comercial fora da política",
    )
    return {"authorized": True}

@router.get("/commercial-policies", response_model=List[CommercialPolicyResponse])
def get_commercial_policies(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type not in ["MASTER", "SELLER"]:
        raise HTTPException(status_code=403, detail="Não autorizado")
        
    policies = db.query(CommercialPolicy).filter(
        CommercialPolicy.company_id == current_user.company_id
    ).offset(skip).limit(limit).all()
    
    return policies

@router.post("/commercial-policies", response_model=CommercialPolicyResponse)
def create_commercial_policy(
    policy: CommercialPolicyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type not in ["MASTER", "SELLER"]:
        raise HTTPException(status_code=403, detail="Não autorizado")
        
    db_policy = CommercialPolicy(
        **policy.model_dump(),
        company_id=current_user.company_id
    )
    db.add(db_policy)
    db.commit()
    db.refresh(db_policy)
    return db_policy

@router.get("/commercial-policies/{policy_id}", response_model=CommercialPolicyResponse)
def get_commercial_policy(
    policy_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    policy = db.query(CommercialPolicy).filter(
        CommercialPolicy.id == policy_id, 
        CommercialPolicy.company_id == current_user.company_id
    ).first()
    if not policy:
        raise HTTPException(status_code=404, detail="Política não encontrada")
    return policy

@router.patch("/commercial-policies/{policy_id}", response_model=CommercialPolicyResponse)
def update_commercial_policy(
    policy_id: int,
    policy_data: CommercialPolicyUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type not in ["MASTER", "SELLER"]:
        raise HTTPException(status_code=403, detail="Não autorizado")
        
    policy = db.query(CommercialPolicy).filter(
        CommercialPolicy.id == policy_id, 
        CommercialPolicy.company_id == current_user.company_id
    ).first()
    
    if not policy:
        raise HTTPException(status_code=404, detail="Política não encontrada")
        
    update_data = policy_data.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(policy, key, value)
        
    db.commit()
    db.refresh(policy)
    return policy

@router.delete("/commercial-policies/{policy_id}")
def delete_commercial_policy(
    policy_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type not in ["MASTER"]:
        raise HTTPException(status_code=403, detail="Somente um master pode deletar")
        
    policy = db.query(CommercialPolicy).filter(
        CommercialPolicy.id == policy_id, 
        CommercialPolicy.company_id == current_user.company_id
    ).first()
    
    if not policy:
        raise HTTPException(status_code=404, detail="Política não encontrada")
        
    db.delete(policy)
    db.commit()
    return {"message": "Deletado com sucesso"}
