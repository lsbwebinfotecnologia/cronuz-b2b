"""
commercial_supervisor.py
========================
Serviço central reutilizável para validação e gestão da
**Senha de Supervisor Comercial** da empresa (`cmp_settings.commercial_supervisor_password_hash`).

Utilizado em qualquer fluxo comercial que fuja da política padrão
(ex.: envio de pedido Bookinfo ao Hórus com desconto fora da regra via VLR_LIQUIDO,
liberações de alçada de desconto na Mesa B2B, Propostas, etc.).
"""

from typing import Optional
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core import security
from app.models.company_settings import CompanySettings


def has_commercial_supervisor_password(settings: Optional[CompanySettings]) -> bool:
    if not settings:
        return False
    val = getattr(settings, "commercial_supervisor_password_hash", None)
    return bool(val and str(val).strip())


def set_commercial_supervisor_password(settings: CompanySettings, raw_password: str) -> None:
    pwd = (raw_password or "").strip()
    if len(pwd) < 4:
        raise HTTPException(
            status_code=400,
            detail="A Senha de Supervisor Comercial deve ter no mínimo 4 caracteres.",
        )
    settings.commercial_supervisor_password_hash = security.get_password_hash(pwd)


def verify_commercial_supervisor_password(
    db: Session,
    company_id: int,
    raw_password: Optional[str],
    action_label: str = "esta operação comercial fora da política",
) -> None:
    """
    Valida a Senha de Supervisor Comercial configurada para a empresa.
    - HTTP 400 se a empresa ainda não configurou a senha.
    - HTTP 403 se a senha não foi informada ou não confere.
    """
    settings = (
        db.query(CompanySettings)
        .filter(CompanySettings.company_id == company_id)
        .first()
    )
    stored_hash = (
        getattr(settings, "commercial_supervisor_password_hash", None) if settings else None
    )
    if not stored_hash or not str(stored_hash).strip():
        raise HTTPException(
            status_code=400,
            detail=(
                "Senha de Supervisor Comercial ainda não configurada para esta empresa. "
                "Defina-a em Políticas Comerciais ou Configurações → Central de Operações antes de autorizar exceções comerciais."
            ),
        )

    provided = (raw_password or "").strip()
    if not provided:
        raise HTTPException(
            status_code=403,
            detail=f"Informe a Senha de Supervisor Comercial para autorizar {action_label}.",
        )

    is_valid = False
    try:
        is_valid = security.verify_password(provided, str(stored_hash))
    except Exception:
        is_valid = False

    if not is_valid:
        raise HTTPException(
            status_code=403,
            detail=f"Senha de Supervisor Comercial incorreta. Autorização negada para {action_label}.",
        )
