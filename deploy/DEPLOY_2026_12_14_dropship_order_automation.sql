-- Automação de recebimento e envio de pedidos Dropship (Hub-Erdos -> Cronuz -> Hórus)
-- Data: 2026-12-14

-- 1. Campos de configuração da automação de pedidos em dsp_config
ALTER TABLE dsp_config
    ADD COLUMN IF NOT EXISTS order_sync_interval_min INTEGER NOT NULL DEFAULT 30,
    ADD COLUMN IF NOT EXISTS order_sync_last_run TIMESTAMPTZ NULL,
    ADD COLUMN IF NOT EXISTS order_sync_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS order_auto_send_horus BOOLEAN NOT NULL DEFAULT TRUE;

-- 2. Campos de rastreamento do último erro e progresso de envio em dsp_order
ALTER TABLE dsp_order
    ADD COLUMN IF NOT EXISTS last_sync_error TEXT NULL,
    ADD COLUMN IF NOT EXISTS last_sync_error_at TIMESTAMPTZ NULL,
    ADD COLUMN IF NOT EXISTS horus_send_state JSON NULL;

-- 3. Tabela de histórico de execuções de sync/envio de pedidos Dropship
CREATE TABLE IF NOT EXISTS dsp_order_sync_log (
    id SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id),
    triggered_by VARCHAR(50) NOT NULL DEFAULT 'manual',
    status VARCHAR(20) NOT NULL,
    credentials_checked INTEGER NOT NULL DEFAULT 0,
    orders_received INTEGER NOT NULL DEFAULT 0,
    orders_updated INTEGER NOT NULL DEFAULT 0,
    orders_sent_horus INTEGER NOT NULL DEFAULT 0,
    orders_partial_horus INTEGER NOT NULL DEFAULT 0,
    orders_failed INTEGER NOT NULL DEFAULT 0,
    details_payload JSONB NULL,
    error_msg TEXT NULL,
    executed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    erdos_credential_id INTEGER NULL REFERENCES dsp_erdos_credential(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_dsp_order_sync_log_company ON dsp_order_sync_log (company_id);
CREATE INDEX IF NOT EXISTS idx_dsp_order_sync_log_executed_at ON dsp_order_sync_log (executed_at);
CREATE INDEX IF NOT EXISTS idx_dsp_order_sync_log_cred ON dsp_order_sync_log (erdos_credential_id);
