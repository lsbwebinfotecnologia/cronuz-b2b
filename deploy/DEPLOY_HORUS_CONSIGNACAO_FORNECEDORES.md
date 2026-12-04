# Deploy — Horus Direct: Acertos de Consignação com Fornecedores

## 1. Resumo das Alterações
- Nova sub-feature do Horus Direct: **`horus_sql_feature_consignacao_fornecedores`** em `cmp_settings` (ativável pelo Master em `/companies/[id]/modules`).
- Nova tabela de auditoria PostgreSQL: **`horus_supplier_consign_batch`** para rastreabilidade de lotes de levantamento, validação anti-negativação, exportação e acertos.
- Novo roteador backend: `backend/app/api/horus_supplier_consignment.py` (`/horus-supplier-consignment/*`).
- Nova tela frontend: `/horus-direct/consignacao-fornecedores` (visão massiva por fornecedor + grade analítica estilo Excel + seleção multi-filial e multi-local + Raio-X do Cálculo SPA + período automático desde último acerto + validação segura de geração de acerto).

## 2. Alteração no Banco de Dados PostgreSQL (Produção)
Executar antes de reiniciar o backend:

```bash
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b \
  -f /var/www/cronuz/deploy/DEPLOY_HORUS_CONSIGNACAO_FORNECEDORES.sql
```

## 3. Deploy da Aplicação (somente após aprovação e merge para `main`)
```bash
cd /var/www/cronuz && git pull origin main
systemctl restart cronuz-backend
cd /var/www/cronuz/frontend && npm run build
pm2 restart cronuz-frontend
```

## 4. Validação Pós-Deploy
```bash
curl -s -o /dev/null -w 'Backend: %{http_code}\n' http://localhost:8000/health
curl -s -o /dev/null -w 'Frontend: %{http_code}\n' http://localhost:3000
```

> Após a execução com sucesso em produção, mover `DEPLOY_HORUS_CONSIGNACAO_FORNECEDORES.sql` e `DEPLOY_HORUS_CONSIGNACAO_FORNECEDORES.md` para `deploy/processed/`.
