# Deploy — Dashboard de Vendas Horus Direct & Metas Mensais

## 1. Resumo das Alterações
* **Nova tabela PostgreSQL**: `horus_sales_goals` (metas mensais gerais da rede e individuais por Local de Estoque, nome/WhatsApp do gerente responsável e histórico enxuto de alterações em `history_json`).
* **Novas colunas em `cmp_settings`**:
  * `horus_sql_feature_dashboard_vendas BOOLEAN NOT NULL DEFAULT FALSE`
  * `horus_sql_feature_dashboard_consig_fornecedores BOOLEAN NOT NULL DEFAULT FALSE` (Acertos de Consignação — Fornecedores / Contratos Compra `'C'`)
  * `horus_sql_feature_dashboard_consig_clientes BOOLEAN NOT NULL DEFAULT FALSE` (Acertos de Consignação — Clientes / Contratos Venda `'V'`)
  * `horus_sql_feature_dashboard_consig_exposicao BOOLEAN NOT NULL DEFAULT FALSE` (Acertos de Consignação — Feiras & Eventos / Contratos Exposição `'E'`)
* **Backend**:
  * `backend/app/models/horus_sales_goal.py`
  * `backend/app/api/horus_sales_dashboard.py` (`/horus-direct/sales-dashboard/filters-meta`, `/overview`, `/consignment-overview`, `/goals`, `/goals/copy-previous`)
  * Integração em `backend/main.py`, `backend/app/api/horus_sql.py`, `backend/app/api/dashboard.py`, `backend/app/models/company_settings.py`, `backend/app/schemas/company_settings.py`.
* **Frontend (Mobile-First)**:
  * `frontend/src/app/(dashboard)/horus-direct/dashboard-vendas/` (`page.tsx`, `ConsignmentDashboardTab.tsx`, `GoalsModal.tsx`, `DailySalesChart.tsx`, `types.ts`)
  * Menu lateral (`Sidebar.tsx`), Painel Master de Módulos (`companies/[id]/modules/page.tsx`) e Permissões/Página Inicial de Usuários (`userPermissionsConfig.ts`).

---

## 2. Alteração no Banco de Dados PostgreSQL (Produção)
Executar o script idempotente [migrate_horus_sales_dashboard.sql](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/deploy/migrate_horus_sales_dashboard.sql):

```bash
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b \
  -f /var/www/cronuz/deploy/migrate_horus_sales_dashboard.sql
```

*(O `backend/main.py` também executa `Base.metadata.create_all` e `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` no startup como camada extra de segurança, mas o script SQL acima garante a migration explícita antes do restart.)*

---

## 3. Passos de Deploy em Produção (quando autorizado)
```bash
# 1. Atualizar código (branch main após merge aprovado)
cd /var/www/cronuz && git pull origin main

# 2. Aplicar migration PostgreSQL
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b \
  -f /var/www/cronuz/deploy/migrate_horus_sales_dashboard.sql

# 3. Reiniciar Backend e validar porta 8000
systemctl restart cronuz-backend
sleep 2
curl -s -o /dev/null -w 'Backend Health: %{http_code}\n' http://localhost:8000/health

# 4. Build e Restart do Frontend
cd /var/www/cronuz/frontend && npm run build
pm2 restart cronuz-frontend
curl -s -o /dev/null -w 'Frontend: %{http_code}\n' http://localhost:3000
```

## 4. Pós-Deploy (Ativação por Seller)
1. Acessar **Parceiros → Módulos** no Painel Master.
2. Na seção **Horus SQL Direct**, ativar o toggle **Horus Direct — Dashboard de Vendas & Metas Multi-Loja**.
3. Opcional: em **Parceiros → Usuários**, definir `/horus-direct/dashboard-vendas` como **Página Inicial** do login do empresário ou restringir `allowed_branch_ids` para gerentes de loja específica.
4. Após confirmar o deploy com sucesso, mover `deploy/DEPLOY_HORUS_SALES_DASHBOARD.md` e `deploy/migrate_horus_sales_dashboard.sql` para `deploy/processed/`.
