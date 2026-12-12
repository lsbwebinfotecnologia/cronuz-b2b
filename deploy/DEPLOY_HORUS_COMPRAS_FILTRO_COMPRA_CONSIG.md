# Roteiro de Deploy — Filtro `COMPRA_CONSIG` em Compras (Horus Direct)

## 1. Objetivo
Permitir configurar tanto **no cadastro do Seller** (`/companies/[id]/modules`) quanto **na configuração individual de cada Usuário** (`/companies/[id]/users`) a opção flegável para **sincronizar e visualizar apenas pedidos de Compra Direta (`COMPRA_CONSIG = 'N'`) e Entrada/Remessa em Consignação (`COMPRA_CONSIG = 'S'`)**, ocultando pedidos de **Acerto de Consignação (`COMPRA_CONSIG = 'P'` ou `'F'`)** gerados no Horus ERP.

---

## 2. Alterações de Banco de Dados (PostgreSQL Produção)

Executar o script [`deploy/DEPLOY_HORUS_COMPRAS_FILTRO_COMPRA_CONSIG.sql`](./DEPLOY_HORUS_COMPRAS_FILTRO_COMPRA_CONSIG.sql) no PostgreSQL do servidor de produção (`64.23.182.183`):

```bash
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/DEPLOY_HORUS_COMPRAS_FILTRO_COMPRA_CONSIG.sql
```

### Colunas Adicionadas (Idempotentes via `IF NOT EXISTS`):
1. `cmp_settings.horus_compras_only_direct_consig` (`BOOLEAN NOT NULL DEFAULT FALSE`):
   - Quando ativada no cadastro do Seller (**Módulos & Licenças → Horus Direct Compras**), restringe a sincronização e listagem de `PEDIDOS_COMPRA` a `COMPRA_CONSIG IN ('N', 'S')` para toda a empresa.
2. `usr_user.horus_compras_only_direct_consig` (`BOOLEAN NOT NULL DEFAULT FALSE`):
   - Quando flegada no login do operador (**Acessos e Logins → Gerenciar Acesso & Módulos**), restringe a sincronização e visualização na tela `/horus-direct/compras` daquele usuário exclusivamente a `COMPRA_CONSIG IN ('N', 'S')`.

*(Observação: `backend/main.py` também executa `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` na inicialização como camada extra de segurança).*

---

## 3. Passos de Deploy em Produção (`64.23.182.183`)

```bash
# 1. Atualizar repositório
cd /var/www/cronuz && git pull origin main

# 2. Aplicar migração PostgreSQL
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/DEPLOY_HORUS_COMPRAS_FILTRO_COMPRA_CONSIG.sql

# 3. Buildar Frontend e reiniciar serviços
cd /var/www/cronuz/frontend && npm run build
pm2 restart cronuz-frontend
systemctl restart cronuz-backend

# 4. Validar saúde dos serviços (HTTP 200) e ausência de workers zumbis
ps aux | grep -E 'uvicorn|gunicorn' | grep -v grep
curl -s -o /dev/null -w 'Backend Docs: %{http_code}\n' http://localhost:8000/docs
curl -s -o /dev/null -w 'Frontend: %{http_code}\n' http://localhost:3000

# 5. Após deploy validado, mover os arquivos de deploy para deploy/processed/
mv /var/www/cronuz/deploy/DEPLOY_HORUS_COMPRAS_FILTRO_COMPRA_CONSIG.* /var/www/cronuz/deploy/processed/
```
