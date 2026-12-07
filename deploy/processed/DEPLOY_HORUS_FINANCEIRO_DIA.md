# Deploy — Módulo Horus Direct: Financeiro do Dia (Receber × Pagar)

## 1. Alterações no Banco de Dados PostgreSQL (`cronuz_b2b`)

Executar o comando SQL abaixo no PostgreSQL de produção (idempotente com `IF NOT EXISTS`):

```sql
ALTER TABLE cmp_settings
  ADD COLUMN IF NOT EXISTS horus_sql_feature_financeiro_dia BOOLEAN NOT NULL DEFAULT FALSE;
```

> Nota: O `backend/main.py` também executa este `ALTER TABLE ... IF NOT EXISTS` no startup, mas recomenda-se rodar manualmente antes do restart para auditoria limpa.

## 2. Verificação Pós-Deploy

1. Reiniciar backend (`systemctl restart cronuz-backend`) e verificar HTTP 200 na porta `8000`.
2. Compilar e reiniciar frontend (`npm run build && pm2 restart cronuz-frontend`).
3. No Painel Master (`/companies/[id]/modules`), habilitar o toggle **Financeiro do Dia (Receber × Pagar)** dentro das sub-funcionalidades do Horus SQL Direct para os sellers desejados.
4. No painel do Seller, validar o novo item **Financeiro do Dia** dentro do menu **Horus Direct** (`/horus-direct/financeiro-dia`).
