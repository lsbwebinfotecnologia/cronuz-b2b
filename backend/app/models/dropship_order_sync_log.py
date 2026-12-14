from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.db.session import Base


class DropshipOrderSyncLog(Base):
    """
    Histórico de execuções da sincronização automática/manual de pedidos Dropship
    (Hub-Erdos → Cronuz → Hórus ERP).
    """
    __tablename__ = "dsp_order_sync_log"
    __table_args__ = (
        Index("idx_dsp_order_sync_log_company", "company_id"),
        Index("idx_dsp_order_sync_log_executed_at", "executed_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("cmp_company.id"), nullable=False)

    # Contexto da execução
    triggered_by = Column(String(50), nullable=False, default="manual")   # 'manual' | 'scheduler'
    status = Column(String(20), nullable=False)                           # 'ok' | 'partial' | 'no_items' | 'error'
    credentials_checked = Column(Integer, nullable=False, default=0)

    # Contadores consolidados
    orders_received = Column(Integer, nullable=False, default=0)
    orders_updated = Column(Integer, nullable=False, default=0)
    orders_sent_horus = Column(Integer, nullable=False, default=0)
    orders_partial_horus = Column(Integer, nullable=False, default=0)
    orders_failed = Column(Integer, nullable=False, default=0)

    # Detalhes pedido a pedido + breakdown por credencial + erros de fetch
    details_payload = Column(JSONB, nullable=True)
    error_msg = Column(Text, nullable=True)

    executed_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    erdos_credential_id = Column(Integer, ForeignKey("dsp_erdos_credential.id"), nullable=True, index=True)

    company = relationship("Company", foreign_keys=[company_id])
    erdos_credential = relationship("DspErdosCredential", foreign_keys=[erdos_credential_id])
