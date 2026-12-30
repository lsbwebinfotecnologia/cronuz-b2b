"""
Modelos PostgreSQL para o módulo Horus Direct — Precificação Direta de PDV.

Armazena:
  - HorusPdvPricingBatch:
      Histórico completo de lotes executados (por grade direta, por planilha,
      por escopo Editora/Assunto/Grupo/Tipo, remoção de itens, substituição total
      de PDVs ou restauração de backup).
      Guarda:
        1. Estado em tempo real da barra de progresso (status, progress_pct,
           progress_stage, processed_operations, total_operations, validated_operations).
        2. Snapshot completo de BACKUP (`backup_snapshot`) capturado do Horus
           (NF_SERIEPARAM_DESC e NF_SERIEPARAM_ASC) ANTES de qualquer gravação,
           permitindo reversão (rollback) completa em 1 clique.
        3. Resultado da validação pós-gravação no Horus (`validation_report`).
"""
from sqlalchemy import (
    Column,
    Integer,
    String,
    DateTime,
    ForeignKey,
    Text,
    Index,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.db.session import Base


class HorusPdvPricingBatch(Base):
    __tablename__ = "horus_pdv_pricing_batch"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("cmp_company.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by_user_id = Column(Integer, ForeignKey("usr_user.id", ondelete="SET NULL"), nullable=True)
    created_by_name = Column(String(120), nullable=True)

    # APPLY_ITEMS | APPLY_SPREADSHEET | APPLY_SCOPE_RULE | REMOVE_ITEMS | REPLACE_ALL_PDVS | RESTORE_BACKUP
    action_type = Column(String(40), nullable=False, index=True)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)

    # PENDING | BACKING_UP | PROCESSING | VALIDATING | COMPLETED | FAILED
    status = Column(String(30), nullable=False, default="PENDING", index=True)
    progress_pct = Column(Integer, nullable=False, default=0)
    progress_stage = Column(String(255), nullable=True)

    total_pdvs = Column(Integer, nullable=False, default=0)
    total_items = Column(Integer, nullable=False, default=0)
    total_operations = Column(Integer, nullable=False, default=0)
    processed_operations = Column(Integer, nullable=False, default=0)
    validated_operations = Column(Integer, nullable=False, default=0)

    # Vigência aplicada ("2055-12-31T00:00:00" quando sem data)
    expiration_mode = Column(String(20), nullable=False, default="NO_EXPIRATION")  # NO_EXPIRATION | DATE
    expiration_date = Column(DateTime(timezone=True), nullable=True)

    # Lista de PDVs atingidos: [{cod_empresa, cod_filial, cod_local, cod_pdv, desc_pdv, nom_filial}]
    target_pdvs = Column(JSONB, nullable=False, default=list)

    # Resumo operacional (descontos aplicados, acréscimos aplicados, removidos, alertas, backup_rows_count)
    summary = Column(JSONB, nullable=False, default=dict)

    # Payload aplicado (para auditoria / re-execução / inspeção)
    applied_payload = Column(JSONB, nullable=False, default=dict)

    # Snapshot completo de BACKUP capturado ANTES da gravação no Horus:
    # {
    #   "mode": "ITEMS" | "SCOPE" | "FULL_PDVS",
    #   "captured_at": "...",
    #   "pdvs": [...],
    #   "affected_item_codes": [...],
    #   "affected_scope": {...},
    #   "desc_rows": [...],
    #   "asc_rows": [...]
    # }
    backup_snapshot = Column(JSONB, nullable=False, default=dict)

    # Relatório de validação pós-gravação no Horus:
    # { "verified": true, "checked_ops": N, "matched_ops": N, "mismatches": [...] }
    validation_report = Column(JSONB, nullable=False, default=dict)

    # Referência opcional ao lote original quando action_type == 'RESTORE_BACKUP'
    restored_from_batch_id = Column(Integer, nullable=True, index=True)
    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships com foreign_keys explícitas (Regra obrigatória de arquitetura)
    company = relationship("Company", foreign_keys=[company_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])

    __table_args__ = (
        Index("ix_horus_pdv_pricing_batch_company_created", "company_id", "created_at"),
    )
