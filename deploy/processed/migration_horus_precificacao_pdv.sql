-- Migration: Módulo Horus Direct — Precificação Direta de PDV
-- Data: 2026-12-30
-- Banco: PostgreSQL (cronuz_b2b)

BEGIN;

-- 1. Nova feature flag no painel Master (cmp_settings)
ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS horus_sql_feature_precificacao_pdv BOOLEAN NOT NULL DEFAULT FALSE;

-- 2. Tabela de lotes, auditoria, barra de progresso, validação e backup pré-execução
CREATE TABLE IF NOT EXISTS horus_pdv_pricing_batch (
    id SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    created_by_user_id INTEGER NULL REFERENCES usr_user(id) ON DELETE SET NULL,
    created_by_name VARCHAR(120) NULL,

    action_type VARCHAR(40) NOT NULL,
    title VARCHAR(255) NOT NULL,
    description TEXT NULL,

    status VARCHAR(30) NOT NULL DEFAULT 'PENDING',
    progress_pct INTEGER NOT NULL DEFAULT 0,
    progress_stage VARCHAR(255) NULL,

    total_pdvs INTEGER NOT NULL DEFAULT 0,
    total_items INTEGER NOT NULL DEFAULT 0,
    total_operations INTEGER NOT NULL DEFAULT 0,
    processed_operations INTEGER NOT NULL DEFAULT 0,
    validated_operations INTEGER NOT NULL DEFAULT 0,

    expiration_mode VARCHAR(20) NOT NULL DEFAULT 'NO_EXPIRATION',
    expiration_date TIMESTAMPTZ NULL,

    target_pdvs JSONB NOT NULL DEFAULT '[]'::jsonb,
    summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    applied_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    backup_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    validation_report JSONB NOT NULL DEFAULT '{}'::jsonb,

    restored_from_batch_id INTEGER NULL,
    error_message TEXT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ NULL,
    finished_at TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS ix_horus_pdv_pricing_batch_company_id
    ON horus_pdv_pricing_batch (company_id);

CREATE INDEX IF NOT EXISTS ix_horus_pdv_pricing_batch_action_type
    ON horus_pdv_pricing_batch (action_type);

CREATE INDEX IF NOT EXISTS ix_horus_pdv_pricing_batch_status
    ON horus_pdv_pricing_batch (status);

CREATE INDEX IF NOT EXISTS ix_horus_pdv_pricing_batch_created_at
    ON horus_pdv_pricing_batch (created_at);

CREATE INDEX IF NOT EXISTS ix_horus_pdv_pricing_batch_restored_from
    ON horus_pdv_pricing_batch (restored_from_batch_id);

CREATE INDEX IF NOT EXISTS ix_horus_pdv_pricing_batch_company_created
    ON horus_pdv_pricing_batch (company_id, created_at DESC);

COMMIT;
