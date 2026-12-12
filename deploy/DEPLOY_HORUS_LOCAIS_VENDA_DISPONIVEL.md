# Deploy — Locais de Estoque Direto do Horus por Filial (`Filiais do Seller`, `Análise de Itens` & `Pedidos de Compra`) + Máscara/Validação de CNPJ

## Resumo das Alterações
1. **Seleção Direta e Múltipla de Locais do Horus no Cadastro da Filial (`/logistics/branches`)**:
   - `GET /logistics/branches/horus-catalog` consulta `LOCAL_ESTOQUE_GERAL` (fallback `LOCAL_ESTOQUE`) trazendo todos os locais ativos da filial no Horus, classificando-os automaticamente em **`Venda Disponível` (`STA_ARMAZENAGEM = 'V'`)** e **`Armazenagem / Avaria` (`STA_ARMAZENAGEM = 'A'`)**.
   - Permite flegar diretamente na configuração da filial quais locais de estoque ficarão ativos para visualização (`cmp_seller_branch.cod_local_estoque` + `cod_local`), com atalho rápido **`Marcar Venda Disponível`** e sincronização bidirecional automática com `cmp_settings.horus_analise_locais_config` (`Análise de Itens`, `Pedidos de Compra` e `Relatórios`).
2. **Máscara Automática e Validação Oficial de CNPJ em `/logistics/branches`**:
   - Campo de CNPJ com máscara em tempo real (`00.000.000/0000-00`), eliminando automaticamente caracteres não numéricos na digitação/colagem e na comparação com o Horus.
   - Validação real dos dígitos verificadores (Módulo 11 da Receita Federal) no frontend e no backend (`SellerBranchCreate` / `SellerBranchUpdate`), destacando CNPJs com dígito verificador incorreto, exibindo o CNPJ oficial do Horus na mensagem de divergência e oferecendo botão de correção com 1 clique (`Usar CNPJ oficial do Horus`).
3. **Padrão "Visualizar Tudo" e Filtro de Locais `Venda Disponível` em `Análise de Itens` & `Pedidos de Compra`**:
   - `Não mostrar E-books` inicia desmarcado (`false`) por padrão na Análise de Itens e exportação Excel.
   - Seletores rápidos de locais ativos integrados às filiais configuradas em `/logistics/branches`.

---

## 1. Alteração de Banco de Dados (PostgreSQL Produção)

Executar no servidor `64.23.182.183`:

```bash
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/DEPLOY_HORUS_LOCAIS_VENDA_DISPONIVEL.sql
```

---

## 2. Procedimento de Deploy (Produção `64.23.182.183`)

```bash
# 1. Atualizar código
cd /var/www/cronuz && git pull origin main

# 2. Aplicar DDL no PostgreSQL
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/DEPLOY_HORUS_LOCAIS_VENDA_DISPONIVEL.sql

# 3. Reiniciar Backend
systemctl restart cronuz-backend

# 4. Build e Restart do Frontend
cd /var/www/cronuz/frontend && npm run build
pm2 restart cronuz-frontend

# 5. Validação de Saúde
curl -s -o /dev/null -w 'Backend: %{http_code}\n' http://localhost:8000/docs
curl -s -o /dev/null -w 'Frontend: %{http_code}\n' http://localhost:3000
```

> Após concluir e validar o deploy em produção, mover `DEPLOY_HORUS_LOCAIS_VENDA_DISPONIVEL.sql` e `DEPLOY_HORUS_LOCAIS_VENDA_DISPONIVEL.md` para `deploy/processed/`.
