# Deploy: Senha de Supervisor Comercial + Opção de Envio de Valor Líquido (Bookinfo → Hórus)

## 1. Alteração de Banco de Dados (PostgreSQL)
Executar o script SQL de migração no banco de produção `cronuz_b2b`:

```bash
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b \
  -f /var/www/cronuz/deploy/alter_cmp_settings_commercial_supervisor_password.sql
```

### Validação da coluna criada
```bash
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b \
  -c "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'cmp_settings' AND column_name = 'commercial_supervisor_password_hash';"
```

## 2. Atualização do Código, Build e Reinício dos Serviços
```bash
cd /var/www/cronuz && git pull origin main
systemctl restart cronuz-backend
cd /var/www/cronuz/frontend && npm run build
pm2 restart cronuz-frontend
```

## 3. Validação Final
```bash
systemctl is-active cronuz-backend
curl -s -o /dev/null -w 'Backend /docs: %{http_code}\n' http://localhost:8000/docs
curl -s -o /dev/null -w 'Backend /dashboard/metrics: %{http_code}\n' http://localhost:8000/dashboard/metrics -H 'Authorization: Bearer test'
curl -s -o /dev/null -w 'Frontend: %{http_code}\n' http://localhost:3000
```

## 4. Pós-Deploy
- Mover este roteiro e o `.sql` para `deploy/processed/`.
- Orientar o Seller a definir a **Senha de Supervisor Comercial** em **Políticas Comerciais** (`/commercial-policies`) ou **Configurações → Central de Operações** (`/settings`).
