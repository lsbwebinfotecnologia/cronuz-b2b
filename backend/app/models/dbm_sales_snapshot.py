from datetime import datetime
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from app.db.session import Base


class DbmSalesMonthlySnapshot(Base):
    """
    Snapshot mensal consolidado de vendas faturadas líquidas (Vendas CFOP - Devoluções de Venda)
    por cliente Horus (horus_cod_cli) para os Relatórios Gerenciais do DBM (/dbm/reports/sales).

    Armazenado EXCLUSIVAMENTE no PostgreSQL do Cronuz:
    - Meses anteriores fechados ficam congelados (is_frozen = True) para evitar reconsultas no SQL Server do Horus.
    - Meses abertos (mês atual e mês anterior) são atualizados em ~1-2s sob demanda.
    - O vínculo com Grupo (crm_customer.group_name), Empresa (crm_customer.name) e SicCode (crm_customer.segment)
      é resolvido dinamicamente via JOIN com crm_customer pelo horus_cod_cli.
    """
    __tablename__ = "dbm_sales_monthly_snapshot"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("cmp_company.id", ondelete="CASCADE"), nullable=False, index=True)
    year_month = Column(String(7), nullable=False, index=True)  # Ex: "2026_11" ou "2026-11" -> padronizado "YYYY-MM"
    year = Column(Integer, nullable=False, index=True)
    month = Column(Integer, nullable=False)
    quarter = Column(Integer, nullable=False)  # 1, 2, 3 ou 4

    horus_cod_cli = Column(Integer, nullable=False, index=True)
    horus_client_name = Column(String(255), nullable=True)
    horus_client_doc = Column(String(40), nullable=True)

    gross_sales_value = Column(Float, nullable=False, default=0.0, server_default="0")
    returns_value = Column(Float, nullable=False, default=0.0, server_default="0")
    net_sales_value = Column(Float, nullable=False, default=0.0, server_default="0")

    gross_sales_qty = Column(Integer, nullable=False, default=0, server_default="0")
    returns_qty = Column(Integer, nullable=False, default=0, server_default="0")
    net_sales_qty = Column(Integer, nullable=False, default=0, server_default="0")

    nf_count = Column(Integer, nullable=False, default=0, server_default="0")

    is_frozen = Column(Boolean, nullable=False, default=False, server_default="false")
    synced_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "year_month",
            "horus_cod_cli",
            name="uq_dbm_sales_snapshot_company_ym_cli",
        ),
        Index("ix_dbm_sales_snapshot_company_year", "company_id", "year", "month"),
    )
