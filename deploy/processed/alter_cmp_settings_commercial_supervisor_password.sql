-- Migração PostgreSQL: Senha de Supervisor Comercial (hash bcrypt) em cmp_settings
-- Utilizada para autorizar exceções comerciais fora da política (ex.: desconto fora da regra Horus no Bookinfo Hub)

ALTER TABLE cmp_settings
    ADD COLUMN IF NOT EXISTS commercial_supervisor_password_hash VARCHAR(255);
