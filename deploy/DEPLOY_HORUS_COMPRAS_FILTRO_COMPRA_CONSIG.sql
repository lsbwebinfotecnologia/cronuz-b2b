-- =============================================================================
-- DEPLOY SQL: Filtro de Sincronização e Visualização de Pedidos de Compra Horus
-- Identificador Horus (PEDIDOS_COMPRA.COMPRA_CONSIG):
--   'N' = Compra Direta / Firme
--   'S' = Entrada / Remessa em Consignação
--   'P' / 'F' = Acerto de Consignação (Parcial / Final)
-- =============================================================================

BEGIN;

-- 1. Flag global no cadastro do Seller (Módulos -> Horus Direct Compras)
ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS horus_compras_only_direct_consig BOOLEAN NOT NULL DEFAULT FALSE;

-- 2. Flag individual por Usuário do Seller (Acessos e Logins -> Configurar Usuário)
ALTER TABLE usr_user
    ADD COLUMN IF NOT EXISTS horus_compras_only_direct_consig BOOLEAN NOT NULL DEFAULT FALSE;

COMMIT;
