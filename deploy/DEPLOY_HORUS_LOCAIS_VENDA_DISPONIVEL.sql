-- ============================================================================
-- DEPLOY: Seleção Múltipla de Locais de Estoque do Horus nas Filiais + Análise/Compras
-- Módulos: Filiais (/logistics/branches), Análise de Itens (/horus-direct/analise-itens) e Compras (/horus-direct/compras)
-- Banco: PostgreSQL (cronuz_b2b)
-- ============================================================================

BEGIN;

ALTER TABLE cmp_seller_branch
    ADD COLUMN IF NOT EXISTS cod_local_estoque JSONB DEFAULT '[]'::jsonb;

ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS horus_analise_locais_config JSON;

COMMIT;
