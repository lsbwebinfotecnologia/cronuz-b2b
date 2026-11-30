# Roteiro de Deploy — Compras Horus: Sincronização de Pedidos de Pendência & Gerados no Horus (`AB` / `AP` / `AE`)

## 1. Alterações de Estrutura no Banco PostgreSQL (`cronuz_b2b`)
Adição das colunas de rastreio de origem em `pur_horus_order` para identificar pedidos criados pelo Cronuz (`CRONUZ`), pedidos de pendência gerados automaticamente pelo Horus (`HORUS_PENDENCIA`, incluindo vínculo com `COD_PEDIDO_ORIGEM`) e pedidos digitados diretamente no Horus (`HORUS_EXTERNO`):

- `pur_horus_order.horus_cod_pedido_origem` (`INTEGER NULL`)
- `pur_horus_order.order_origin` (`VARCHAR(25) NOT NULL DEFAULT 'CRONUZ'`)
- Índices `ix_pur_horus_order_origin` e `ix_pur_horus_order_ped_origem`

### Comando de Aplicação em Produção (`64.23.182.183`):
```bash
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/DEPLOY_HORUS_COMPRAS_SYNC_PEDIDOS_HORUS.sql
```

## 2. Alterações de Aplicação (Backend + Frontend)
- **Backend (`backend/app/api/horus_purchases.py` & `backend/app/models/horus_purchase.py`)**:
  - Sincronização automática em lote (`_sync_and_import_active_horus_orders`) de pedidos não finalizados (`STATUS_PEDIDO_COMPRA IN ('AB', 'AP', 'AE')` sem data de encerramento/cancelamento) gerados diretamente no Horus (incluindo saldos de pendência `COD_PEDIDO_ORIGEM`).
  - Importação sem consultas N+1 de cabeçalho (`PEDIDOS_COMPRA` + `FORNECEDORES_GERAL` + `OBS_PEDIDO_COMPRA`) e itens (`ITENS_PEDIDO_COMPRA` + `ITENS_ESTOQUE_GERAL` + `EDITORA`).
  - Endpoint `PATCH /horus-purchases/orders/{order_id}/gerar-pendencia` para edição instantânea de `GERAR_PEND` (`SIM` / `NÃO`).
- **Frontend (`frontend/src/app/(dashboard)/horus-direct/compras/page.tsx`)**:
  - Exibição automática dos pedidos gerados no Horus e de pendências (`AB`, `AP`, `AE`) na grade de `Pedidos`, com selo identificador (`Pendência #origem` / `Gerado no Horus`) e filtro rápido `Pendências / Horus`.
  - Edição interativa `SIM` / `NÃO` de `Gerar Pendência` na listagem e no cabeçalho do pedido.
