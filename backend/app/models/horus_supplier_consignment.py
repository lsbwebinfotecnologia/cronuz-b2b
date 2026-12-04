"""
Modelo de Auditoria de Lotes de Levantamento e Acerto de Consignação com Fornecedores (Horus Direct).
Garante rastreabilidade completa de cada geração, simulação ou exportação de acerto:
quem gerou, filtros utilizados (filiais, locais de estoque, período), snapshot de cálculo SPA
(SGC, SCC, SCE, SDE, SEP, SCF, SPAG, SPA, QV) e retorno detalhado por item em linguagem do usuário.
"""
from datetime import datetime
from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from app.db.session import Base


class HorusSupplierConsignBatch(Base):
    __tablename__ = "horus_supplier_consign_batch"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("cmp_company.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("usr_user.id", ondelete="SET NULL"), nullable=True, index=True)
    user_name = Column(String(150), nullable=True)

    # Modo da operação:
    # - PREVIEW_CONFIRMED: Lote validado e gravado como conferência/pré-acerto (ou fila de conferência)
    # - HORUS_SUBMIT: Envio confirmado para o Horus (habilitado após homologação forense de 1 item)
    # - BULK_SUBMIT: Envio em lote multi-fornecedor
    # - EXPORT_PLANILHA: Exportação oficial de planilha de conferência/acerto
    mode = Column(String(40), nullable=False, default="EXPORT_PLANILHA")

    # Status: COMPLETED, PARTIAL, FAILED, PENDING_CONFIRMATION
    status = Column(String(40), nullable=False, default="COMPLETED", index=True)

    cod_empresa = Column(Integer, nullable=False, default=1)
    cod_filial = Column(Integer, nullable=False, default=1)
    cod_fornecedor = Column(Integer, nullable=True, index=True)
    nom_fornecedor = Column(String(255), nullable=True)
    cod_ctr = Column(Integer, nullable=True, index=True)

    filters_json = Column(JSONB, nullable=True, default=dict)
    total_suppliers = Column(Integer, nullable=False, default=1)
    total_items = Column(Integer, nullable=False, default=0)
    total_qty_spa = Column(Integer, nullable=False, default=0)
    total_value_net = Column(Numeric(14, 2), nullable=False, default=0)

    items_snapshot_json = Column(JSONB, nullable=True, default=list)
    error_summary = Column(Text, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)

    # Relacionamentos explícitos com foreign_keys (Regra 1)
    company = relationship("Company", foreign_keys=[company_id])
    user = relationship("User", foreign_keys=[user_id])

    __table_args__ = (
        Index("ix_hscb_company_created", "company_id", "created_at"),
        Index("ix_hscb_company_fornecedor", "company_id", "cod_fornecedor"),
    )
