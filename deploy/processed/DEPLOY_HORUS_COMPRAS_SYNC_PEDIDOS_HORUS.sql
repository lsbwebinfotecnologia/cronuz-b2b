-- =============================================================================
-- DEPLOY SQL: Compras Horus — Sincronização Automática de Pedidos de Pendência e Gerados no Horus (AB/AP/AE)
-- Data: 2026-11-30
-- Banco: PostgreSQL (cronuz_b2b)
-- Idempotente (seguro para múltiplas execuções, sem UPDATE/DELETE)
-- =============================================================================

ALTER TABLE pur_horus_order
    ADD COLUMN IF NOT EXISTS horus_cod_pedido_origem INTEGER NULL;

ALTER TABLE pur_horus_order
    ADD COLUMN IF NOT EXISTS order_origin VARCHAR(25) NOT NULL DEFAULT 'CRONUZ';

CREATE INDEX IF NOT EXISTS ix_pur_horus_order_origin
    ON pur_horus_order (company_id, order_origin);

CREATE INDEX IF NOT EXISTS ix_pur_horus_order_ped_origem
    ON pur_horus_order (company_id, horus_cod_pedido_origem);
