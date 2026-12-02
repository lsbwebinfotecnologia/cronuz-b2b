# Roteiro de Deploy — Módulo Relatórios Dinâmicos Horus Direct + Copiloto Gemini API

## 1. Variáveis de Ambiente (`backend/.env` em Produção)

Adicionar no `backend/.env` (chave global do Google AI Studio — Free Tier ou Pay-as-you-go):

```env
# Copiloto de Relatórios Dinâmicos (Gemini API Global)
GEMINI_API_KEY=SUA_CHAVE_DO_GOOGLE_AI_STUDIO
GEMINI_REPORT_MODEL=gemini-2.5-flash
GEMINI_GLOBAL_DAILY_LIMIT=250
GEMINI_SELLER_DAILY_LIMIT=30
```

> **Observação**: Caso `GEMINI_API_KEY` não seja preenchida (ou a cota diária seja atingida), o módulo continua funcionando 100% com o **Interpretador Local + Assistente Guiado + Editor Manual de Colunas/Filtros**.

## 2. Migração PostgreSQL

Executar no banco de produção `cronuz_b2b`:

```bash
PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b -f /var/www/cronuz/deploy/DEPLOY_HORUS_RELATORIOS_DINAMICOS.sql
```

## 3. Ativação no Painel Master

1. Acessar `/companies/<id>/modules` de um seller com **Horus SQL Direct** ativo.
2. Expandir o card do **Horus SQL Direct** e ativar o toggle:
   - **`Horus Direct — Relatórios Dinâmicos + Assistente IA (Multi-Filial)`** (`horus_sql_feature_relatorios_dinamicos`).
3. O item **Relatórios Dinâmicos** (`/horus-direct/relatorios-dinamicos`) aparecerá automaticamente no menu lateral **Horus Direct** do seller.

## 4. Build & Restart (Somente quando autorizado para produção)

```bash
cd /var/www/cronuz && git pull origin main
cd /var/www/cronuz/frontend && npm run build
pm2 restart cronuz-frontend
systemctl restart cronuz-backend
```
