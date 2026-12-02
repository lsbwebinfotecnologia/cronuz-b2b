# Dicionário Semântico Oficial — Horus ERP (SQL Server) para Relatórios Dinâmicos

Este documento é a **fonte oficial da verdade** para o módulo **Relatórios Dinâmicos Horus Direct** (`/horus-direct/relatorios-dinamicos`), definindo as tabelas reais, colunas homologadas, regras de filial/local, paginação e limites de segurança utilizados tanto pelo **Compilador T-SQL Determinístico** quanto pelo **Copiloto Guiado (Gemini API)**.

> **Regra de Ouro (Segurança & Confiabilidade):**
> A IA **nunca** gera SQL livre contra o SQL Server do cliente. Ela apenas interpreta a intenção do usuário, conduz perguntas guiadas e produz um objeto JSON validado (`ReportSpec`). Todo T-SQL é compilado deterministicamente no backend utilizando exclusivamente `SELECT` com `WITH (NOLOCK)` e parâmetros bindados (`%s`).

---

## 1. Domínio V1 Homologado: `estoque_produtos` (Estoque, Preços, Custos & Editoras Multi-Filial)

Todas as tabelas abaixo já são utilizadas em produção nos módulos `horus_analise_itens.py`, `horus_purchases.py` e `horus_sql.py`.

### 1.1 Tabelas e Relacionamentos

| Alias | Tabela Horus ERP | Chave de Junção | Observações Críticas |
|---|---|---|---|
| `I` | `ITENS_ESTOQUE_GERAL WITH (NOLOCK)` | `I.COD_ITEM` | Cadastro mestre de itens/livros (`COD_BARRA_ITEM`, `COD_ISBN_ITEM`, `NOM_ITEM`, `COD_EDITORA`, `COD_GENERO`, `QTD_ITENS_CAIXA`, `VLR_CAPA`, `SITUACAO_ITEM`). |
| `ED` | `EDITORA WITH (NOLOCK)` | `ED.COD_EDITORA = I.COD_EDITORA` | Nome preferencial: `ISNULL(ED.NOM_FANTASIA, ISNULL(ED.NOM_EDITORA, ''))`. |
| `G` | `TABELA_GENERO WITH (NOLOCK)` | `G.COD_GENERO = I.COD_GENERO` | Assunto / Gênero do livro (`G.NOM_GENERO`). |
| `PA` | `ITENS_ESTPRECO_ATUAL WITH (NOLOCK)` | `PA.COD_ITEM = I.COD_ITEM` | Agregado por `MAX(VLR_CAPA)` por `COD_ITEM`; fallback para `I.VLR_CAPA`. |
| `TSG` | `TABELA_SALDO_ITENS_GERAL WITH (NOLOCK)` | `TSG.COD_ITEM = I.COD_ITEM` + `(COD_EMPRESA, COD_FILIAL)` | Fonte oficial de `SALDO_ESTOQUE` (físico), `SALDO_VENDAVEL`, `SALDO_RESERVADO_VENDA`, `SALDO_CONSIGNADO_ENVIADO`, `SALDO_CONSIGNADO_RECEBIDO`, `CUSTO_MEDIO_ESTOQUE` e `CUSTO_MEDIO_ESTOQUE_REAL`. |
| `TSL` | `TABELA_SALDO_ITENS WITH (NOLOCK)` | `(COD_EMPRESA, COD_FILIAL, COD_LOCAL, COD_ITEM)` | Usada quando a filial configurada em `/logistics/branches` (`cmp_seller_branch`) define `cod_local` ou `cod_local_estoque`. Soma `ISNULL(SALDO_TOTAL, 0)` dos locais configurados. |

### 1.2 Regras de Negócio Embutidas

1. **Filiais e Locais de Estoque (`/logistics/branches`)**:
   - O sistema carrega as filiais ativas em `cmp_seller_branch` do seller autenticado (ou faz fallback para `cmp_settings.horus_company` / `horus_branch` / `horus_stock_local`).
   - Se a filial possuir **Local(is) de Estoque** configurados (`locais`), o **Saldo Disponível** é calculado exclusivamente em `TABELA_SALDO_ITENS` filtrando `COD_LOCAL IN (...)`.
   - Caso a filial **não** possua local específico, o **Saldo Disponível** usa `ISNULL(TSG.SALDO_VENDAVEL, 0) - ISNULL(TSG.SALDO_RESERVADO_VENDA, 0)`.
2. **Custo Médio da Filial**:
   - `CASE WHEN ISNULL(TSG.CUSTO_MEDIO_ESTOQUE, 0) > 0 THEN TSG.CUSTO_MEDIO_ESTOQUE ELSE ISNULL(TSG.CUSTO_MEDIO_ESTOQUE_REAL, 0) END`.
