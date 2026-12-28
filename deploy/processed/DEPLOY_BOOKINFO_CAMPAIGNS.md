# Deploy: Campanhas / Planilhas Consolidadas Bookinfo

Este roteiro descreve a implantação da funcionalidade de **Campanhas / Planilhas Consolidadas** dentro do módulo **Bookinfo Hub**.

## 1. O que foi implementado
- **Flag de ativação por Seller (`cmp_settings.bookinfo_campaigns_enabled`)**:
  - Desativada por padrão (`FALSE`). O módulo **Campanhas Bookinfo (Planilhas Consolidadas)** aparece no menu, na listagem e no painel de confronto apenas para sellers que tiverem essa flag ativada em **Configurações > Bookinfo** (Master ou Seller).
- **Novas tabelas PostgreSQL**:
  - `bookinfo_campaign`: cabeçalho da campanha/planilha (`EM_ANDAMENTO` ou `FINALIZADA`), suportando múltiplas campanhas ativas simultaneamente por seller.
  - `bookinfo_campaign_item`: itens consolidados por `(campaign_id, cnpj, isbn13)` somando quantidades repetidas na planilha.
  - `bookinfo_campaign_order_link`: rastreio idempotente dos pedidos Bookinfo já conciliados em cada campanha.
- **API Backend (`/bookinfo/campaigns/*`)**:
  - Upload seguro de planilhas `.xlsx` / `.csv` com trava rígida de **10 MB** (`HTTP 413`) e armazenamento isolado em `uploads/<company_id>/sheets/`.
  - Gestão de status (`EM_ANDAMENTO` / `FINALIZADA` / exclusão) e visualização detalhada agrupada por CNPJ.
  - Endpoint de confronto automático `GET /bookinfo/campaigns/confront/{order_id}` comparando os itens do pedido com todas as campanhas ativas do CNPJ + detecção de **outros pedidos pendentes para o mesmo CNPJ** (base local + fila Bookinfo).
  - Conciliação / desfazimento idempotente de pedidos (`POST/DELETE /bookinfo/campaigns/{campaign_id}/reconcile-order/{order_id}`).
- **Frontend**:
  - Nova página `/bookinfo/campaigns` acessível em **Bookinfo > Campanhas (Planilhas)** no menu lateral.
  - Painel automático **"Confronto de Campanha Ativa (Planilha Consolidada)"** dentro da tela de validação `/bookinfo/orders/[id]` (exibido apenas quando o CNPJ do pedido participa de 1 ou mais campanhas `EM_ANDAMENTO`).
  - Badge visual de **Campanha Ativa** na listagem `/bookinfo/orders`.

## 2. Banco de Dados (PostgreSQL Produção)
Executar o script idempotente no banco `cronuz_b2b`:

```bash
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/migrate_bookinfo_campaigns.sql
```

## 3. Deploy em Produção (quando autorizado)
```bash
ssh root@64.23.182.183 "
  cd /var/www/cronuz &&
  git pull origin main &&
  PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/migrate_bookinfo_campaigns.sql &&
  systemctl restart cronuz-backend &&
  cd /var/www/cronuz/frontend && npm run build &&
  pm2 restart cronuz-frontend
"
```

## 4. Validação Pós-Deploy
```bash
curl -s -o /dev/null -w 'Backend: %{http_code}\n' http://localhost:8000/health
curl -s -o /dev/null -w 'Frontend: %{http_code}\n' http://localhost:3000
```

Após deploy concluído com sucesso, mover `deploy/migrate_bookinfo_campaigns.sql` e `deploy/DEPLOY_BOOKINFO_CAMPAIGNS.md` para `deploy/processed/`.
