-- ============================================================================
-- DEPLOY: DBM Catálogo PDF (Configurações de Rodapé 4 Colunas & Cabeçalho)
-- Banco: PostgreSQL (cronuz_b2b)
-- Data: 2026-12-01
-- Descrição: Adiciona coluna JSON dbm_pdf_catalog_config na tabela cmp_settings
--            para armazenar site, e-mail, telefone, cidade e texto padrão do
--            relatório PDF Catálogo da Mesa DBM (/proposals/desk).
-- ============================================================================

ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS dbm_pdf_catalog_config JSON;

COMMENT ON COLUMN cmp_settings.dbm_pdf_catalog_config IS
    'Configurações do relatório PDF Catálogo DBM (website, email, phone, city, default_intro_html).';
