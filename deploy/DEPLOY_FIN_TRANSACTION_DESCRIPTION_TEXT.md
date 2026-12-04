# Deploy — Expansão da coluna `description` (`VARCHAR(500)` → `TEXT`) em `fin_transaction` e `fin_cashflow_log`

## Contexto
Ao agrupar múltiplos lançamentos financeiros (`POST /financial/installments/group`) — especialmente ao reagrupar lançamentos que já foram consolidados anteriormente — a composição contábil ultrapassava 500 caracteres, gerando erro PostgreSQL:

```text
(psycopg2.errors.StringDataRightTruncation) value too long for type character varying(500)
```

Além disso, ao conciliar posteriormente um título agrupado no extrato bancário (`fin_cashflow_log`), a descrição da baixa (`Baixa de: {trans.description} (Parc {inst.number})`) também ficaria sujeita ao mesmo limite de 500 caracteres.

## Alterações Incluídas
1. **Banco de Dados (PostgreSQL)**: [`deploy/alter_fin_transaction_description_text.sql`](alter_fin_transaction_description_text.sql)
   - Altera `fin_transaction.description` de `VARCHAR(500)` para `TEXT` (operação metadata-only no PostgreSQL, sem bloqueio prolongado nem rewrite da tabela).
   - Altera `fin_cashflow_log.description` de `VARCHAR(500)` para `TEXT`.
2. **Backend**: `backend/app/models/financial.py`
   - Atualiza `FinancialTransaction.description` e `FinancialCashFlowLog.description` para `Column(Text, nullable=False)`.
3. **Frontend**: `frontend/src/app/(dashboard)/financial/page.tsx`
   - Ao abrir o modal **Agrupar Lançamentos Previstos**, achata automaticamente agrupamentos anteriores em uma lista plana e remove tags `[AGRUPADO NA PARCELA #...]` redundantes, evitando crescimento recursivo do texto.

## Passo a Passo em Produção (`64.23.182.183`)
```bash
# 1. Atualizar código
cd /var/www/cronuz && git pull origin main

# 2. Aplicar alteração de coluna no PostgreSQL (instantâneo)
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/alter_fin_transaction_description_text.sql

# 3. Validar colunas alteradas
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -c "\d fin_transaction" -c "\d fin_cashflow_log"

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
Após confirmar o sucesso em produção, mover `deploy/alter_fin_transaction_description_text.sql` e `deploy/DEPLOY_FIN_TRANSACTION_DESCRIPTION_TEXT.md` para `deploy/processed/`.
