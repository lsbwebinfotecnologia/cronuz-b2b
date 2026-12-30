# Roteiro de Deploy — Horus Direct: Precificação Direta de PDV

> **Branch de desenvolvimento:** `feat/horus-direct-precificacao-pdv`
> **Banco de Dados:** PostgreSQL (`cronuz_b2b`)
> **Módulo:** Horus Direct → Precificação de PDV (`/horus-direct/precificacao-pdv`)

---

## 1. Alterações no Banco de Dados (PostgreSQL)

Executar o script idempotente [`deploy/migration_horus_precificacao_pdv.sql`](./migration_horus_precificacao_pdv.sql) no PostgreSQL de produção:

```bash
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/migration_horus_precificacao_pdv.sql
```

### Resumo das alterações DDL:
1. **`cmp_settings`**:
   - Adiciona coluna `horus_sql_feature_precificacao_pdv BOOLEAN NOT NULL DEFAULT FALSE`.
2. **`horus_pdv_pricing_batch`**:
   - Nova tabela para controle de lotes de precificação PDV, progresso em tempo real, validação pós-gravação no Horus e **snapshot de backup completo** (`backup_snapshot` em `JSONB`) capturado antes de qualquer alteração nas tabelas `NF_SERIEPARAM_DESC` e `NF_SERIEPARAM_ASC`, viabilizando reversão (rollback) em 1 clique.

---

## 2. Deploy da Aplicação (somente após autorização explícita)

```bash
cd /var/www/cronuz && git pull origin main
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/migration_horus_precificacao_pdv.sql
cd /var/www/cronuz/frontend && npm run build
pm2 restart cronuz-frontend
systemctl restart cronuz-backend
```

### Validação pós-deploy:
```bash
curl -s -o /dev/null -w 'Backend: %{http_code}\n' http://localhost:8000/dashboard/metrics -H 'Authorization: Bearer test'
curl -s -o /dev/null -w 'Frontend: %{http_code}\n' http://localhost:3000
```

## 3. Ativação por Seller (Painel Master)
1. Acessar **Empresas → Módulos** do seller (ex.: *PAISAGEM LIVRARIA - POMPEIA*).
2. Na seção **Horus SQL Direct**, ativar o toggle **Precificação de PDV**.
3. O item **Precificação de PDV** passará a aparecer no menu **Horus Direct**.

---

> Após deploy finalizado com sucesso, mover este arquivo e `migration_horus_precificacao_pdv.sql` para `deploy/processed/`.
