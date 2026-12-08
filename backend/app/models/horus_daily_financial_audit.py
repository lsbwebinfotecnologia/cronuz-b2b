"""
horus_daily_financial_audit.py
------------------------------
Histórico imutável (lado Cronuz / PostgreSQL) de todas as alterações e baixas
executadas no Horus ERP a partir do módulo Financeiro do Dia (`/horus-direct/financeiro-dia`).
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, JSON, String

from app.db.session import Base

BRT_TZ = timezone(timedelta(hours=-3))


def _now_brt() -> datetime:
    return datetime.now(BRT_TZ)


class HorusDailyFinancialAudit(Base):
    __tablename__ = "horus_daily_financial_audit"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("cmp_company.id", ondelete="CASCADE"), nullable=False, index=True)

    # Operador que executou a ação
    user_id = Column(Integer, nullable=True, index=True)
    user_name = Column(String(200), nullable=False, default="")
    user_email = Column(String(200), nullable=False, default="")

    # Ação e identificação do título no Horus
    action = Column(String(30), nullable=False, index=True)  # 'SETTLE' | 'EDIT'
    tipo = Column(String(20), nullable=False, index=True)    # 'PAGAR' | 'RECEBER'
    cod_empresa = Column(Integer, nullable=False, default=1)
    cod_filial = Column(Integer, nullable=False, default=1)
    nro_lancamento = Column(Integer, nullable=False, index=True)
    cod_parcela = Column(Integer, nullable=False, default=1)

    parceiro_nome = Column(String(255), nullable=False, default="")
    nro_documento = Column(String(80), nullable=False, default="")
    reason = Column(String(500), nullable=True)

    # Snapshots & Diff estruturado (De -> Para)
    before_json = Column(JSON, nullable=True)
    after_json = Column(JSON, nullable=True)
    changes_json = Column(JSON, nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=_now_brt, index=True)

    __table_args__ = (
        Index("ix_hdf_audit_company_created", "company_id", "created_at"),
        Index("ix_hdf_audit_company_lancto", "company_id", "tipo", "nro_lancamento"),
    )
