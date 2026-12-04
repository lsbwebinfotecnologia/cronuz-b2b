# Dicionário Semântico Oficial — Horus ERP (SQL Server) para Relatórios Dinâmicos (V4)

Fonte única da verdade para o módulo **Relatórios Dinâmicos Horus Direct** (`/horus-direct/relatorios-dinamicos`).

> **Regra de Ouro (Segurança, Confiabilidade & UX):**
> - A IA **nunca** escreve SQL livre. Todo T-SQL é compilado deterministicamente em [`horus_report_compilers.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/core/horus_report_compilers.py) com `SELECT` puro, `WITH (NOLOCK)` e parâmetros bindados (`%s`) — **nunca cria Views nem objetos no SQL Server do Horus**.
> - Respeita rigorosamente `horus_legacy_pagination` (`ROW_NUMBER()` vs `OFFSET/FETCH`) e `/logistics/branches`.
> - Para o **Seller**, a tela oculta códigos técnicos de filial (`Emp/Fil/Local`) e diagnósticos de chave/cota (`GEMINI_API_KEY`), exibindo apenas informações operacionais limpas.

---

## 1. Os 8 Domínios Homologados (V4)

| Domínio (`dataset_id`) | Objetivo | Tabelas Reais Horus (`WITH (NOLOCK)`) | Agrupamentos |
|---|---|---|---|
| `estoque_produtos` | Estoque multi-filial/local, preço de capa, custo médio, margem e valorização | `TABELA_SALDO_ITENS_GERAL`, `TABELA_SALDO_ITENS` (por `COD_LOCAL`), `ITENS_ESTOQUE_GERAL`, `EDITORA`, `TABELA_GENERO`, `ITENS_ESTPRECO_ATUAL` | `NONE`, `ITEM`, `EDITORA`, `FILIAL` |
| `vendas_faturamento` | Vendas confiáveis por período, filial, local de estoque, produto, editora, cliente ou operação fiscal (padrão: `SVENDA` + `gerou_financeiro = SIM`) **com Devoluções de Vendas (`NF_MESTRE` emitidas + `NF_ENTRADA` recebidas) e Venda Líquida Real** | `NF_MESTRE`, `NF_ITENS`, `NF_ENTRADA`, `ITENS_NOTAS_FISCAIS`, `PEDIDOS_VENDA` (`COD_LOCAL`), `LOCAL_ESTOQUE`, `PARAMETROS_FISCAIS`, `LANCTOS_CRECEBER`, `ITENS_ESTOQUE_GERAL`, `EDITORA`, `CLIENTES` | `ITEM`, `EDITORA`, `CLIENTE`, `LOCAL_ESTOQUE`, `OPERACAO`, `FILIAL`, `NONE` |
| `notas_fiscais` | Notas Fiscais Emitidas & Recebidas (período, operação fiscal, financeiro, volume, nº nota, cliente/fornecedor e clique para itens) | `NF_MESTRE`, `NF_ITENS`, `LANCTOS_CRECEBER`, `NF_ENTRADA`, `ITENS_NOTAS_FISCAIS`, `LANCTOS_CPAGAR_GERAL`, `PARAMETROS_FISCAIS`, `CLIENTES`, `FORNECEDORES_GERAL` | `NONE` (clicável), `OPERACAO`, `PARCEIRO`, `FILIAL` |
| `fornecedores_cadastro` | Fornecedores cadastrados por filial, CNPJ, grupo, prazos e editoras vinculadas | `FORNECEDORES_GERAL`, `GRUPO_FORNECEDORES`, `EDITORAS_FORNEC` | `NONE`, `GRUPO`, `FILIAL` |
| `clientes_cnpj` | Clientes PJ (CNPJ) / PF (CPF), cidade, UF, e-mail e CNPJs das filiais | `CLIENTES`, `ENDERECOS_CLIENTE`, `TABELA_UF`, `LOCALIDADES`, `FILIAL_GERAL` | `NONE`, `UF`, `FILIAIS_EMPRESA` |
| `financeiro_receber` | Contas a Receber — títulos em aberto (`AB`), vencidos e pagos, com **Forma de Recebimento** e **Origem** (`VENDA (NF)` × `LANÇAMENTO MANUAL`) | `LANCTOS_CRECEBER`, `LANCTOS_CRECEBERA` (`OUTER APPLY TOP 1`), `FORMA_PAGTO`, `CLIENTES`, `NF_MESTRE` | `CLIENTE`, `FORMA_PAGTO`, `ORIGEM`, `NONE`, `FILIAL` |
| `financeiro_pagar` | Contas a Pagar — títulos em aberto (`AB`), vencidos e pagos, com os **4 vínculos de classificação de despesas** (Departamento, Centro de Custo, Grupo de Despesa, Tipo de Despesa), Forma de Pagamento e Origem (`COMPRA (NF)` × `PROJEÇÃO` × `LANÇAMENTO MANUAL`) | `LANCTOS_CPAGAR_GERAL`, `FORNECEDORES_GERAL`, `DEPARTAMENTOS_GERAL`, `CENTRO_CUSTOS_GERAL`, `DESPESAGRP_GERAL`, `DESPESAS_GERAL`, `FORMA_PAGTO` | `FORNECEDOR`, `DEPARTAMENTO`, `CENTRO_CUSTO`, `GRUPO_DESPESA`, `DESPESA`, `ORIGEM`, `NONE`, `FILIAL` |
| `fluxo_caixa` | Fluxo de Caixa consolidado (com **Gráfico Interativo**): **A Receber × A Pagar (Previsto)** e **Recebido × Pago (Realizado)** com identificação clara de origem (`VENDA (NF)`, `COMPRA (NF)`, `PROJEÇÃO`, `LANÇAMENTO MANUAL`) | `LANCTOS_CRECEBER` + `LANCTOS_CPAGAR_GERAL` (poda inteligente de braços e joins nas visões agregadas) | `DIARIO`, `MENSAL`, `ORIGEM`, `FILIAL`, `NONE` |

---

## 1.1. Classificações Financeiras & Origens no Horus

- **Contas a Pagar (`LANCTOS_CPAGAR_GERAL`) — 4 Vínculos de Despesa**:
  1. **Departamento**: `COD_DEPARTAMENTO` → `DEPARTAMENTOS_GERAL` (`COD_EMPRESA`, `COD_FILIAL`, `COD_DEPARTAMENTO` → `NOM_DEPARTAMENTO`)
  2. **Centro de Custo**: `COD_CENTRO_CUSTO` → `CENTRO_CUSTOS_GERAL` (`COD_EMPRESA`, `COD_FILIAL`, `COD_DEPARTAMENTO`, `COD_CENTRO_CUSTO` → `NOM_CENTRO_CUSTO`)
  3. **Grupo de Despesa**: `COD_GRUP_DESP` → `DESPESAGRP_GERAL` (`COD_GRUP_DESP` → `NOM_GRUP_DESP`)
  4. **Tipo de Despesa**: `COD_DESPESA` → `DESPESAS_GERAL` (`COD_DESPESA` → `NOM_DESPESA`)
  - **Origem do Lançamento**: `NRO_LANCTO_PROJ > 0` → **`PROJEÇÃO`** | `COD_NF_ENTRADA > 0` ou `COD_NF > 0` → **`COMPRA (NF)`** | demais → **`LANÇAMENTO MANUAL`**.
- **Contas a Receber (`LANCTOS_CRECEBER`) — Vínculo Único + Origem**:
  - **Forma de Recebimento**: `LANCTOS_CRECEBERA.COD_FORMA` → `FORMA_PAGTO.NOM_FORMA` (via `OUTER APPLY TOP 1` sobre a PK de `LANCTOS_CRECEBERA`).
  - **Origem do Lançamento**: `COD_NF > 0` ou `COD_PED_VENDA > 0` → **`VENDA (NF)`** | demais → **`LANÇAMENTO MANUAL`**.
- **Fluxo de Caixa (`fluxo_caixa`)**:
  - Títulos **Pagos (`PG`)** são alocados na **data de pagamento** (`DAT_PAGTO_*` → colunas `valor_recebido` / `valor_pago`).
  - Títulos **Em Aberto / Vencidos (`AB`)** são alocados na **data de vencimento** (`DAT_VENC_*` → colunas `valor_a_receber` / `valor_a_pagar`).
  - Saldos calculados: `saldo_previsto = A Receber − A Pagar`, `saldo_realizado = Recebido − Pago`, `saldo_liquido = Total Entradas − Total Saídas`.

---

## 2. Classificação Fiscal Confiável (`PARAMETROS_FISCAIS` + Financeiro)

- A tabela **`PARAMETROS_FISCAIS`** (`COD_EMPRESA`, `COD_FILIAL`, `COD_PARAM_FISCAL`) fornece o campo oficial **`IDENTIFICADOR`** (sempre normalizado via `RTRIM(LTRIM(...))`) e **`DESC_PARAM_FISCAL`**:
  - **Saídas (`NF_MESTRE`)**:
    - `SVENDA` → **Venda** ou **Acerto de Consignação (Venda)** (diferenciado via `DESC_PARAM_FISCAL LIKE '%CONSIG%' / '%ACERTO%'` ou CFOP `5113/5114/5115/6113/6114/6115`).
    - `SCONSIG` → **Remessa de Consignação** (`5917/6917`).
    - `SDOACAO` → **Doação (Saída)** (`5910/6910`).
    - `SDEVOLU` → **Devolução de Consignação** (`5918/6918/5919/6919`).
    - `SDEVSIM` → **Devolução de Compra** (`5202/6202/7202`).
    - `SEXPOSI` / `STRANSF` / `SDIVERSOS` → Exposição, Transferência e Outras Saídas.
  - **Entradas (`NF_ENTRADA`)**:
    - `ECOMPRA` → **Compra** ou **Acerto de Consignação (Compra)** (diferenciado via `DESC_PARAM_FISCAL` ou CFOP `1113/1114/2113/2114`).
    - `ECONSIG` → **Entrada de Consignação** (`1917/2917`).
    - `EDOACAO` → **Doação (Entrada)** (`1910/2910`).
    - `EDEVOLU` → **Devolução de Consignação** (`1918/2918/1919/2919`).
    - `EDEVSIM` → **Devolução de Venda** (`1202/2202/3202`).
    - `EDEVOEXP` / `ETRANSF` / `ESERVICO` / `EDIVERSOS` → Retorno Exposição, Transferência, Serviços e Outras Entradas.
- **Verificação de Geração de Financeiro (`gerou_financeiro`)**:
  - **Emitidas (`NF_MESTRE`)**: validado diretamente contra `LANCTOS_CRECEBER` (excluindo títulos cancelados).
  - **Recebidas (`NF_ENTRADA`)**: validado diretamente contra `LANCTOS_CPAGAR_GERAL` via `COD_NF_ENTRADA` (excluindo títulos cancelados).
- **Drill-Down da Nota Fiscal (`GET /horus-direct/reports/invoice-details`)**:
  - Ao clicar em uma nota na planilha (`notas_fiscais` / `NONE`), retorna cabeçalho completo, volumes/peso, chave NFe, títulos financeiros gerados e lista completa de itens (`NF_ITENS` / `ITENS_NOTAS_FISCAIS` + `ITENS_ESTOQUE_GERAL` + `EDITORA`).

---

## 3. Exportação de Grandes Volumes (Streaming de Baixa Memória)

- **Excel (`.xlsx` — `POST /horus-direct/reports/export-xlsx`)**: Leitura em chunks (`fetchmany(2000)`) via conexão SQL Server dedicada + `openpyxl write_only=True` gravado em arquivo temporário auto-removido após o download, suportando até **300.000 linhas** sem sobrecarregar a RAM do servidor.
- **CSV Rápido Excel Brasil (`.csv` — `POST /horus-direct/reports/export-csv`)**: Streaming puro com UTF-8 BOM e separador `;`, **sem limite de linhas** (exporta 160.000+ registros em segundos com ~2 MB de RAM).

---

## 4. Roadmap Futuro — Contratos de Consignação

> **Status: BLOQUEADO ATÉ ESTUDO DIRETO NO SQL SERVER DO HORUS.**
> Relatórios de **Saldo Aberto por Contrato de Consignação (Cliente X ou Fornecedor X)** só serão liberados após inspeção dedicada das tabelas de contrato no Horus. Já as **Notas de Remessa (`SCONSIG`/`ECONSIG`)** e **Notas de Acerto de Consignação (`SVENDA`/`ECOMPRA`)** estão 100% homologadas nos domínios `vendas_faturamento` e `notas_fiscais`.
