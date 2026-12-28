-- Migration: Módulo de Campanhas / Planilhas Consolidadas Bookinfo
-- Permite subir múltiplas planilhas consolidadas (CNPJ + ISBN + Quantidade) em andamento
-- e confrontá-las automaticamente na tela de validação de pedidos Bookinfo.
-- Idempotente (IF NOT EXISTS). PostgreSQL.

ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS bookinfo_campaigns_enabled BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS bookinfo_campaign (
    id SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    name VARCHAR(200) NOT NULL,
    filename VARCHAR(255),
    file_path VARCHAR(500),
    status VARCHAR(30) NOT NULL DEFAULT 'EM_ANDAMENTO',
    notes TEXT,
    total_rows INTEGER NOT NULL DEFAULT 0,
    total_cnpjs INTEGER NOT NULL DEFAULT 0,
    total_items INTEGER NOT NULL DEFAULT 0,
    total_units INTEGER NOT NULL DEFAULT 0,
    created_by_user_id INTEGER REFERENCES usr_user(id) ON DELETE SET NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_bookinfo_campaign_company_id ON bookinfo_campaign (company_id);
CREATE INDEX IF NOT EXISTS ix_bookinfo_campaign_status ON bookinfo_campaign (status);
CREATE INDEX IF NOT EXISTS ix_bookinfo_campaign_created_by ON bookinfo_campaign (created_by_user_id);

CREATE TABLE IF NOT EXISTS bookinfo_campaign_item (
    id SERIAL PRIMARY KEY,
    campaign_id INTEGER NOT NULL REFERENCES bookinfo_campaign(id) ON DELETE CASCADE,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    cnpj VARCHAR(20) NOT NULL,
    customer_name VARCHAR(255),
    isbn13 VARCHAR(32) NOT NULL,
    title VARCHAR(255),
    expected_qty INTEGER NOT NULL DEFAULT 0,
    reconciled_qty INTEGER NOT NULL DEFAULT 0,
    source_rows INTEGER NOT NULL DEFAULT 1,
    status VARCHAR(30) NOT NULL DEFAULT 'PENDENTE',
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
    CONSTRAINT uix_bk_camp_item_cnpj_isbn UNIQUE (campaign_id, cnpj, isbn13)
);

CREATE INDEX IF NOT EXISTS ix_bookinfo_campaign_item_campaign_id ON bookinfo_campaign_item (campaign_id);
CREATE INDEX IF NOT EXISTS ix_bookinfo_campaign_item_company_id ON bookinfo_campaign_item (company_id);
CREATE INDEX IF NOT EXISTS ix_bookinfo_campaign_item_cnpj ON bookinfo_campaign_item (cnpj);
CREATE INDEX IF NOT EXISTS ix_bookinfo_campaign_item_isbn13 ON bookinfo_campaign_item (isbn13);
CREATE INDEX IF NOT EXISTS ix_bk_camp_item_company_cnpj ON bookinfo_campaign_item (company_id, cnpj);

CREATE TABLE IF NOT EXISTS bookinfo_campaign_order_link (
    id SERIAL PRIMARY KEY,
    campaign_id INTEGER NOT NULL REFERENCES bookinfo_campaign(id) ON DELETE CASCADE,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    cnpj VARCHAR(20) NOT NULL,
    order_external_id VARCHAR(100) NOT NULL,
    order_id INTEGER REFERENCES ord_order(id) ON DELETE SET NULL,
    pedido_cliente VARCHAR(100),
    matched_isbns INTEGER NOT NULL DEFAULT 0,
    matched_units INTEGER NOT NULL DEFAULT 0,
    items_json TEXT,
    reconciled_by_user_id INTEGER REFERENCES usr_user(id) ON DELETE SET NULL,
    reconciled_at TIMESTAMP NOT NULL DEFAULT NOW(),
    CONSTRAINT uix_bk_camp_order_link UNIQUE (campaign_id, order_external_id)
);

CREATE INDEX IF NOT EXISTS ix_bookinfo_campaign_order_link_campaign_id ON bookinfo_campaign_order_link (campaign_id);
CREATE INDEX IF NOT EXISTS ix_bookinfo_campaign_order_link_company_id ON bookinfo_campaign_order_link (company_id);
CREATE INDEX IF NOT EXISTS ix_bookinfo_campaign_order_link_cnpj ON bookinfo_campaign_order_link (cnpj);
CREATE INDEX IF NOT EXISTS ix_bookinfo_campaign_order_link_ext_id ON bookinfo_campaign_order_link (order_external_id);
CREATE INDEX IF NOT EXISTS ix_bk_camp_order_link_company_cnpj ON bookinfo_campaign_order_link (company_id, cnpj);
