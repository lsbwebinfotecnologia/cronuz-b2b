-- =============================================================================
-- DEPLOY: Horus Direct — Acertos de Consignação com Fornecedores (Multi-Filial)
-- Banco: PostgreSQL (cronuz_b2b)
-- Seguro para re-execução (IF NOT EXISTS)
-- =============================================================================

-- 1. Feature flag de habilitação do módulo no Painel Master
ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS horus_sql_feature_consignacao_fornecedores BOOLEAN NOT NULL DEFAULT FALSE;

-- 2. Tabela de auditoria de levantamentos, exportações e lotes de acerto
CREATE TABLE IF NOT EXISTS horus_supplier_consign_batch (
    id SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    user_id INTEGER NULL REFERENCES usr_user(id) ON DELETE SET NULL,
    user_name VARCHAR(150) NULL,
    mode VARCHAR(40) NOT NULL DEFAULT 'EXPORT_PLANILHA',
    status VARCHAR(40) NOT NULL DEFAULT 'COMPLETED',
    cod_empresa INTEGER NOT NULL DEFAULT 1,
    cod_filial INTEGER NOT NULL DEFAULT 1,
    cod_fornecedor INTEGER NULL,
    nom_fornecedor VARCHAR(255) NULL,
    cod_ctr INTEGER NULL,
    filters_json JSONB NULL DEFAULT '{}'::jsonb,
    total_suppliers INTEGER NOT NULL DEFAULT 1,
    total_items INTEGER NOT NULL DEFAULT 0,
    total_qty_spa INTEGER NOT NULL DEFAULT 0,
    total_value_net NUMERIC(14, 2) NOT NULL DEFAULT 0,
    items_snapshot_json JSONB NULL DEFAULT '[]'::jsonb,
    error_summary TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_horus_supplier_consign_batch_company_id
    ON horus_supplier_consign_batch (company_id);

CREATE INDEX IF NOT EXISTS ix_horus_supplier_consign_batch_user_id
    ON horus_supplier_consign_batch (user_id);

CREATE INDEX IF NOT EXISTS ix_horus_supplier_consign_batch_status
    ON horus_supplier_consign_batch (status);

CREATE INDEX IF NOT EXISTS ix_horus_supplier_consign_batch_cod_fornecedor
    ON horus_supplier_consign_batch (cod_fornecedor);

CREATE INDEX IF NOT EXISTS ix_horus_supplier_consign_batch_cod_ctr
    ON horus_supplier_consign_batch (cod_ctr);

CREATE INDEX IF NOT EXISTS ix_horus_supplier_consign_batch_created_at
    ON horus_supplier_consign_batch (created_at);

CREATE INDEX IF NOT EXISTS ix_hscb_company_created
    ON horus_supplier_consign_batch (company_id, created_at);

CREATE INDEX IF NOT EXISTS ix_hscb_company_fornecedor
    ON horus_supplier_consign_batch (company_id, cod_fornecedor);
