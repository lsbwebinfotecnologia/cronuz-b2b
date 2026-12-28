# Roteiro de Deploy — Bookinfo: Fluxo Sequencial + Alterar Pedido Origem (API Hórus)

## 1. Alteração de Banco de Dados (PostgreSQL Produção)

Executar antes de reiniciar o backend em produção (`64.23.182.183`):

```bash
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/migrate_bookinfo_edit_origin_order.sql
```

SQL aplicado (`deploy/migrate_bookinfo_edit_origin_order.sql`):
```sql
ALTER TABLE cmp_settings
ADD COLUMN IF NOT EXISTS bookinfo_allow_edit_origin_order BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE ord_order_item
ADD COLUMN IF NOT EXISTS is_manual_added BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE ord_order_item
ADD COLUMN IF NOT EXISTS manual_edited BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE ord_order_item
ADD COLUMN IF NOT EXISTS original_quantity_requested INTEGER NULL;

ALTER TABLE ord_order_item
ADD COLUMN IF NOT EXISTS original_partner_discount NUMERIC(8, 4) NULL;
```

## 2. Deploy de Código e Serviços

```bash
cd /var/www/cronuz && git pull origin main
systemctl restart cronuz-backend
cd /var/www/cronuz/frontend && npm run build
pm2 restart cronuz-frontend
```

## 3. Validação Pós-Deploy

```bash
systemctl is-active cronuz-backend
ps aux | grep -E 'uvicorn|gunicorn' | grep -v grep
curl -s -o /dev/null -w 'Backend /docs: %{http_code}\n' http://localhost:8000/docs
curl -s -o /dev/null -w 'Frontend :3000: %{http_code}\n' http://localhost:3000
```

Após finalizar o deploy com sucesso, mover este documento e o arquivo `.sql` para `deploy/processed/`.
