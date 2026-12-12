-- ============================================================================
-- Migration: Dashboard de Vendas Horus Direct + Metas Mensais por Local
-- Banco: PostgreSQL (cronuz_b2b)
-- Seguro para execução repetida (idempotente)
-- ============================================================================

-- 1. Feature flags no cmp_settings (habilitação por seller no Painel Master)
ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS horus_sql_feature_dashboard_vendas BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS horus_sql_feature_dashboard_consig_fornecedores BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS horus_sql_feature_dashboard_consig_clientes BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS horus_sql_feature_dashboard_consig_exposicao BOOLEAN NOT NULL DEFAULT FALSE;

-- 2. Tabela de Metas Mensais de Vendas (Global e por Local de Estoque)
CREATE TABLE IF NOT EXISTS horus_sales_goals (
    id SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    year_month VARCHAR(7) NOT NULL,
    scope_type VARCHAR(20) NOT NULL DEFAULT 'GLOBAL',
    cod_empresa INTEGER NOT NULL DEFAULT 0,
    cod_filial INTEGER NOT NULL DEFAULT 0,
    cod_local INTEGER NOT NULL DEFAULT 0,
    local_label VARCHAR(180) NOT NULL DEFAULT '',
    goal_amount NUMERIC(14, 2) NOT NULL DEFAULT 0,
    responsible_name VARCHAR(140),
    responsible_whatsapp VARCHAR(40),
    notes VARCHAR(500),
    updated_by_user_id INTEGER,
    updated_by_name VARCHAR(180) NOT NULL DEFAULT '',
    updated_by_email VARCHAR(180) NOT NULL DEFAULT '',
    history_json JSON,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_horus_sales_goal_scope UNIQUE (
        company_id, year_month, scope_type, cod_empresa, cod_filial, cod_local
    )
);

CREATE INDEX IF NOT EXISTS ix_horus_sales_goals_company_id
    ON horus_sales_goals (company_id);

CREATE INDEX IF NOT EXISTS ix_horus_sales_goals_year_month
    ON horus_sales_goals (year_month);

CREATE INDEX IF NOT EXISTS ix_horus_sales_goals_comp_ym
    ON horus_sales_goals (company_id, year_month);

CREATE INDEX IF NOT EXISTS ix_horus_sales_goals_updated_by_user_id
    ON horus_sales_goals (updated_by_user_id);
