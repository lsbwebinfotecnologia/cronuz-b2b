-- Altera a coluna bookinfo_api_key da tabela cmp_settings de VARCHAR(255) para TEXT
-- Motivo: tokens Bearer JWT RS256 da Bookinfo possuem ~700 a 1200 caracteres, estourando VARCHAR(255)
-- com erro psycopg2.errors.StringDataRightTruncation tanto no painel Master quanto no Seller.
-- No PostgreSQL, ALTER COLUMN VARCHAR(255) TYPE TEXT é instantâneo (metadata-only, sem rewrite de tabela).

ALTER TABLE cmp_settings
    ALTER COLUMN bookinfo_api_key TYPE TEXT;
