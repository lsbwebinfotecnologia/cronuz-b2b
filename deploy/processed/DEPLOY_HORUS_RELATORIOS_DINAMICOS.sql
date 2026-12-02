-- ============================================================================
-- DEPLOY: Módulo Relatórios Dinâmicos Horus Direct + Copiloto IA (Gemini API)
-- Banco: PostgreSQL (cronuz_b2b)
-- ============================================================================

-- 1. Nova flag de módulo em cmp_settings (habilitação no Master exclusiva para sellers Horus)
ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS horus_sql_feature_relatorios_dinamicos BOOLEAN NOT NULL DEFAULT FALSE;

-- 2. Tabela de modelos salvos por seller (horus_report_templates)
CREATE TABLE IF NOT EXISTS horus_report_templates (
    id SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    created_by_user_id INTEGER NULL REFERENCES usr_user(id) ON DELETE SET NULL,
    name VARCHAR(160) NOT NULL,
    description TEXT NULL,
    dataset_id VARCHAR(60) NOT NULL DEFAULT 'estoque_produtos',
    spec_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_shared BOOLEAN NOT NULL DEFAULT TRUE,
    is_system_preset BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_horus_report_templates_company
    ON horus_report_templates (company_id, dataset_id);

-- 3. Tabela de auditoria de execuções e controle de cota diária do Gemini API (horus_report_runs)
CREATE TABLE IF NOT EXISTS horus_report_runs (
    id SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    user_id INTEGER NULL REFERENCES usr_user(id) ON DELETE SET NULL,
    template_id INTEGER NULL REFERENCES horus_report_templates(id) ON DELETE SET NULL,
    run_type VARCHAR(30) NOT NULL DEFAULT 'EXECUTE', -- EXECUTE | AI_PLAN | EXPORT_XLSX
    ai_provider VARCHAR(30) NULL,                    -- GEMINI | LOCAL_FALLBACK | NONE
    ai_model VARCHAR(80) NULL,
    ai_prompt_text TEXT NULL,
    ai_tokens_in INTEGER NOT NULL DEFAULT 0,
    ai_tokens_out INTEGER NOT NULL DEFAULT 0,
    dataset_id VARCHAR(60) NOT NULL DEFAULT 'estoque_produtos',
    spec_json JSONB NULL,
    row_count INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(30) NOT NULL DEFAULT 'SUCCESS',   -- SUCCESS | ERROR | QUOTA_BLOCKED
    error_detail TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_horus_report_runs_company_created
    ON horus_report_runs (company_id, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_horus_report_runs_ai_quota
    ON horus_report_runs (run_type, ai_provider, created_at DESC);
