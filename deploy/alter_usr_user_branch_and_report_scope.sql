-- Adiciona colunas de escopo granular por login Seller na tabela usr_user:
--   - allowed_branch_ids (JSON): lista de IDs de cmp_seller_branch liberados para o usuário (NULL = todas as filiais)
--   - allowed_report_topics (JSON): lista de assuntos/dataset_ids de Relatórios Dinâmicos liberados (NULL = todos os assuntos)
-- Operação 100% aditiva, instantânea no PostgreSQL e retrocompatível com logins existentes.

ALTER TABLE usr_user
    ADD COLUMN IF NOT EXISTS allowed_branch_ids JSON;

ALTER TABLE usr_user
    ADD COLUMN IF NOT EXISTS allowed_report_topics JSON;
