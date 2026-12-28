from datetime import datetime
from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    Index,
)
from sqlalchemy.orm import relationship

from app.db.session import Base


class BookinfoCampaign(Base):
    """
    Campanha / Planilha Consolidada de Pedidos Bookinfo.
    Permite subir planilhas contendo CNPJ + ISBN + Quantidade (com múltiplas campanhas
    ativas simultaneamente em status EM_ANDAMENTO) para confrontar pedido a pedido
    na tela de validação do módulo Bookinfo.
    """
    __tablename__ = "bookinfo_campaign"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("cmp_company.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    filename = Column(String(255), nullable=True)
    file_path = Column(String(500), nullable=True)
    status = Column(String(30), nullable=False, default="EM_ANDAMENTO", server_default="EM_ANDAMENTO", index=True)
    notes = Column(Text, nullable=True)

    total_rows = Column(Integer, nullable=False, default=0, server_default="0")
    total_cnpjs = Column(Integer, nullable=False, default=0, server_default="0")
    total_items = Column(Integer, nullable=False, default=0, server_default="0")
    total_units = Column(Integer, nullable=False, default=0, server_default="0")

    created_by_user_id = Column(Integer, ForeignKey("usr_user.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    finished_at = Column(DateTime, nullable=True)

    company = relationship("Company", foreign_keys=[company_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    items = relationship(
        "BookinfoCampaignItem",
        back_populates="campaign",
        cascade="all, delete-orphan",
        foreign_keys="BookinfoCampaignItem.campaign_id",
    )
    order_links = relationship(
        "BookinfoCampaignOrderLink",
        back_populates="campaign",
        cascade="all, delete-orphan",
        foreign_keys="BookinfoCampaignOrderLink.campaign_id",
    )


class BookinfoCampaignItem(Base):
    """
    Item consolidado (CNPJ + ISBN13) dentro de uma campanha Bookinfo.
    Se o mesmo CNPJ + ISBN repetir na planilha, expected_qty armazena a soma consolidada.
    """
    __tablename__ = "bookinfo_campaign_item"
    __table_args__ = (
        UniqueConstraint("campaign_id", "cnpj", "isbn13", name="uix_bk_camp_item_cnpj_isbn"),
        Index("ix_bk_camp_item_company_cnpj", "company_id", "cnpj"),
    )

    id = Column(Integer, primary_key=True, index=True)
    campaign_id = Column(Integer, ForeignKey("bookinfo_campaign.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("cmp_company.id", ondelete="CASCADE"), nullable=False, index=True)

    cnpj = Column(String(20), nullable=False, index=True)
    customer_name = Column(String(255), nullable=True)
    isbn13 = Column(String(32), nullable=False, index=True)
    title = Column(String(255), nullable=True)

    expected_qty = Column(Integer, nullable=False, default=0, server_default="0")
    reconciled_qty = Column(Integer, nullable=False, default=0, server_default="0")
    source_rows = Column(Integer, nullable=False, default=1, server_default="1")
    status = Column(String(30), nullable=False, default="PENDENTE", server_default="PENDENTE")

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    campaign = relationship("BookinfoCampaign", back_populates="items", foreign_keys=[campaign_id])
    company = relationship("Company", foreign_keys=[company_id])


class BookinfoCampaignOrderLink(Base):
    """
    Registro de conciliação de um pedido Bookinfo contra uma campanha.
    Garante idempotência ao marcar/desfazer conciliação sem contagem duplicada.
    """
    __tablename__ = "bookinfo_campaign_order_link"
    __table_args__ = (
        UniqueConstraint("campaign_id", "order_external_id", name="uix_bk_camp_order_link"),
        Index("ix_bk_camp_order_link_company_cnpj", "company_id", "cnpj"),
    )

    id = Column(Integer, primary_key=True, index=True)
    campaign_id = Column(Integer, ForeignKey("bookinfo_campaign.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("cmp_company.id", ondelete="CASCADE"), nullable=False, index=True)
    cnpj = Column(String(20), nullable=False, index=True)

    order_external_id = Column(String(100), nullable=False, index=True)
    order_id = Column(Integer, ForeignKey("ord_order.id", ondelete="SET NULL"), nullable=True, index=True)
    pedido_cliente = Column(String(100), nullable=True)

    matched_isbns = Column(Integer, nullable=False, default=0, server_default="0")
    matched_units = Column(Integer, nullable=False, default=0, server_default="0")
    items_json = Column(Text, nullable=True)  # JSON dict: {"978...": qty_reconciled}

    reconciled_by_user_id = Column(Integer, ForeignKey("usr_user.id", ondelete="SET NULL"), nullable=True)
    reconciled_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    campaign = relationship("BookinfoCampaign", back_populates="order_links", foreign_keys=[campaign_id])
    company = relationship("Company", foreign_keys=[company_id])
    order = relationship("Order", foreign_keys=[order_id])
    reconciled_by = relationship("User", foreign_keys=[reconciled_by_user_id])
