# Deploy — Controle de Filiais (`allowed_branch_ids`) e Assuntos de Relatórios (`allowed_report_topics`) por Login Seller

## Contexto
Permite configurar individualmente no cadastro/edição de cada login do Seller (`/companies/[id]/users` e `/companies/[id]/users/new`):
1. **Filiais / Lojas Liberadas (`allowed_branch_ids`)**: restringe o usuário a visualizar e consultar dados somente das filiais (`cmp_seller_branch`) liberadas para ele (com enforcement real no backend nos módulos Horus Direct, Logística, PDV e SEFAZ).
2. **Assuntos de Relatórios Liberados (`allowed_report_topics`)**: restringe o módulo **Relatórios Dinâmicos** apenas aos assuntos permitidos (Estoque, Vendas, Notas Fiscais, Fornecedores, Clientes, Contas a Receber, Contas a Pagar, Fluxo de Caixa), bloqueando também na API e no Copiloto IA qualquer consulta a assuntos não autorizados.

Usuários existentes permanecem com ambos os campos `NULL` (**Todas as Filiais** e **Todos os Assuntos** — 100% retrocompatível).

## Alterações Incluídas
1. **Banco de Dados (PostgreSQL)**: [`deploy/alter_usr_user_branch_and_report_scope.sql`](alter_usr_user_branch_and_report_scope.sql)
   - `ALTER TABLE usr_user ADD COLUMN IF NOT EXISTS allowed_branch_ids JSON;`
   - `ALTER TABLE usr_user ADD COLUMN IF NOT EXISTS allowed_report_topics JSON;`
2. **Backend**:
   - `backend/app/core/user_scope.py` (helper centralizado de enforcement de filiais e assuntos)
   - `backend/app/models/user.py`, `backend/app/schemas/user.py`, `backend/app/api/auth.py`, `backend/app/api/dashboard.py`, `backend/app/api/companies.py` (`GET /companies/{id}/branches`), `backend/main.py`
   - Enforcement em `horus_dynamic_reports.py`, `horus_analise_itens.py`, `horus_daily_financial.py`, `horus_supplier_consignment.py`, `horus_purchases.py`, `horus_logistics.py`, `pos.py` e `sefaz_download.py`.
3. **Frontend**:
   - `userPermissionsConfig.ts`, `UserAccessForm.tsx`, `companies/[id]/users/page.tsx`, `companies/[id]/users/new/page.tsx`
   - `horus-direct/relatorios-dinamicos/page.tsx` (seleção dinâmica do primeiro assunto disponível no `bootstrap`).

## Passo a Passo em Produção (`64.23.182.183`)
```bash
# 1. Atualizar código
cd /var/www/cronuz && git pull origin main

# 2. Aplicar migration no PostgreSQL
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/alter_usr_user_branch_and_report_scope.sql

# 3. Validar colunas criadas
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -c "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'usr_user' AND column_name IN ('allowed_branch_ids', 'allowed_report_topics');"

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
Após confirmar o sucesso em produção, mover `deploy/alter_usr_user_branch_and_report_scope.sql` e `deploy/DEPLOY_USER_BRANCH_AND_REPORT_SCOPE.md` para `deploy/processed/`.
