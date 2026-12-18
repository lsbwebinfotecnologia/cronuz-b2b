-- ============================================================================
-- MIGRATION: Horus Direct <-> Inventário & Endereçamento (Gavetas ITENS_LOCAL)
-- Banco: PostgreSQL (cronuz_b2b)
-- Idempotente (seguro para re-execução)
-- ============================================================================

-- 1. Evolução de prd_product_address (Multi-endereço com quantidade distribuída + Endereço Padrão Horus + Auditoria Sync)
ALTER TABLE prd_product_address
    ADD COLUMN IF NOT EXISTS quantity INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS is_default BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS horus_synced_at TIMESTAMP NULL;

CREATE INDEX IF NOT EXISTS idx_prd_product_address_lookup
    ON prd_product_address (company_id, branch_id, isbn);

-- Marca automaticamente o primeiro endereço de cada (company_id, branch_id, cod_local_estoque, isbn)
-- como padrão caso o grupo ainda não possua nenhum is_default = TRUE.
WITH ranked AS (
    SELECT
        id,
        ROW_NUMBER() OVER (
            PARTITION BY company_id, branch_id, COALESCE(cod_local_estoque, ''), isbn
            ORDER BY quantity DESC, updated_at DESC, id ASC
        ) AS rn,
        BOOL_OR(is_default) OVER (
            PARTITION BY company_id, branch_id, COALESCE(cod_local_estoque, ''), isbn
        ) AS has_default
    FROM prd_product_address
)
UPDATE prd_product_address p
SET is_default = TRUE
FROM ranked r
WHERE p.id = r.id
  AND r.rn = 1
  AND COALESCE(r.has_default, FALSE) = FALSE;

-- 2. Vínculo opcional de Filial e Local de Estoque no cabeçalho do Inventário (inv_inventory)
ALTER TABLE inv_inventory
    ADD COLUMN IF NOT EXISTS branch_id INTEGER NULL REFERENCES cmp_seller_branch(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS cod_local_estoque VARCHAR(50) NULL;

CREATE INDEX IF NOT EXISTS idx_inv_inventory_branch_id
    ON inv_inventory (branch_id);

-- 3. Código interno Horus (COD_ITEM) no catálogo do Inventário (inv_inventory_item)
ALTER TABLE inv_inventory_item
    ADD COLUMN IF NOT EXISTS horus_cod_item VARCHAR(50) NULL;

CREATE INDEX IF NOT EXISTS idx_inv_item_horus_cod_item
    ON inv_inventory_item (horus_cod_item);
