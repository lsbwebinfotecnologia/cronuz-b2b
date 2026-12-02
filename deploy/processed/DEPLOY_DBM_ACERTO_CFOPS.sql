-- ============================================================================
-- DEPLOY: DBM Mesa — CFOPs de Acerto Configuráveis por Seller
-- Banco: PostgreSQL (cronuz_b2b)
-- Data: 2026-12-02
-- Descrição: Adiciona coluna acerto_cfops em cmp_settings com padrão
--            '5113,5114,6113,6114' para uso na aba e card de Último Acerto
--            do DBM Order (/proposals/desk).
-- ============================================================================

ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS acerto_cfops VARCHAR(500) DEFAULT '5113,5114,6113,6114';

COMMENT ON COLUMN cmp_settings.acerto_cfops IS
    'Lista de CFOPs de Acerto de Consignação separados por vírgula (padrão: 5113,5114,6113,6114).';
