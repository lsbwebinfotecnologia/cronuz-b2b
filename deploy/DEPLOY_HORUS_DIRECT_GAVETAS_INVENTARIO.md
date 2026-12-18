# Roteiro de Deploy — Conexão Horus Direct (Inventário + Endereçamento / Gavetas `ITENS_LOCAL`)

## Resumo das Alterações de Banco de Dados (PostgreSQL)

1. **`prd_product_address`**:
   - `quantity INTEGER NOT NULL DEFAULT 0`: quantidade distribuída do produto naquele endereço físico no Cronuz (suporta multi-endereço com saldo dividido).
   - `is_default BOOLEAN NOT NULL DEFAULT FALSE`: indica qual endereço é o **Endereço Padrão** para sincronização com o campo `NOM_GAVETA` da tabela `ITENS_LOCAL` no Horus ERP (que aceita 1 gaveta por `(COD_EMPRESA, COD_FILIAL, COD_LOCAL, COD_ITEM)`).
   - `horus_synced_at TIMESTAMP NULL`: carimbo de data/hora da última sincronização bem-sucedida da gaveta no Horus.
   - Índice composto `idx_prd_product_address_lookup (company_id, branch_id, isbn)`.
2. **`inv_inventory`**:
   - `branch_id INTEGER NULL REFERENCES cmp_seller_branch(id) ON DELETE SET NULL`: vínculo da filial do inventário.
   - `cod_local_estoque VARCHAR(50) NULL`: local de estoque configurado na filial.
3. **`inv_inventory_item`**:
   - `horus_cod_item VARCHAR(50) NULL`: código interno (`COD_ITEM`) no Horus para acelerar a sincronização pós-inventário.

## Comandos para Execução em Produção (quando autorizado)

```bash
# 1. Atualizar código
cd /var/www/cronuz && git pull origin main

# 2. Aplicar migration no PostgreSQL de produção
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/DEPLOY_HORUS_DIRECT_GAVETAS_INVENTARIO.sql

# 3. Reiniciar Backend
systemctl restart cronuz-backend

# 4. Build e Restart Frontend
cd /var/www/cronuz/frontend && npm run build
pm2 restart cronuz-frontend

# 5. Validar serviços
curl -s -o /dev/null -w 'Backend: %{http_code}\n' http://localhost:8000/openapi.json
curl -s -o /dev/null -w 'Frontend: %{http_code}\n' http://localhost:3000
```

> Após a execução com sucesso em produção, mover este arquivo e o `.sql` correspondente para `deploy/processed/`.
