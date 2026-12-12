import enum
from sqlalchemy import Column, Integer, String, Enum, ForeignKey, DateTime, UniqueConstraint, Boolean, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.db.session import Base

class UserRole(str, enum.Enum):
    MASTER = "MASTER"
    SELLER = "SELLER"
    CUSTOMER = "CUSTOMER"
    AGENT = "AGENT"

class User(Base):
    __tablename__ = "usr_user"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    email = Column(String(255), nullable=False, index=True)
    document = Column(String(50), nullable=True, index=True) # CPF/CNPJ
    password_hash = Column(String(255), nullable=False)
    
    type = Column(Enum(UserRole), nullable=False)
    tenant_id = Column(String(50), nullable=True) # Used by MASTER to restrict to specific brand (e.g. 'horus')
    
    # Nullable because MASTER doesn't have a company
    company_id = Column(Integer, ForeignKey("cmp_company.id"), nullable=True, index=True)
    
    active = Column(Boolean, default=True, nullable=False)
    
    # Custom Redirect & Permission Scope
    initial_page = Column(String(100), nullable=True) # e.g. '/pdv', '/product-search', '/orders'
    allowed_modules = Column(JSON, nullable=True)     # e.g. ['pdv'], ['busca_preco'], None = All modules
    allowed_branch_ids = Column(JSON, nullable=True)  # e.g. [1, 2] (cmp_seller_branch.id), None = All branches
    allowed_report_topics = Column(JSON, nullable=True) # e.g. ['estoque_produtos', 'vendas_faturamento'], None = All topics
    horus_compras_only_direct_consig = Column(Boolean, default=False, nullable=False, server_default="false") # Quando True, usuário visualiza/sincroniza apenas Compra Direta ('N') e Entrada Consig ('S'), sem Acertos ('P'/'F')
    sidebar_collapsed = Column(Boolean, default=False, nullable=False)
    
    # Security & 2FA
    failed_login_attempts = Column(Integer, default=0, nullable=False)
    locked_until = Column(DateTime(timezone=True), nullable=True)
    is_2fa_enabled = Column(Boolean, default=False, nullable=False)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    company = relationship("Company")

    __table_args__ = (
        # You cannot have the same email for the same TYPE in the same COMPANY
        # Multiple CUSTOMER logins can share the same customer document (CNPJ/CPF) within the same company.
        UniqueConstraint('email', 'type', 'company_id', name='uq_usr_email_type_company'),
    )

import app.models.company
