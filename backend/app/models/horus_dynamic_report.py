from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, Text, Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.db.session import Base


class HorusReportTemplate(Base):
    """
    Modelos salvos de Relatórios Dinâmicos do Horus Direct por Seller.
    Armazena o ReportSpec JSON validado (domínio, filiais, colunas, filtros, agrupamento e ordenação)
    para reutilização instantânea pela equipe da empresa.
    """
    __tablename__ = "horus_report_templates"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(
        Integer,
        ForeignKey("cmp_company.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by_user_id = Column(
        Integer,
        ForeignKey("usr_user.id", ondelete="SET NULL"),
        nullable=True,
    )

    name = Column(String(160), nullable=False)
    description = Column(Text, nullable=True)
    dataset_id = Column(String(60), nullable=False, default="estoque_produtos", index=True)
    spec_json = Column(JSONB, nullable=False, default=dict)

    is_shared = Column(Boolean, nullable=False, default=True)
    is_system_preset = Column(Boolean, nullable=False, default=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relacionamentos com foreign_keys explícitos (Regra de integridade SQLAlchemy)
    company = relationship("Company", foreign_keys=[company_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])

    __table_args__ = (
        Index("ix_horus_report_templates_company_dataset", "company_id", "dataset_id"),
    )


class HorusReportRun(Base):
    """
    Auditoria de execuções de relatórios e medidor oficial de cota diária da Gemini API
    (global e por seller), permitindo alertas preventivos aos 80% e fallback automático aos 100%.
    """
    __tablename__ = "horus_report_runs"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(
        Integer,
        ForeignKey("cmp_company.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        Integer,
        ForeignKey("usr_user.id", ondelete="SET NULL"),
        nullable=True,
    )
    template_id = Column(
        Integer,
        ForeignKey("horus_report_templates.id", ondelete="SET NULL"),
        nullable=True,
    )

    # EXECUTE | AI_PLAN | EXPORT_XLSX
    run_type = Column(String(30), nullable=False, default="EXECUTE", index=True)
    # GEMINI | LOCAL_FALLBACK | NONE
    ai_provider = Column(String(30), nullable=True, index=True)
    ai_model = Column(String(80), nullable=True)
    ai_prompt_text = Column(Text, nullable=True)
    ai_tokens_in = Column(Integer, nullable=False, default=0)
    ai_tokens_out = Column(Integer, nullable=False, default=0)

    dataset_id = Column(String(60), nullable=False, default="estoque_produtos")
    spec_json = Column(JSONB, nullable=True)
    row_count = Column(Integer, nullable=False, default=0)
    duration_ms = Column(Integer, nullable=False, default=0)

    # SUCCESS | ERROR | QUOTA_BLOCKED
    status = Column(String(30), nullable=False, default="SUCCESS")
    error_detail = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    # Relacionamentos com foreign_keys explícitos
    company = relationship("Company", foreign_keys=[company_id])
    user = relationship("User", foreign_keys=[user_id])
    template = relationship("HorusReportTemplate", foreign_keys=[template_id])

    __table_args__ = (
        Index("ix_horus_report_runs_company_created_at", "company_id", "created_at"),
        Index("ix_horus_report_runs_quota_lookup", "run_type", "ai_provider", "created_at"),
    )
