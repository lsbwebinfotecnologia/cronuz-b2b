"""
Modelos PostgreSQL para o módulo Horus Direct — Fechamento de Eventos.
Armazena:
  1. HorusEventClosingTemplate: modelos de mapeamento de planilhas de eventos por seller.
  2. HorusEventClosingBatch: lotes de fechamento enviados ao Horus (NF_SERIE / PDVNOV).
  3. HorusEventClosingCoupon: cada cupom individual gerado no Horus (rastreio, anti-duplicidade e status ao vivo).
"""
from datetime import datetime
from sqlalchemy import (
    Column,
    Integer,
    String,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Text,
    Numeric,
    Index,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.db.session import Base


class HorusEventClosingTemplate(Base):
    __tablename__ = "horus_event_closing_template"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("cmp_company.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by_user_id = Column(Integer, ForeignKey("usr_user.id", ondelete="SET NULL"), nullable=True)

    name = Column(String(150), nullable=False)
    mode = Column(String(30), nullable=False, default="CONSOLIDATED")  # CONSOLIDATED | INDIVIDUAL_COUPONS
    sheet_name = Column(String(120), nullable=True)
    payment_sheet_name = Column(String(120), nullable=True)
    header_row = Column(Integer, nullable=False, default=1)

    # Mapeamento de colunas da planilha (isbn, quantity, net_value, net_value_type, gross_value, ...)
    column_mapping = Column(JSONB, nullable=False, default=dict)
    # De-para de formas de pagamento -> COD_FORMA no Horus
    payment_mapping = Column(JSONB, nullable=False, default=dict)
    # Regras opcionais padrão (dias de vencimento por forma, teto por cupom, etc.)
    rules_config = Column(JSONB, nullable=False, default=dict)

    default_pdve_code = Column(Integer, nullable=True)
    default_customer_code = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships com foreign_keys explícitas (Regra 1)
    company = relationship("Company", foreign_keys=[company_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])

    __table_args__ = (
        Index("ix_horus_evt_tpl_company_name", "company_id", "name"),
    )


class HorusEventClosingBatch(Base):
    __tablename__ = "horus_event_closing_batch"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("cmp_company.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("usr_user.id", ondelete="SET NULL"), nullable=True)
    pos_session_id = Column(Integer, ForeignKey("pos_session.id", ondelete="SET NULL"), nullable=True)
    template_id = Column(Integer, ForeignKey("horus_event_closing_template.id", ondelete="SET NULL"), nullable=True)

    title = Column(String(255), nullable=False)
    source_type = Column(String(40), nullable=False)  # CRONUZ_POS | SPREADSHEET_CONSOLIDATED | SPREADSHEET_INDIVIDUAL
    source_reference = Column(String(255), nullable=True)
    event_base_date = Column(Date, nullable=True)

    # Destino no Horus (CONFIGURACAO_PDVE -> NF_SERIEPARAM_PDV -> NF_SERIEPARAM)
    cod_empresa = Column(Integer, nullable=False)
    cod_filial = Column(Integer, nullable=False)
    cod_pdve = Column(Integer, nullable=False)
    nom_pdve = Column(String(150), nullable=True)
    cod_pdv = Column(Integer, nullable=False)
    nf_serieparam = Column(Integer, nullable=False)
    cod_local = Column(Integer, nullable=False)
    nro_caixa = Column(Integer, nullable=False)
    tpo_nf = Column(String(20), nullable=False, default="NFCe")
    cod_cli = Column(Integer, nullable=False)
    nom_cli = Column(String(255), nullable=True)

    # Regras de geração
    max_coupon_amount = Column(Numeric(12, 2), nullable=False, default=10000.00)
    split_mode = Column(String(30), nullable=False, default="AUTO_CAP")  # AUTO_CAP | FIXED_COUNT | INDIVIDUAL
    requested_coupon_count = Column(Integer, nullable=True)

    # Totais consolidados
    total_items_qty = Column(Integer, nullable=False, default=0)
    total_gross_amount = Column(Numeric(14, 2), nullable=False, default=0.00)
    total_discount_amount = Column(Numeric(14, 2), nullable=False, default=0.00)
    total_net_amount = Column(Numeric(14, 2), nullable=False, default=0.00)
    coupons_count = Column(Integer, nullable=False, default=0)

    status = Column(String(30), nullable=False, default="SENT", index=True)  # SENT | PARTIAL_ERROR | FAILED
    summary_json = Column(JSONB, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships com foreign_keys explícitas (Regra 1)
    company = relationship("Company", foreign_keys=[company_id])
    user = relationship("User", foreign_keys=[user_id])
    pos_session = relationship("POSSession", foreign_keys=[pos_session_id])
    template = relationship("HorusEventClosingTemplate", foreign_keys=[template_id])
    coupons = relationship(
        "HorusEventClosingCoupon",
        back_populates="batch",
        cascade="all, delete-orphan",
        foreign_keys="HorusEventClosingCoupon.batch_id",
        order_by="HorusEventClosingCoupon.coupon_seq",
    )

    __table_args__ = (
        Index("ix_horus_evt_batch_company_created", "company_id", "created_at"),
    )


class HorusEventClosingCoupon(Base):
    __tablename__ = "horus_event_closing_coupon"

    id = Column(Integer, primary_key=True, index=True)
    batch_id = Column(Integer, ForeignKey("horus_event_closing_batch.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("cmp_company.id", ondelete="CASCADE"), nullable=False, index=True)
    source_pos_sale_id = Column(Integer, ForeignKey("pos_sale.id", ondelete="SET NULL"), nullable=True, index=True)

    coupon_seq = Column(Integer, nullable=False, default=1)
    horus_cod_serie = Column(Integer, nullable=True, index=True)
    horus_nf_serie_label = Column(String(30), nullable=True)
    horus_cod_serie_orig = Column(String(40), nullable=True)

    source_coupon_ref = Column(String(100), nullable=True)
    sale_date = Column(Date, nullable=True)

    items_count = Column(Integer, nullable=False, default=0)
    total_qty = Column(Integer, nullable=False, default=0)
    subtotal_gross = Column(Numeric(14, 2), nullable=False, default=0.00)
    total_discount = Column(Numeric(14, 2), nullable=False, default=0.00)
    total_net = Column(Numeric(14, 2), nullable=False, default=0.00)

    payments_json = Column(JSONB, nullable=True)
    items_json = Column(JSONB, nullable=True)

    status = Column(String(30), nullable=False, default="SENT")  # SENT | FAILED
    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    # Relationships com foreign_keys explícitas (Regra 1)
    batch = relationship("HorusEventClosingBatch", back_populates="coupons", foreign_keys=[batch_id])
    company = relationship("Company", foreign_keys=[company_id])
    source_pos_sale = relationship("POSSale", foreign_keys=[source_pos_sale_id])

    __table_args__ = (
        Index("ix_horus_evt_coupon_company_serie", "company_id", "horus_cod_serie"),
    )
