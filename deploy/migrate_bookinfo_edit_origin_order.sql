-- Migration: Módulo "Alterar Pedido Origem (Bookinfo)" + Auditoria Original vs. Manual
-- 1. Flag booleana por seller na tabela cmp_settings (padrão FALSE)
ALTER TABLE cmp_settings
ADD COLUMN IF NOT EXISTS bookinfo_allow_edit_origin_order BOOLEAN NOT NULL DEFAULT FALSE;

-- 2. Campos de rastreamento Original vs. Alterado/Adicionado Manualmente na tabela ord_order_item
ALTER TABLE ord_order_item
ADD COLUMN IF NOT EXISTS is_manual_added BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE ord_order_item
ADD COLUMN IF NOT EXISTS manual_edited BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE ord_order_item
ADD COLUMN IF NOT EXISTS original_quantity_requested INTEGER NULL;

ALTER TABLE ord_order_item
ADD COLUMN IF NOT EXISTS original_partner_discount NUMERIC(8, 4) NULL;