3. **Preço de Capa**:
   - `ISNULL(PA.VLR_CAPA, ISNULL(I.VLR_CAPA, 0))`.
4. **Métricas Derivadas (Calculadas no SQL)**:
   - `valor_estoque_custo` = `saldo_disponivel * custo_medio`
   - `valor_estoque_capa` = `saldo_disponivel * preco_capa`
   - `margem_bruta_pct` = `CASE WHEN preco_capa > 0 AND custo_medio > 0 THEN ((preco_capa - custo_medio) / preco_capa) * 100 ELSE 0 END`
5. **Paginação Compatível com Horus (`horus_legacy_pagination`)**:
   - Respeita estritamente a flag `settings.horus_legacy_pagination` configurada no Master:
     - `horus_legacy_pagination = True` (SQL Server 2008 / legado): usa CTE com `ROW_NUMBER() OVER (ORDER BY ...)` + `WHERE rn > @offset AND rn <= @offset + @limit`.
     - `horus_legacy_pagination = False` (SQL Server 2012+): usa `ORDER BY ... OFFSET @offset ROWS FETCH NEXT @limit ROWS ONLY`.

### 1.3 Modos de Agrupamento da V1

- `NONE` (**Analítico por Item e Filial**): 1 linha por item em cada filial selecionada.
- `ITEM` (**Consolidado por Item**): soma o saldo disponível/físico/consignado de todas as filiais selecionadas, mantendo custo médio ponderado e valor total de estoque.
- `EDITORA` (**Resumo por Editora**): total de SKUs distintos, soma de unidades disponíveis/físicas, valor total a custo, valor total a capa e preço médio de capa.
- `FILIAL` (**Resumo por Filial**): comparativo consolidado de SKUs, unidades e valorização entre as filiais selecionadas.

---

## 2. Proteção de Cota e Privacidade (Gemini API Free Tier)

- **Zero vazamento de dados do cliente**: Apenas o catálogo abstrato de campos (`isbn`, `preco_capa`, `custo_medio`, etc.), o pedido em texto do usuário e os nomes/IDs das filiais cadastradas são enviados ao Gemini. **Nenhum dado de estoque, preço, venda ou cliente sai do servidor.**
- **Arquitetura Híbrida (Economia de ~70–80%)**:
  - A Gemini API (`GEMINI_API_KEY` global no `.env`) é chamada **somente** para interpretar pedidos novos em texto livre.
  - Todas as respostas às perguntas guiadas (cliques nos botões de filiais, filtro de saldo, agrupamento ou editora) são processadas **100% localmente** pela aplicação com **0 requisições** à IA.
  - Se a cota diária global (`GEMINI_GLOBAL_DAILY_LIMIT`) ou por seller (`GEMINI_SELLER_DAILY_LIMIT`) for atingida — ou se o Google retornar `HTTP 429` — o sistema alerta com clareza e ativa automaticamente o **Interpretador Local (Fallback Semântico)**, mantendo a tela 100% operacional.

---

## 3. Roadmap de Expansão (Pós-V1 — Somente Após Homologação em Banco Real)

### 3.1 Domínio Futuro: `vendas_faturamento` e `movimentacoes_kardex`
- Tabelas: `NF_MESTRE`, `NF_ITENS`, `NF_ENTRADA`, `ITENS_NOTAS_FISCAIS`, `CLIENTES`, `TABELA_MOVIMENTACAO`, `TPO_MOVIMENTACAO`.
- Exigirá obrigatoriamente janela de período (`data_inicio` / `data_fim`) e respeito às regras de CFOP configuradas por seller (`sales_cfops`, `dev_sales_cfops`).

### 3.2 Domínio Futuro: `contratos_consignacao` (Acerto e Reposição de Consignação)
> **Status: BLOQUEADO PARA IMPLEMENTAÇÃO ATÉ ESTUDO DIRETO DO BANCO HORUS.**
> O Horus ERP controla consignações através de **Contratos de Consignação** (com regras específicas de vigência, remessa, acerto, devolução, saldo por contrato e fornecedor/cliente).
> Antes de liberar qualquer relatório de *Sugestão de Acerto* ou *Reposição de Consignação*, será executada uma etapa dedicada de levantamento de schema real (`INFORMATION_SCHEMA.TABLES` / `COLUMNS` / Views de contrato no SQL Server do Horus) e validação linha a linha contra os relatórios nativos do Horus ERP para garantir **zero divergência ou resultado duvidoso**.
