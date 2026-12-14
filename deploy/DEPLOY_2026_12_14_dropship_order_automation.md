# Deploy — Automação de Recebimento e Envio de Pedidos Dropship (Hub-Erdos → Cronuz → Hórus)

## 1. Alterações de Banco de Dados (PostgreSQL)
Executar no banco `cronuz_b2b`:
```bash
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/DEPLOY_2026_12_14_dropship_order_automation.sql
```
Resumo das alterações:
- `dsp_config`: adição de `order_sync_interval_min` (default `30`), `order_sync_last_run`, `order_sync_enabled` (default `false`), `order_auto_send_horus` (default `true`).
- `dsp_order`: adição de `last_sync_error`, `last_sync_error_at`, `horus_send_state`.
- `dsp_order_sync_log`: nova tabela de logs de execução + índices.

## 2. Backend & Frontend
- Backend: `systemctl restart cronuz-backend`
  - Novo job `job_sync_dropship_orders` no APScheduler (verifica a cada 5 min o intervalo configurado por seller).
  - Novos endpoints `/dropship/orders/{company_id}/sync-and-send`, `/dropship/orders/{company_id}/sync-logs`, `/dropship/orders/{company_id}/sync-config`.
- Frontend: `cd /var/www/cronuz/frontend && npm run build && pm2 restart cronuz-frontend`
  - Abas **Pedidos (Erdos → Hórus)** e **Estoque (Hórus → Erdos)** em `/orders/dropship/stock-logs`.
  - Indicador de erro automático em `/orders/dropship` e `/orders/dropship/[orderId]`.
