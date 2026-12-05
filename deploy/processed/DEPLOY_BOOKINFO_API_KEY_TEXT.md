# Deploy — Expansão da coluna `cmp_settings.bookinfo_api_key` (`VARCHAR(255)` → `TEXT`)

## Contexto
Ao salvar o Token Bearer da Bookinfo (JWT RS256 com ~700–1200 caracteres) tanto no painel **Master** (`/companies/[id]/bookinfo`) quanto no painel **Seller** (`/settings` → aba Bookinfo), o endpoint `PUT /companies/{id}/settings` retornava HTTP 500:

```text
sqlalchemy.exc.DataError: (psycopg2.errors.StringDataRightTruncation) value too long for type character varying(255)
[SQL: UPDATE cmp_settings SET bookinfo_api_key=%(bookinfo_api_key)s, ...]
```

## Alterações Incluídas
1. **Banco de Dados (PostgreSQL)**: [`deploy/alter_cmp_settings_bookinfo_api_key_text.sql`](alter_cmp_settings_bookinfo_api_key_text.sql)
   - Altera `cmp_settings.bookinfo_api_key` de `VARCHAR(255)` para `TEXT` (operação metadata-only instantânea no PostgreSQL).
2. **Backend**: `backend/app/models/company_settings.py`
   - Atualiza `CompanySettings.bookinfo_api_key` para `Column(Text, nullable=True)`.
3. **Frontend**: `frontend/src/app/(dashboard)/settings/BookinfoTab.tsx`
   - Executa o salvamento de `integrators` sequencialmente antes de `PUT /companies/{id}/settings` (evitando race condition no campo `Ambiente` ou criação duplicada de integrador) e exibe o detalhe real de erro da API no toast caso ocorra falha.

## Passo a Passo em Produção (`64.23.182.183`)
```bash
# 1. Atualizar código
cd /var/www/cronuz && git pull origin main

# 2. Aplicar alteração de coluna no PostgreSQL (instantâneo)
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/alter_cmp_settings_bookinfo_api_key_text.sql

# 3. Validar coluna alterada
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -c "SELECT table_name, column_name, data_type, character_maximum_length FROM information_schema.columns WHERE table_name = 'cmp_settings' AND column_name = 'bookinfo_api_key';"

# 4. Reiniciar Backend
systemctl restart cronuz-backend

# 5. Build e Restart do Frontend
cd /var/www/cronuz/frontend && npm run build
pm2 restart cronuz-frontend

# 6. Validação Final
curl -s -o /dev/null -w 'Backend: %{http_code}\n' http://localhost:8000/dashboard/metrics -H 'Authorization: Bearer test'
curl -s -o /dev/null -w 'Frontend: %{http_code}\n' http://localhost:3000
```

## Pós-Deploy
Após confirmar o sucesso em produção, mover `deploy/alter_cmp_settings_bookinfo_api_key_text.sql` e `deploy/DEPLOY_BOOKINFO_API_KEY_TEXT.md` para `deploy/processed/`.
