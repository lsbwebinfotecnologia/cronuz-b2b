"""
horus_sales_goal.py
-------------------
Metas mensais de vendas do módulo Dashboard de Vendas (Horus Direct).

Suporta:
- Meta Geral consolidada da empresa no mês (`scope_type = 'GLOBAL'`, cod_empresa/cod_filial/cod_local = 0)
- Meta individual por Local de Estoque / Loja (`scope_type = 'LOCAL_ESTOQUE'`, cod_empresa/cod_filial/cod_local)
- Cadastro do responsável (gerente) e WhatsApp da loja para cobrança rápida em 1 toque
- Histórico enxuto de alterações (quem alterou, quando, de -> para) em `history_json`
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
)

from app.db.session import Base

BRT_TZ = timezone(timedelta(hours=-3))


def _now_brt() -> datetime:
    return datetime.now(BRT_TZ)


class HorusSalesGoal(Base):
    __tablename__ = "horus_sales_goals"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(
        Integer,
        ForeignKey("cmp_company.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Competência mensal no formato 'YYYY-MM' (ex: '2026-12')
    year_month = Column(String(7), nullable=False, index=True)

    # 'GLOBAL' (meta geral da rede) | 'LOCAL_ESTOQUE' (meta individual da loja/local)
    scope_type = Column(String(20), nullable=False, default="GLOBAL")

    # Identificação do local no Horus (0, 0, 0 quando scope_type = 'GLOBAL')
    cod_empresa = Column(Integer, nullable=False, default=0)
    cod_filial = Column(Integer, nullable=False, default=0)
    cod_local = Column(Integer, nullable=False, default=0)
    local_label = Column(String(180), nullable=False, default="")

    # Valor da meta mensal em R$
    goal_amount = Column(Numeric(14, 2), nullable=False, default=0)

    # Responsável pela loja para cobrança rápida (WhatsApp)
    responsible_name = Column(String(140), nullable=True)
    responsible_whatsapp = Column(String(40), nullable=True)
    notes = Column(String(500), nullable=True)

    # Última alteração (sem ForeignKey ambígua)
    updated_by_user_id = Column(Integer, nullable=True, index=True)
    updated_by_name = Column(String(180), nullable=False, default="")
    updated_by_email = Column(String(180), nullable=False, default="")

    # Últimas alterações [{at, user_id, user_name, user_email, old_goal, new_goal}]
    history_json = Column(JSON, nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=_now_brt)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now_brt, onupdate=_now_brt)

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "year_month",
            "scope_type",
            "cod_empresa",
            "cod_filial",
            "cod_local",
            name="uq_horus_sales_goal_scope",
        ),
        Index("ix_horus_sales_goals_comp_ym", "company_id", "year_month"),
    )
