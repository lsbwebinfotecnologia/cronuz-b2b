-- ============================================================================
-- DEPLOY SQL — Módulo Horus Direct: Fechamento de Eventos (Pré-Venda NFC-e/PDV)
-- Banco: PostgreSQL (cronuz_b2b)
-- Data: 2026-12-10
-- ============================================================================

-- 1. Feature flag em cmp_settings (habilitada por seller no painel Master)
ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS horus_sql_feature_fechamento_eventos BOOLEAN NOT NULL DEFAULT FALSE;

-- 2. Tabela de Modelos Reutilizáveis de Planilhas de Eventos
CREATE TABLE IF NOT EXISTS horus_event_closing_template (
    id SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    created_by_user_id INTEGER NULL REFERENCES usr_user(id) ON DELETE SET NULL,
    name VARCHAR(150) NOT NULL,
    mode VARCHAR(30) NOT NULL DEFAULT 'CONSOLIDATED',
    sheet_name VARCHAR(120) NULL,
    payment_sheet_name VARCHAR(120) NULL,
    header_row INTEGER NOT NULL DEFAULT 1,
    column_mapping JSONB NOT NULL DEFAULT '{}'::jsonb,
    payment_mapping JSONB NOT NULL DEFAULT '{}'::jsonb,
    rules_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    default_pdve_code INTEGER NULL,
    default_customer_code INTEGER NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_horus_evt_tpl_company_id
    ON horus_event_closing_template (company_id);
CREATE INDEX IF NOT EXISTS ix_horus_evt_tpl_company_name
    ON horus_event_closing_template (company_id, name);

-- 3. Tabela de Lotes de Fechamento de Eventos enviados ao Horus
CREATE TABLE IF NOT EXISTS horus_event_closing_batch (
    id SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    user_id INTEGER NULL REFERENCES usr_user(id) ON DELETE SET NULL,
    pos_session_id INTEGER NULL REFERENCES pos_session(id) ON DELETE SET NULL,
    template_id INTEGER NULL REFERENCES horus_event_closing_template(id) ON DELETE SET NULL,
    title VARCHAR(255) NOT NULL,
    source_type VARCHAR(40) NOT NULL,
    source_reference VARCHAR(255) NULL,
    event_base_date DATE NULL,
    cod_empresa INTEGER NOT NULL,
    cod_filial INTEGER NOT NULL,
    cod_pdve INTEGER NOT NULL,
    nom_pdve VARCHAR(150) NULL,
    cod_pdv INTEGER NOT NULL,
    nf_serieparam INTEGER NOT NULL,
    cod_local INTEGER NOT NULL,
    nro_caixa INTEGER NOT NULL,
    tpo_nf VARCHAR(20) NOT NULL DEFAULT 'NFCe',
    cod_cli INTEGER NOT NULL,
    nom_cli VARCHAR(255) NULL,
    max_coupon_amount NUMERIC(12, 2) NOT NULL DEFAULT 10000.00,
    split_mode VARCHAR(30) NOT NULL DEFAULT 'AUTO_CAP',
    requested_coupon_count INTEGER NULL,
    total_items_qty INTEGER NOT NULL DEFAULT 0,
    total_gross_amount NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
    total_discount_amount NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
    total_net_amount NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
    coupons_count INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(30) NOT NULL DEFAULT 'SENT',
    summary_json JSONB NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_horus_evt_batch_company_id
    ON horus_event_closing_batch (company_id);
CREATE INDEX IF NOT EXISTS ix_horus_evt_batch_status
    ON horus_event_closing_batch (status);
CREATE INDEX IF NOT EXISTS ix_horus_evt_batch_company_created
    ON horus_event_closing_batch (company_id, created_at);

-- 4. Tabela de Cupons Gerados no Horus (NF_SERIE) por Lote
CREATE TABLE IF NOT EXISTS horus_event_closing_coupon (
    id SERIAL PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES horus_event_closing_batch(id) ON DELETE CASCADE,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    source_pos_sale_id INTEGER NULL REFERENCES pos_sale(id) ON DELETE SET NULL,
    coupon_seq INTEGER NOT NULL DEFAULT 1,
    horus_cod_serie INTEGER NULL,
    horus_nf_serie_label VARCHAR(30) NULL,
    horus_cod_serie_orig VARCHAR(40) NULL,
    source_coupon_ref VARCHAR(100) NULL,
    sale_date DATE NULL,
    items_count INTEGER NOT NULL DEFAULT 0,
    total_qty INTEGER NOT NULL DEFAULT 0,
    subtotal_gross NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
    total_discount NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
    total_net NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
    payments_json JSONB NULL,
    items_json JSONB NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'SENT',
    error_message TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_horus_evt_coupon_batch_id
    ON horus_event_closing_coupon (batch_id);
CREATE INDEX IF NOT EXISTS ix_horus_evt_coupon_company_id
    ON horus_event_closing_coupon (company_id);
CREATE INDEX IF NOT EXISTS ix_horus_evt_coupon_pos_sale_id
    ON horus_event_closing_coupon (source_pos_sale_id);
CREATE INDEX IF NOT EXISTS ix_horus_evt_coupon_cod_serie
    ON horus_event_closing_coupon (horus_cod_serie);
CREATE INDEX IF NOT EXISTS ix_horus_evt_coupon_company_serie
    ON horus_event_closing_coupon (company_id, horus_cod_serie);
