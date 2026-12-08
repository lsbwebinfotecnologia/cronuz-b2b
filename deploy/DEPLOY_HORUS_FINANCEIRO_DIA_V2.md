# Deploy — Horus Direct: Financeiro do Dia V2 (Correção BBANCOS + Edição Direta + Privilégios + Auditoria)

## 1. Alterações no Banco de Dados PostgreSQL (`cronuz_b2b`)

Executar o script SQL abaixo no PostgreSQL de produção (idempotente com `IF NOT EXISTS`):

```sql
CREATE TABLE IF NOT EXISTS horus_daily_financial_audit (
    id SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES cmp_company(id) ON DELETE CASCADE,
    user_id INTEGER,
    user_name VARCHAR(200) NOT NULL DEFAULT '',
    user_email VARCHAR(200) NOT NULL DEFAULT '',
    action VARCHAR(30) NOT NULL,
    tipo VARCHAR(20) NOT NULL,
    cod_empresa INTEGER NOT NULL DEFAULT 1,
    cod_filial INTEGER NOT NULL DEFAULT 1,
    nro_lancamento INTEGER NOT NULL,
    cod_parcela INTEGER NOT NULL DEFAULT 1,
    parceiro_nome VARCHAR(255) NOT NULL DEFAULT '',
    nro_documento VARCHAR(80) NOT NULL DEFAULT '',
    reason VARCHAR(500),
    before_json JSON,
    after_json JSON,
    changes_json JSON,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_horus_daily_financial_audit_company_id ON horus_daily_financial_audit (company_id);
CREATE INDEX IF NOT EXISTS ix_horus_daily_financial_audit_user_id ON horus_daily_financial_audit (user_id);
CREATE INDEX IF NOT EXISTS ix_horus_daily_financial_audit_action ON horus_daily_financial_audit (action);
CREATE INDEX IF NOT EXISTS ix_horus_daily_financial_audit_tipo ON horus_daily_financial_audit (tipo);
CREATE INDEX IF NOT EXISTS ix_horus_daily_financial_audit_nro_lancamento ON horus_daily_financial_audit (nro_lancamento);
CREATE INDEX IF NOT EXISTS ix_horus_daily_financial_audit_created_at ON horus_daily_financial_audit (created_at);
CREATE INDEX IF NOT EXISTS ix_hdf_audit_company_created ON horus_daily_financial_audit (company_id, created_at);
CREATE INDEX IF NOT EXISTS ix_hdf_audit_company_lancto ON horus_daily_financial_audit (company_id, tipo, nro_lancamento);
```

> Nota: `backend/main.py` também executa `horus_daily_financial_audit_models.Base.metadata.create_all(bind=engine)` no startup.

## 2. O que muda nesta versão
1. **Auto-detecção de schema de bancos no Horus SQL** (`BBANCOS.DESC_BANCO` vs `NOM_BANCO`, `BAGENCIAS.DESC_AGENCIA` vs `NOM_AGENCIA`, `BCONTAC_GERAL.NRO_CONTAC` vs `NUM_CONTAC`) via cache de `INFORMATION_SCHEMA.COLUMNS` por seller — elimina o erro `Nome de coluna 'NOM_BANCO' inválido`.
2. **Privilégios granulares por usuário** em *Empresas → Usuários*:
   - `horus_financeiro_dia`: Visualizar Financeiro do Dia (somente leitura)
   - `horus_financeiro_dia_baixar`: Baixar Títulos no Horus (CR/CP)
   - `horus_financeiro_dia_editar`: Alterar Lançamentos Direto no Horus (Vencimento, Valor, Forma, Banco, Classificação, Observação)
3. **Edição direta de lançamentos em aberto** (`PATCH /horus-direct/daily-financial/title`) para Contas a Pagar e Contas a Receber.
4. **Histórico de alterações e baixas** (`GET /horus-direct/daily-financial/audit`) salvo permanentemente no PostgreSQL do Cronuz com diff completo (`De → Para`), usuário, data/hora Brasília e motivo.
