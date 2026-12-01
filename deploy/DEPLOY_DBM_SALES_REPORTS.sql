-- ============================================================================
-- DEPLOY: Relatórios Gerenciais DBM (Análise de Vendas Acumulado - EO Editora)
-- Tabela PostgreSQL de Snapshot Mensal Congelável (Somente Leitura no Horus SQL)
-- Data: 2026-12-01
-- ============================================================================

CREATE TABLE IF NOT EXISTS dbm_sales_monthly_snapshot (
    id SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    year_month VARCHAR(7) NOT NULL,
    year INTEGER NOT NULL,
    month INTEGER NOT NULL,
    quarter INTEGER NOT NULL,
    horus_cod_cli INTEGER NOT NULL,
    horus_client_name VARCHAR(255),
    horus_client_doc VARCHAR(40),
    gross_sales_value DOUBLE PRECISION NOT NULL DEFAULT 0,
    returns_value DOUBLE PRECISION NOT NULL DEFAULT 0,
    net_sales_value DOUBLE PRECISION NOT NULL DEFAULT 0,
    gross_sales_qty INTEGER NOT NULL DEFAULT 0,
    returns_qty INTEGER NOT NULL DEFAULT 0,
    net_sales_qty INTEGER NOT NULL DEFAULT 0,
    nf_count INTEGER NOT NULL DEFAULT 0,
    is_frozen BOOLEAN NOT NULL DEFAULT FALSE,
    synced_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_dbm_sales_snapshot_company_ym_cli UNIQUE (company_id, year_month, horus_cod_cli)
);

CREATE INDEX IF NOT EXISTS ix_dbm_sales_snapshot_company_year
    ON dbm_sales_monthly_snapshot (company_id, year, month);

CREATE INDEX IF NOT EXISTS ix_dbm_sales_snapshot_company_cli
    ON dbm_sales_monthly_snapshot (company_id, horus_cod_cli);

COMMENT ON TABLE dbm_sales_monthly_snapshot IS
'Snapshot mensal congelável de vendas líquidas (NF_MESTRE faturada menos devoluções) por cliente Horus para os Relatórios Gerenciais do DBM.';
