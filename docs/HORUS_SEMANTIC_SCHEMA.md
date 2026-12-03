# Dicionário Semântico Oficial — Horus ERP (SQL Server) para Relatórios Dinâmicos (V2)

Fonte única da verdade para o módulo **Relatórios Dinâmicos Horus Direct** (`/horus-direct/relatorios-dinamicos`).

> **Regra de Ouro (Segurança, Confiabilidade & UX):**
> - A IA **nunca** escreve SQL livre. Todo T-SQL é compilado deterministicamente em [`horus_report_compilers.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/core/horus_report_compilers.py) com `SELECT` puro, `WITH (NOLOCK)` e parâmetros bindados (`%s`).
> - Respeita rigorosamente `horus_legacy_pagination` (`ROW_NUMBER()` vs `OFFSET/FETCH`) e `/logistics/branches`.
> - Para o **Seller**, a tela oculta códigos técnicos de filial (`Emp/Fil/Local`) e diagnósticos de chave/cota (`GEMINI_API_KEY`), exibindo apenas informações operacionais limpas.

---

## 1. Os 6 Domínios Homologados (V2)

| Domínio (`dataset_id`) | Objetivo | Tabelas Reais Horus (`WITH (NOLOCK)`) | Agrupamentos |
|---|---|---|---|
| `estoque_produtos` | Estoque multi-filial/local, preço de capa, custo médio, margem e valorização | `TABELA_SALDO_ITENS_GERAL`, `TABELA_SALDO_ITENS` (por `COD_LOCAL`), `ITENS_ESTOQUE_GERAL`, `EDITORA`, `TABELA_GENERO`, `ITENS_ESTPRECO_ATUAL` | `NONE`, `ITEM`, `EDITORA`, `FILIAL` |
| `vendas_faturamento` | Vendas faturadas por período, produto, editora, cliente ou filial | `NF_MESTRE`, `NF_ITENS`, `ITENS_ESTOQUE_GERAL`, `EDITORA`, `CLIENTES` (exclui `SIT_NF IN ('C','CAN')`; usa `sales_cfops` SARGABLE) | `ITEM`, `EDITORA`, `CLIENTE`, `FILIAL`, `NONE` |
| `fornecedores_cadastro` | Fornecedores cadastrados por filial, CNPJ, grupo, prazos e editoras vinculadas | `FORNECEDORES_GERAL`, `GRUPO_FORNECEDORES`, `EDITORAS_FORNEC` | `NONE`, `GRUPO`, `FILIAL` |
| `clientes_cnpj` | Clientes PJ (CNPJ) / PF (CPF), cidade, UF, e-mail e CNPJs das filiais | `CLIENTES`, `ENDERECOS_CLIENTE`, `TABELA_UF`, `LOCALIDADES`, `FILIAL_GERAL` | `NONE`, `UF`, `FILIAIS_EMPRESA` |
| `financeiro_receber` | Contas a Receber — títulos em aberto (`AB`), vencidos e pagos por cliente/filial | `LANCTOS_CRECEBER`, `CLIENTES`, `NF_MESTRE` (`OUTER APPLY`) | `CLIENTE`, `NONE`, `FILIAL` |
| `financeiro_pagar` | Contas a Pagar — títulos em aberto (`AB`), vencidos e pagos por fornecedor/filial | `LANCTOS_CPAGAR_GERAL`, `FORNECEDORES_GERAL`, `DESPESAS_GERAL` | `FORNECEDOR`, `NONE`, `FILIAL` |

---

## 2. Exportação de Grandes Volumes (Streaming de Baixa Memória)

- **Excel (`.xlsx` — `POST /horus-direct/reports/export-xlsx`)**: Leitura em chunks (`fetchmany(2000)`) via conexão SQL Server dedicada + `openpyxl write_only=True` gravado em arquivo temporário auto-removido após o download, suportando até **300.000 linhas** sem sobrecarregar a RAM do servidor.
- **CSV Rápido Excel Brasil (`.csv` — `POST /horus-direct/reports/export-csv`)**: Streaming puro com UTF-8 BOM e separador `;`, **sem limite de linhas** (exporta 160.000+ registros em segundos com ~2 MB de RAM).

---

## 3. Roadmap Futuro — Contratos de Consignação

> **Status: BLOQUEADO ATÉ ESTUDO DIRETO NO SQL SERVER DO HORUS.**
> Relatórios de **Saldo por Contrato de Consignação (Cliente X ou Fornecedor X)**, **Sugestão de Acerto** e **Reposição de Consignação** só serão liberados após inspeção direta das tabelas reais de contrato no Horus e conferência linha a linha contra os relatórios nativos do ERP.
