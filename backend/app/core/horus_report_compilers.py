"""
horus_report_compilers.py
-------------------------
Compiladores T-SQL Determinísticos READ-ONLY (`SELECT` + `WITH (NOLOCK)` + parâmetros `%s`)
para os 6 domínios homologados do Horus ERP:
  1. estoque_produtos
  2. vendas_faturamento
  3. fornecedores_cadastro
  4. clientes_cnpj
  5. financeiro_receber
  6. financeiro_pagar

Todos respeitam:
- `horus_legacy_pagination` (ROW_NUMBER() vs OFFSET/FETCH)
- Filiais e Locais de `/logistics/branches`
- Exportação em streaming (`TOP(300000)` para XLSX | ilimitado para CSV)
- Zero SQL Injection (todos os valores do usuário vão em `%s` e todas as colunas são validadas pelo catálogo)
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from app.core.horus_semantic_catalog import (
    ReportFilter,
    ReportSpec,
    get_dataset_meta,
)

MAX_EXPORT_XLSX_ROWS = 300000

DEFAULT_CFOP_VENDAS_TUPLE = (
    "5101", "5102", "5103", "5104", "5107", "5108", "5113", "5114", "5115",
    "5118", "5119", "5120", "5401", "5403", "5405",
    "6101", "6102", "6103", "6104", "6107", "6108", "6113", "6114", "6115",
    "6118", "6119", "6120", "6401", "6403", "6405",
    "7101", "7102",
)


def _sql_escape_nstr(text: str) -> str:
    return (text or "").replace("'", "''")


def build_sargable_cfop_in(raw_cfops: Optional[str] = None) -> str:
    codes: List[str] = []
    if raw_cfops and str(raw_cfops).strip():
        for part in str(raw_cfops).replace(";", ",").split(","):
            digits = "".join(ch for ch in part if ch.isdigit())
            if len(digits) == 4:
                codes.append(digits)
    if not codes:
        codes = list(DEFAULT_CFOP_VENDAS_TUPLE)
    variants = set()
    for c in codes:
        variants.add(c)
        variants.add(f"{c[0]}.{c[1:]}")
        variants.add(f"{c[0]},{c[1:]}")
        variants.add(f"{c[0]}.{c[1:]}.")
        variants.add(f"{c}-")
        variants.add(f"{c[0]}.{c[1:]}-")
        variants.add(f"{c} ")
    return ", ".join(f"'{v}'" for v in sorted(variants))


def _build_branches_cte(target_branches: List[Dict[str, Any]], include_locals: bool = False) -> Tuple[str, str, bool]:
    branch_selects: List[str] = []
    local_selects: List[str] = []
    seen_emp_fil = set()
    for b in target_branches:
        bid = int(b["id"])
        emp = int(b["cod_empresa"])
        fil = int(b["cod_filial"])
        # Evita multiplicação (2x) em relatórios por (COD_EMPRESA, COD_FILIAL) caso existam filiais duplicadas no cadastro
        if not include_locals:
            if (emp, fil) in seen_emp_fil:
                continue
            seen_emp_fil.add((emp, fil))
        bname = _sql_escape_nstr(str(b["nome"])[:120])
        cnpj = _sql_escape_nstr(str(b.get("cnpj") or "")[:30])
        locais = [int(x) for x in (b.get("locais") or [])]
        use_local = 1 if (include_locals and locais) else 0
        branch_selects.append(
            f"SELECT {bid} AS branch_id, N'{bname}' AS filial_nome, N'{cnpj}' AS filial_cnpj, {emp} AS cod_empresa, {fil} AS cod_filial, {use_local} AS use_local"
        )
        if include_locals:
            for loc in locais:
                local_selects.append(
                    f"SELECT {bid} AS branch_id, {emp} AS cod_empresa, {fil} AS cod_filial, {loc} AS cod_local"
                )

    cte_branches = "SelectedBranches AS (\n        " + "\n        UNION ALL\n        ".join(branch_selects) + "\n    )"
    has_locals = bool(local_selects)
    if has_locals:
        cte_locals = (
            ",\n    SelectedBranchLocals AS (\n        "
            + "\n        UNION ALL\n        ".join(local_selects)
            + "\n    ),\n    LocalBalances AS (\n"
            "        SELECT\n"
            "            SBL.branch_id,\n"
            "            TSI.COD_ITEM AS cod_item,\n"
            "            SUM(ISNULL(TSI.SALDO_TOTAL, 0)) AS saldo_local\n"
            "        FROM TABELA_SALDO_ITENS TSI WITH (NOLOCK)\n"
            "        INNER JOIN SelectedBranchLocals SBL\n"
            "            ON SBL.cod_empresa = TSI.COD_EMPRESA\n"
            "           AND SBL.cod_filial = TSI.COD_FILIAL\n"
            "           AND SBL.cod_local = TSI.COD_LOCAL\n"
            "        GROUP BY SBL.branch_id, TSI.COD_ITEM\n"
            "    )"
        )
    else:
        cte_locals = ""
    return cte_branches, cte_locals, has_locals


def _compile_filter_clause(
    f: ReportFilter,
    col_sql_map: Dict[str, str],
    ds_fields: Dict[str, Dict[str, Any]],
) -> Tuple[Optional[str], List[Any]]:
    if f.field not in col_sql_map or f.field not in ds_fields:
        return None, []
    expr = col_sql_map[f.field]
    ftype = ds_fields[f.field]["type"]
    op = f.operator

    if ftype in ("text", "code"):
        val_str = str(f.value or "").strip()
        if not val_str:
            return None, []
        if op == "contains":
            return f"UPPER(CAST({expr} AS NVARCHAR(400))) LIKE UPPER(%s)", [f"%{val_str}%"]
        if op == "eq":
            if f.field in ("cod_item", "cod_cli", "cod_fornecedor", "nro_lancamento", "cod_pedido", "cod_local") and val_str.lstrip("-").isdigit():
                return f"{expr} = %s", [int(val_str)]
            return f"UPPER(CAST({expr} AS NVARCHAR(400))) = UPPER(%s)", [val_str]
        if op == "neq":
            if f.field in ("cod_item", "cod_cli", "cod_fornecedor", "nro_lancamento", "cod_pedido", "cod_local") and val_str.lstrip("-").isdigit():
                return f"{expr} <> %s", [int(val_str)]
            return f"UPPER(CAST({expr} AS NVARCHAR(400))) <> UPPER(%s)", [val_str]
        return f"UPPER(CAST({expr} AS NVARCHAR(400))) LIKE UPPER(%s)", [f"%{val_str}%"]

    try:
        raw_num = str(f.value).replace("R$", "").replace("%", "").strip()
        if "," in raw_num and "." in raw_num:
            raw_num = raw_num.replace(".", "").replace(",", ".")
        elif "," in raw_num:
            raw_num = raw_num.replace(",", ".")
        num_val = float(raw_num)
    except Exception:
        return None, []

    op_sql = {"eq": "=", "neq": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}.get(op, "=")
    return f"{expr} {op_sql} %s", [num_val]


def _finalize_paginated_query(
    cte_header: str,
    clean_spec: ReportSpec,
    post_where_sql: str,
    tie_breaker: str,
    legacy_pagination: bool,
    page: int,
    page_size: int,
    for_export: bool,
    export_limit: Optional[int],
    extra_select_cols: Optional[List[str]] = None,
) -> Tuple[str, str]:
    all_cols = list(clean_spec.columns) + [c for c in (extra_select_cols or []) if c not in clean_spec.columns]
    select_cols_sql = ", ".join(f"F.{col}" for col in all_cols)
    order_col = clean_spec.sort_by
    order_dir = "ASC" if clean_spec.sort_dir == "ASC" else "DESC"
    # SQL Server rejeita colunas duplicadas no ORDER BY ("Columns in the order by list must be unique.")
    tie_col = tie_breaker.split()[0].replace("F.", "").strip()
    if tie_col.lower() == order_col.lower():
        order_clause = f"ORDER BY F.{order_col} {order_dir}"
    else:
        order_clause = f"ORDER BY F.{order_col} {order_dir}, {tie_breaker}"

    if for_export:
        if export_limit and export_limit > 0:
            data_sql = f"""{cte_header}
    SELECT TOP ({int(export_limit)})
        {select_cols_sql}
    FROM FinalSet F
    WHERE {post_where_sql}
    {order_clause}
    """
            pagination_mode = f"TOP ({int(export_limit)}) — Exportação Streaming"
        else:
            data_sql = f"""{cte_header}
    SELECT
        {select_cols_sql}
    FROM FinalSet F
    WHERE {post_where_sql}
    {order_clause}
    """
            pagination_mode = "SELECT Streaming Integral (CSV sem limite)"
        return data_sql, pagination_mode

    offset = (page - 1) * page_size
    if legacy_pagination:
        data_sql = f"""{cte_header},
    Paged AS (
        SELECT
            {select_cols_sql},
            ROW_NUMBER() OVER ({order_clause}) AS _rn
        FROM FinalSet F
        WHERE {post_where_sql}
    )
    SELECT {", ".join(all_cols)}
    FROM Paged
    WHERE _rn > {offset} AND _rn <= {offset + page_size}
    ORDER BY _rn ASC
    """
        pagination_mode = "ROW_NUMBER() (horus_legacy_pagination=True)"
    else:
        data_sql = f"""{cte_header}
    SELECT
        {select_cols_sql}
    FROM FinalSet F
    WHERE {post_where_sql}
    {order_clause}
    OFFSET {offset} ROWS
    FETCH NEXT {page_size} ROWS ONLY
    """
        pagination_mode = "OFFSET/FETCH (SQL Server Moderno)"
    return data_sql, pagination_mode


# ── Helpers Fiscais Padronizados (PARAMETROS_FISCAIS + Fallback CFOP) ────────
def _sql_clean_cfop(col_expr: str) -> str:
    return f"REPLACE(REPLACE(REPLACE(RTRIM(LTRIM(ISNULL({col_expr}, ''))), '.', ''), ',', ''), ' ', '')"


def _sql_identificador_saida_expr(cfop_col: str, pf_alias: str = "PF") -> str:
    cf = _sql_clean_cfop(cfop_col)
    return (
        f"CAST(CASE "
        f"WHEN RTRIM(LTRIM(ISNULL({pf_alias}.IDENTIFICADOR, ''))) <> '' "
        f"THEN UPPER(RTRIM(LTRIM({pf_alias}.IDENTIFICADOR))) "
        f"WHEN {cf} IN ('5101','5102','5103','5104','5107','5108','5113','5114','5115','5117','5118','5119','5120','5401','5403','5405','6101','6102','6103','6104','6107','6108','6113','6114','6115','6117','6118','6119','6120','6401','6403','6405','7101','7102') THEN N'SVENDA' "
        f"WHEN {cf} IN ('5917','6917') THEN N'SCONSIG' "
        f"WHEN {cf} IN ('5910','6910') THEN N'SDOACAO' "
        f"WHEN {cf} IN ('5918','6918','5919','6919') THEN N'SDEVOLU' "
        f"WHEN {cf} IN ('5201','5202','6201','6202','7202') THEN N'SDEVSIM' "
        f"WHEN {cf} IN ('5914','6914') THEN N'SEXPOSI' "
        f"WHEN {cf} IN ('5151','5152','6151','6152') THEN N'STRANSF' "
        f"ELSE N'SDIVERSOS' END AS NVARCHAR(30))"
    )


def _sql_operacao_saida_expr(cfop_col: str, pf_alias: str = "PF") -> str:
    id_expr = _sql_identificador_saida_expr(cfop_col, pf_alias)
    cf = _sql_clean_cfop(cfop_col)
    desc = f"UPPER(ISNULL({pf_alias}.DESC_PARAM_FISCAL, ''))"
    return (
        f"CAST(CASE "
        f"WHEN {id_expr} = N'SVENDA' AND (CHARINDEX('CONSIG', {desc}) > 0 OR CHARINDEX('ACERTO', {desc}) > 0 OR {cf} IN ('5113','5114','5115','6113','6114','6115')) THEN N'ACERTO CONSIGNAÇÃO (VENDA)' "
        f"WHEN {id_expr} = N'SVENDA' THEN N'VENDA' "
        f"WHEN {id_expr} = N'SCONSIG' THEN N'REMESSA CONSIGNAÇÃO' "
        f"WHEN {id_expr} = N'SDOACAO' THEN N'DOAÇÃO (SAÍDA)' "
        f"WHEN {id_expr} = N'SDEVOLU' THEN N'DEVOLUÇÃO CONSIGNAÇÃO' "
        f"WHEN {id_expr} = N'SDEVSIM' THEN N'DEVOLUÇÃO DE COMPRA' "
        f"WHEN {id_expr} = N'SEXPOSI' THEN N'REMESSA EXPOSIÇÃO/FEIRA' "
        f"WHEN {id_expr} = N'STRANSF' THEN N'TRANSFERÊNCIA (SAÍDA)' "
        f"ELSE N'OUTRAS SAÍDAS' END AS NVARCHAR(60))"
    )


def _sql_identificador_entrada_expr(cfop_col: str, pf_alias: str = "PF") -> str:
    cf = _sql_clean_cfop(cfop_col)
    return (
        f"CAST(CASE "
        f"WHEN RTRIM(LTRIM(ISNULL({pf_alias}.IDENTIFICADOR, ''))) <> '' "
        f"THEN UPPER(RTRIM(LTRIM({pf_alias}.IDENTIFICADOR))) "
        f"WHEN {cf} IN ('1101','1102','1113','1114','1117','1253','1556','2101','2102','2113','2114','2117','2556','3101','3102') THEN N'ECOMPRA' "
        f"WHEN {cf} IN ('1917','2917') THEN N'ECONSIG' "
        f"WHEN {cf} IN ('1910','2910') THEN N'EDOACAO' "
        f"WHEN {cf} IN ('1918','2918','1919','2919') THEN N'EDEVOLU' "
        f"WHEN {cf} IN ('1201','1202','2201','2202','3202') THEN N'EDEVSIM' "
        f"WHEN {cf} IN ('1904','2904','1914','2914') THEN N'EDEVOEXP' "
        f"WHEN {cf} IN ('1151','1152','2151','2152') THEN N'ETRANSF' "
        f"ELSE N'EDIVERSOS' END AS NVARCHAR(30))"
    )


def _sql_operacao_entrada_expr(cfop_col: str, pf_alias: str = "PF") -> str:
    id_expr = _sql_identificador_entrada_expr(cfop_col, pf_alias)
    cf = _sql_clean_cfop(cfop_col)
    desc = f"UPPER(ISNULL({pf_alias}.DESC_PARAM_FISCAL, ''))"
    return (
        f"CAST(CASE "
        f"WHEN {id_expr} = N'ECOMPRA' AND (CHARINDEX('CONSIG', {desc}) > 0 OR CHARINDEX('ACERTO', {desc}) > 0 OR {cf} IN ('1113','1114','2113','2114')) THEN N'ACERTO CONSIGNAÇÃO (COMPRA)' "
        f"WHEN {id_expr} = N'ECOMPRA' THEN N'COMPRA' "
        f"WHEN {id_expr} = N'ECONSIG' THEN N'ENTRADA CONSIGNAÇÃO' "
        f"WHEN {id_expr} = N'EDOACAO' THEN N'DOAÇÃO (ENTRADA)' "
        f"WHEN {id_expr} = N'EDEVOLU' THEN N'DEVOLUÇÃO CONSIGNAÇÃO' "
        f"WHEN {id_expr} = N'EDEVSIM' THEN N'DEVOLUÇÃO DE VENDA' "
        f"WHEN {id_expr} = N'EDEVOEXP' THEN N'RETORNO EXPOSIÇÃO/FEIRA' "
        f"WHEN {id_expr} = N'ETRANSF' THEN N'TRANSFERÊNCIA (ENTRADA)' "
        f"WHEN {id_expr} = N'ESERVICO' THEN N'SERVIÇO (ENTRADA)' "
        f"ELSE N'OUTRAS ENTRADAS' END AS NVARCHAR(60))"
    )


# ── 1. COMPILADOR: estoque_produtos ──────────────────────────────────────────
def _compile_estoque(
    clean_spec: ReportSpec,
    target_branches: List[Dict[str, Any]],
    legacy_pagination: bool,
    page: int,
    page_size: int,
    for_export: bool,
    export_limit: Optional[int],
) -> Dict[str, Any]:
    ds_fields = get_dataset_meta("estoque_produtos")["fields"]
    cte_branches, cte_locals, has_locals = _build_branches_cte(target_branches, include_locals=True)
    local_join_sql = "LEFT JOIN LocalBalances LB ON LB.branch_id = B.branch_id AND LB.cod_item = I.COD_ITEM" if has_locals else ""
    saldo_disp_expr = (
        "CASE WHEN B.use_local = 1 THEN CAST(ISNULL(LB.saldo_local, 0) AS FLOAT) "
        "ELSE CAST(ISNULL(TSG.SALDO_VENDAVEL, 0) - ISNULL(TSG.SALDO_RESERVADO_VENDA, 0) AS FLOAT) END"
        if has_locals
        else "CAST(ISNULL(TSG.SALDO_VENDAVEL, 0) - ISNULL(TSG.SALDO_RESERVADO_VENDA, 0) AS FLOAT)"
    )

    pre_map = {
        "cod_item": "I.COD_ITEM",
        "isbn": "CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100))",
        "titulo": "CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(400))",
        "editora": "CAST(RTRIM(LTRIM(ISNULL(ED.NOM_FANTASIA, ISNULL(ED.NOM_EDITORA, '')))) AS NVARCHAR(250))",
        "assunto": "CAST(RTRIM(LTRIM(ISNULL(G.NOM_GENERO, ''))) AS NVARCHAR(250))",
        "situacao": "CAST(RTRIM(LTRIM(ISNULL(I.SITUACAO_ITEM, ''))) AS NVARCHAR(60))",
        "qtd_caixa": "ISNULL(I.QTD_ITENS_CAIXA, 0)",
    }
    post_fields = {
        "saldo_disponivel", "saldo_fisico", "saldo_consignado_recebido", "saldo_consignado_enviado",
        "preco_capa", "custo_medio", "valor_estoque_custo", "valor_estoque_capa", "margem_bruta_pct",
    }
    post_map = {k: f"F.{k}" for k in post_fields}

    pre_parts, pre_params, post_parts, post_params = ["1 = 1"], [], ["1 = 1"], []
    for f in clean_spec.filters:
        if f.field in pre_map:
            c, p = _compile_filter_clause(f, pre_map, ds_fields)
            if c:
                pre_parts.append(c)
                pre_params.extend(p)
        elif f.field in post_map:
            c, p = _compile_filter_clause(f, post_map, ds_fields)
            if c:
                post_parts.append(c)
                post_params.extend(p)

    cte_base = f"""
    BaseRows AS (
        SELECT
            B.branch_id,
            B.filial_nome,
            I.COD_ITEM AS cod_item,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100)) AS isbn,
            CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(400)) AS titulo,
            CAST(RTRIM(LTRIM(ISNULL(ED.NOM_FANTASIA, ISNULL(ED.NOM_EDITORA, '')))) AS NVARCHAR(250)) AS editora,
            CAST(RTRIM(LTRIM(ISNULL(G.NOM_GENERO, ''))) AS NVARCHAR(250)) AS assunto,
            ISNULL(I.QTD_ITENS_CAIXA, 0) AS qtd_caixa,
            CAST(RTRIM(LTRIM(ISNULL(I.SITUACAO_ITEM, ''))) AS NVARCHAR(60)) AS situacao,
            {saldo_disp_expr} AS saldo_disponivel,
            CAST(ISNULL(TSG.SALDO_ESTOQUE, 0) AS FLOAT) AS saldo_fisico,
            CAST(ISNULL(TSG.SALDO_CONSIGNADO_RECEBIDO, 0) AS FLOAT) AS saldo_consignado_recebido,
            CAST(ISNULL(TSG.SALDO_CONSIGNADO_ENVIADO, 0) AS FLOAT) AS saldo_consignado_enviado,
            CAST(ISNULL(PA.VLR_CAPA, ISNULL(I.VLR_CAPA, 0)) AS FLOAT) AS preco_capa,
            CAST(CASE
                WHEN ISNULL(TSG.CUSTO_MEDIO_ESTOQUE, 0) > 0 THEN TSG.CUSTO_MEDIO_ESTOQUE
                ELSE ISNULL(TSG.CUSTO_MEDIO_ESTOQUE_REAL, 0)
            END AS FLOAT) AS custo_medio
        FROM TABELA_SALDO_ITENS_GERAL TSG WITH (NOLOCK)
        INNER JOIN SelectedBranches B ON B.cod_empresa = TSG.COD_EMPRESA AND B.cod_filial = TSG.COD_FILIAL
        INNER JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK) ON I.COD_ITEM = TSG.COD_ITEM
        LEFT JOIN EDITORA ED WITH (NOLOCK) ON ED.COD_EDITORA = I.COD_EDITORA
        LEFT JOIN TABELA_GENERO G WITH (NOLOCK) ON G.COD_GENERO = I.COD_GENERO
        LEFT JOIN (SELECT COD_ITEM, MAX(VLR_CAPA) AS VLR_CAPA FROM ITENS_ESTPRECO_ATUAL WITH (NOLOCK) GROUP BY COD_ITEM) PA ON PA.COD_ITEM = I.COD_ITEM
        {local_join_sql}
        WHERE {' AND '.join(pre_parts)}
    )"""

    if clean_spec.group_by == "NONE":
        cte_final = """
    FinalSet AS (
        SELECT
            cod_item, isbn, titulo, editora, assunto, situacao, qtd_caixa, filial_nome,
            1 AS qtd_skus, saldo_disponivel, saldo_fisico, saldo_consignado_recebido, saldo_consignado_enviado,
            preco_capa, custo_medio,
            ROUND(saldo_disponivel * custo_medio, 2) AS valor_estoque_custo,
            ROUND(saldo_disponivel * preco_capa, 2) AS valor_estoque_capa,
            CASE WHEN preco_capa > 0 AND custo_medio > 0 THEN ROUND(((preco_capa - custo_medio) / preco_capa) * 100.0, 2) ELSE 0.0 END AS margem_bruta_pct
        FROM BaseRows
    )"""
        tie = "F.cod_item ASC"
    elif clean_spec.group_by == "ITEM":
        cte_final = """
    FinalSet AS (
        SELECT
            cod_item, MAX(isbn) AS isbn, MAX(titulo) AS titulo, MAX(editora) AS editora,
            MAX(assunto) AS assunto, MAX(situacao) AS situacao, MAX(qtd_caixa) AS qtd_caixa,
            N'Consolidado' AS filial_nome, 1 AS qtd_skus,
            SUM(saldo_disponivel) AS saldo_disponivel, SUM(saldo_fisico) AS saldo_fisico,
            SUM(saldo_consignado_recebido) AS saldo_consignado_recebido, SUM(saldo_consignado_enviado) AS saldo_consignado_enviado,
            MAX(preco_capa) AS preco_capa,
            CASE WHEN SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END) > 0
                THEN ROUND(SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel * custo_medio ELSE 0 END) / SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END), 2)
                ELSE ROUND(AVG(custo_medio), 2) END AS custo_medio,
            ROUND(SUM(saldo_disponivel * custo_medio), 2) AS valor_estoque_custo,
            ROUND(SUM(saldo_disponivel * preco_capa), 2) AS valor_estoque_capa,
            CASE WHEN SUM(saldo_disponivel * preco_capa) > 0 AND SUM(saldo_disponivel * custo_medio) > 0
                THEN ROUND(((SUM(saldo_disponivel * preco_capa) - SUM(saldo_disponivel * custo_medio)) / SUM(saldo_disponivel * preco_capa)) * 100.0, 2)
                ELSE 0.0 END AS margem_bruta_pct
        FROM BaseRows GROUP BY cod_item
    )"""
        tie = "F.cod_item ASC"
    elif clean_spec.group_by == "EDITORA":
        cte_final = """
    FinalSet AS (
        SELECT
            0 AS cod_item, N'' AS isbn, N'' AS titulo,
            CASE WHEN RTRIM(LTRIM(ISNULL(editora, ''))) = '' THEN N'(SEM EDITORA)' ELSE editora END AS editora,
            N'' AS assunto, N'' AS situacao, 0 AS qtd_caixa, N'Todas' AS filial_nome,
            COUNT(DISTINCT CASE WHEN saldo_disponivel > 0 THEN cod_item ELSE NULL END) AS qtd_skus,
            SUM(saldo_disponivel) AS saldo_disponivel, SUM(saldo_fisico) AS saldo_fisico,
            SUM(saldo_consignado_recebido) AS saldo_consignado_recebido, SUM(saldo_consignado_enviado) AS saldo_consignado_enviado,
            ROUND(AVG(NULLIF(preco_capa, 0)), 2) AS preco_capa,
            CASE WHEN SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END) > 0
                THEN ROUND(SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel * custo_medio ELSE 0 END) / SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END), 2)
                ELSE ROUND(AVG(NULLIF(custo_medio, 0)), 2) END AS custo_medio,
            ROUND(SUM(saldo_disponivel * custo_medio), 2) AS valor_estoque_custo,
            ROUND(SUM(saldo_disponivel * preco_capa), 2) AS valor_estoque_capa,
            CASE WHEN SUM(saldo_disponivel * preco_capa) > 0
                THEN ROUND(((SUM(saldo_disponivel * preco_capa) - SUM(saldo_disponivel * custo_medio)) / SUM(saldo_disponivel * preco_capa)) * 100.0, 2)
                ELSE 0.0 END AS margem_bruta_pct
        FROM BaseRows GROUP BY CASE WHEN RTRIM(LTRIM(ISNULL(editora, ''))) = '' THEN N'(SEM EDITORA)' ELSE editora END
    )"""
        tie = "F.editora ASC"
    elif clean_spec.group_by == "GENERO":
        cte_final = """
    FinalSet AS (
        SELECT
            0 AS cod_item, N'' AS isbn, N'' AS titulo, N'' AS editora,
            CASE WHEN RTRIM(LTRIM(ISNULL(assunto, ''))) = '' THEN N'(SEM GÊNERO)' ELSE assunto END AS assunto,
            N'' AS situacao, 0 AS qtd_caixa, N'Todas' AS filial_nome,
            COUNT(DISTINCT CASE WHEN saldo_disponivel > 0 THEN cod_item ELSE NULL END) AS qtd_skus,
            SUM(saldo_disponivel) AS saldo_disponivel, SUM(saldo_fisico) AS saldo_fisico,
            SUM(saldo_consignado_recebido) AS saldo_consignado_recebido, SUM(saldo_consignado_enviado) AS saldo_consignado_enviado,
            ROUND(AVG(NULLIF(preco_capa, 0)), 2) AS preco_capa,
            CASE WHEN SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END) > 0
                THEN ROUND(SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel * custo_medio ELSE 0 END) / SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END), 2)
                ELSE ROUND(AVG(NULLIF(custo_medio, 0)), 2) END AS custo_medio,
            ROUND(SUM(saldo_disponivel * custo_medio), 2) AS valor_estoque_custo,
            ROUND(SUM(saldo_disponivel * preco_capa), 2) AS valor_estoque_capa,
            CASE WHEN SUM(saldo_disponivel * preco_capa) > 0
                THEN ROUND(((SUM(saldo_disponivel * preco_capa) - SUM(saldo_disponivel * custo_medio)) / SUM(saldo_disponivel * preco_capa)) * 100.0, 2)
                ELSE 0.0 END AS margem_bruta_pct
        FROM BaseRows GROUP BY CASE WHEN RTRIM(LTRIM(ISNULL(assunto, ''))) = '' THEN N'(SEM GÊNERO)' ELSE assunto END
    )"""
        tie = "F.assunto ASC"
    else:
        cte_final = """
    FinalSet AS (
        SELECT
            0 AS cod_item, N'' AS isbn, N'' AS titulo, N'' AS editora, N'' AS assunto, N'' AS situacao, 0 AS qtd_caixa,
            filial_nome,
            COUNT(DISTINCT CASE WHEN saldo_disponivel > 0 THEN cod_item ELSE NULL END) AS qtd_skus,
            SUM(saldo_disponivel) AS saldo_disponivel, SUM(saldo_fisico) AS saldo_fisico,
            SUM(saldo_consignado_recebido) AS saldo_consignado_recebido, SUM(saldo_consignado_enviado) AS saldo_consignado_enviado,
            ROUND(AVG(NULLIF(preco_capa, 0)), 2) AS preco_capa,
            CASE WHEN SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END) > 0
                THEN ROUND(SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel * custo_medio ELSE 0 END) / SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END), 2)
                ELSE ROUND(AVG(NULLIF(custo_medio, 0)), 2) END AS custo_medio,
            ROUND(SUM(saldo_disponivel * custo_medio), 2) AS valor_estoque_custo,
            ROUND(SUM(saldo_disponivel * preco_capa), 2) AS valor_estoque_capa,
            CASE WHEN SUM(saldo_disponivel * preco_capa) > 0
                THEN ROUND(((SUM(saldo_disponivel * preco_capa) - SUM(saldo_disponivel * custo_medio)) / SUM(saldo_disponivel * preco_capa)) * 100.0, 2)
                ELSE 0.0 END AS margem_bruta_pct
        FROM BaseRows GROUP BY branch_id, filial_nome
    )"""
        tie = "F.filial_nome ASC"

    cte_header = f";WITH {cte_branches}{cte_locals},{cte_base},{cte_final}"
    post_where_sql = " AND ".join(post_parts)

    summary_sql = f"""{cte_header}
    SELECT
        COUNT(*) AS total_rows,
        SUM(ISNULL(F.qtd_skus, 0)) AS total_skus,
        SUM(ISNULL(F.saldo_disponivel, 0)) AS metric_1,
        SUM(ISNULL(F.saldo_fisico, 0)) AS metric_2,
        ROUND(SUM(ISNULL(F.valor_estoque_custo, 0)), 2) AS metric_3,
        ROUND(SUM(ISNULL(F.valor_estoque_capa, 0)), 2) AS metric_4
    FROM FinalSet F WHERE {post_where_sql}
    """
    data_sql, pag_mode = _finalize_paginated_query(
        cte_header, clean_spec, post_where_sql, tie, legacy_pagination, page, page_size, for_export, export_limit
    )
    tables = ["TABELA_SALDO_ITENS_GERAL (NOLOCK)", "ITENS_ESTOQUE_GERAL (NOLOCK)", "EDITORA (NOLOCK)", "TABELA_GENERO (NOLOCK)", "ITENS_ESTPRECO_ATUAL (NOLOCK)"]
    if has_locals:
        tables.append("TABELA_SALDO_ITENS (NOLOCK — por Local)")
    return {
        "spec": clean_spec,
        "summary_sql": summary_sql,
        "data_sql": data_sql,
        "params": tuple(pre_params + post_params),
        "tables_used": tables,
        "pagination_mode": pag_mode,
        "uses_local_stock": has_locals,
    }


# ── 2. COMPILADOR: vendas_faturamento ────────────────────────────────────────
def _compile_vendas(
    clean_spec: ReportSpec,
    target_branches: List[Dict[str, Any]],
    sales_cfops_raw: Optional[str],
    legacy_pagination: bool,
    page: int,
    page_size: int,
    for_export: bool,
    export_limit: Optional[int],
) -> Dict[str, Any]:
    ds_fields = get_dataset_meta("vendas_faturamento")["fields"]
    cte_branches, _, _ = _build_branches_cte(target_branches, include_locals=False)
    cfop_in = build_sargable_cfop_in(sales_cfops_raw)

    dt_from = f"{clean_spec.date_from} 00:00:00"
    dt_to = f"{clean_spec.date_to} 23:59:59"

    id_expr = _sql_identificador_saida_expr("ISNULL(NFI.COD_NATUREZA, NF.COD_NATUREZA)", "PF")
    op_expr = _sql_operacao_saida_expr("ISNULL(NFI.COD_NATUREZA, NF.COD_NATUREZA)", "PF")
    param_expr = "CAST(RTRIM(LTRIM(ISNULL(PF.DESC_PARAM_FISCAL, ''))) AS NVARCHAR(160))"
    gerou_fin_expr = (
        "CASE WHEN EXISTS ("
        "SELECT 1 FROM LANCTOS_CRECEBER LR WITH (NOLOCK) "
        "WHERE LR.COD_EMPRESA = NF.COD_EMPRESA "
        "AND LR.COD_FILIAL = NF.COD_FILIAL "
        "AND LR.COD_CLI = NF.COD_CLI "
        "AND LR.COD_NF = NF.COD_NF "
        "AND ISNULL(LR.STA_LANCTO_CRECEBER, '') NOT IN ('C', 'CA', 'CAN')"
        ") THEN N'SIM' ELSE N'NÃO' END"
    )

    cod_local_expr = "ISNULL(COALESCE(PV.COD_LOCAL, PF.COD_LOCAL), 0)"
    local_nome_expr = (
        "CAST(RTRIM(LTRIM(ISNULL(NULLIF(LE.NOM_LOCAL, ''), "
        "CASE WHEN COALESCE(PV.COD_LOCAL, PF.COD_LOCAL) IS NOT NULL "
        "THEN N'LOCAL #' + CAST(COALESCE(PV.COD_LOCAL, PF.COD_LOCAL) AS NVARCHAR(20)) "
        "ELSE N'(SEM LOCAL)' END))) AS NVARCHAR(160))"
    )

    sales_fiscal_map = {
        "identificador_fiscal": id_expr,
        "operacao_fiscal": op_expr,
        "parametro_fiscal": param_expr,
        "gerou_financeiro": gerou_fin_expr,
        "cfop": "RTRIM(LTRIM(ISNULL(NFI.COD_NATUREZA, '')))",
    }
    shared_dim_fields = {
        "nro_nf", "cod_local", "local_estoque", "cod_cli", "cliente_nome",
        "cliente_documento", "isbn", "titulo", "editora", "assunto",
    }
    shared_dim_map = {k: f"U.{k}" for k in shared_dim_fields}
    post_fields = {
        "qtd_vendida", "qtd_devolvida", "preco_unitario", "valor_bruto",
        "valor_liquido", "valor_devolvido", "venda_liquida_real", "desconto_pct",
    }
    post_map = {k: f"F.{k}" for k in post_fields}

    has_explicit_fiscal_filter = any(
        f.field in ("identificador_fiscal", "operacao_fiscal", "parametro_fiscal")
        for f in clean_spec.filters
    )

    # Inclui devoluções de vendas (NF_MESTRE EDEVSIM + NF_ENTRADA EDEVSIM) sempre que o escopo for de Vendas
    # (exclui apenas quando o usuário pede explicitamente Remessa de Consignação, Doação ou operação não-venda)
    include_sales_returns = True
    for f in clean_spec.filters:
        v_up = str(f.value or "").strip().upper()
        if f.field == "identificador_fiscal" and f.operator == "eq" and v_up and v_up not in ("SVENDA", "EDEVSIM"):
            include_sales_returns = False
        elif f.field == "operacao_fiscal" and f.operator == "eq" and v_up and "VENDA" not in v_up and "DEVOLU" not in v_up:
            include_sales_returns = False
        elif f.field == "gerou_financeiro" and f.operator == "eq" and v_up in ("NÃO", "NAO"):
            include_sales_returns = False

    dev_cfop_in = "'1201','1202','2201','2202','3201','3202','1411','2411'"

    pre_parts = [
        "NF.DAT_EMISSAO_NF >= CONVERT(DATETIME, %s, 120)",
        "NF.DAT_EMISSAO_NF <= CONVERT(DATETIME, %s, 120)",
        "ISNULL(NF.SIT_NF, '') NOT IN ('C', 'CAN')",
    ]
    if include_sales_returns:
        pre_parts.append(
            f"(RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) <> 'EDEVSIM' "
            f"AND REPLACE(RTRIM(LTRIM(ISNULL(NFI.COD_NATUREZA, ''))), '.', '') NOT IN ({dev_cfop_in}))"
        )
    if not has_explicit_fiscal_filter:
        pre_parts.append(f"NFI.COD_NATUREZA IN ({cfop_in})")

    sales_params: List[Any] = [dt_from, dt_to]
    shared_parts, shared_params = ["1 = 1"], []
    post_parts, post_params = ["1 = 1"], []

    for f in clean_spec.filters:
        if f.field in sales_fiscal_map:
            c, p = _compile_filter_clause(f, sales_fiscal_map, ds_fields)
            if c:
                pre_parts.append(c)
                sales_params.extend(p)
        elif f.field in shared_dim_map:
            c, p = _compile_filter_clause(f, shared_dim_map, ds_fields)
            if c:
                shared_parts.append(c)
                shared_params.extend(p)
        elif f.field in post_map:
            c, p = _compile_filter_clause(f, post_map, ds_fields)
            if c:
                post_parts.append(c)
                post_params.extend(p)

    sales_branch_sql = f"""
        SELECT
            B.branch_id,
            B.filial_nome,
            NF.COD_NF AS cod_nf_venda,
            CAST(NF.DAT_EMISSAO_NF AS DATE) AS data_emissao,
            CAST(RTRIM(LTRIM(ISNULL(CAST(NF.NRO_NOTA_FISCAL AS VARCHAR(40)), CAST(NF.COD_NF AS VARCHAR(40))))) AS NVARCHAR(40)) AS nro_nf,
            {id_expr} AS identificador_fiscal,
            {op_expr} AS operacao_fiscal,
            {param_expr} AS parametro_fiscal,
            {gerou_fin_expr} AS gerou_financeiro,
            CAST(RTRIM(LTRIM(ISNULL(NFI.COD_NATUREZA, ''))) AS NVARCHAR(20)) AS cfop,
            {cod_local_expr} AS cod_local,
            {local_nome_expr} AS local_estoque,
            ISNULL(NF.COD_CLI, 0) AS cod_cli,
            CAST(RTRIM(LTRIM(ISNULL(C.NOM_CLI, N'(CONSUMIDOR / NÃO IDENTIFICADO)'))) AS NVARCHAR(255)) AS cliente_nome,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(C.CNPJ, ''), ISNULL(C.CPF, '')))) AS NVARCHAR(40)) AS cliente_documento,
            NFI.COD_ITEM AS cod_item,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100)) AS isbn,
            CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(400)) AS titulo,
            CAST(RTRIM(LTRIM(ISNULL(ED.NOM_FANTASIA, ISNULL(ED.NOM_EDITORA, N'(SEM EDITORA)')))) AS NVARCHAR(250)) AS editora,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(G.NOM_GENERO, ''), N'(SEM GÊNERO)'))) AS NVARCHAR(250)) AS assunto,
            CAST(ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS qtd_vendida,
            CAST(0.0 AS FLOAT) AS qtd_devolvida,
            CAST(ISNULL(NFI.VLR_BRUTO_ITEM, ISNULL(NFI.VLR_LIQUIDO_ITEM, 0)) * ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS valor_bruto,
            CAST(ISNULL(NFI.VLR_LIQUIDO_ITEM, 0) * ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS valor_liquido,
            CAST(0.0 AS FLOAT) AS valor_devolvido
        FROM NF_ITENS NFI WITH (NOLOCK)
        INNER JOIN NF_MESTRE NF WITH (NOLOCK)
            ON NF.COD_NF = NFI.COD_NF AND NF.COD_FILIAL = NFI.COD_FILIAL AND NF.COD_EMPRESA = NFI.COD_EMPRESA
        INNER JOIN SelectedBranches B
            ON B.cod_empresa = NF.COD_EMPRESA AND B.cod_filial = NF.COD_FILIAL
        LEFT JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
            ON PF.COD_EMPRESA = NF.COD_EMPRESA AND PF.COD_FILIAL = NF.COD_FILIAL AND PF.COD_PARAM_FISCAL = NF.COD_PARAM_FISCAL
        LEFT JOIN PEDIDOS_VENDA PV WITH (NOLOCK)
            ON PV.COD_EMPRESA = NF.COD_EMPRESA AND PV.COD_FILIAL = NF.COD_FILIAL AND PV.COD_CLI = NF.COD_CLI AND PV.COD_PED_VENDA = NF.COD_PED_VENDA
        LEFT JOIN LOCAL_ESTOQUE LE WITH (NOLOCK)
            ON LE.COD_EMPRESA = NF.COD_EMPRESA AND LE.COD_FILIAL = NF.COD_FILIAL AND LE.COD_LOCAL = COALESCE(PV.COD_LOCAL, PF.COD_LOCAL)
        LEFT JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK) ON I.COD_ITEM = NFI.COD_ITEM
        LEFT JOIN EDITORA ED WITH (NOLOCK) ON ED.COD_EDITORA = I.COD_EDITORA
        LEFT JOIN TABELA_GENERO G WITH (NOLOCK) ON G.COD_GENERO = I.COD_GENERO
        LEFT JOIN CLIENTES C WITH (NOLOCK) ON C.COD_CLI = NF.COD_CLI
        WHERE {' AND '.join(pre_parts)}
    """

    union_branches = [sales_branch_sql]
    returns_params: List[Any] = []
    tables_used = [
        "NF_MESTRE (NOLOCK)",
        "NF_ITENS (NOLOCK)",
        "PEDIDOS_VENDA (NOLOCK)",
        "LOCAL_ESTOQUE (NOLOCK)",
        "PARAMETROS_FISCAIS (NOLOCK)",
        "LANCTOS_CRECEBER (NOLOCK)",
        "ITENS_ESTOQUE_GERAL (NOLOCK)",
        "EDITORA (NOLOCK)",
        "TABELA_GENERO (NOLOCK)",
        "CLIENTES (NOLOCK)",
    ]

    if include_sales_returns:
        ret_emit_local_nome = (
            "CAST(RTRIM(LTRIM(ISNULL(NULLIF(LE.NOM_LOCAL, ''), "
            "CASE WHEN COALESCE(PV.COD_LOCAL, PF.COD_LOCAL) IS NOT NULL "
            "THEN N'LOCAL #' + CAST(COALESCE(PV.COD_LOCAL, PF.COD_LOCAL) AS NVARCHAR(20)) "
            "ELSE N'(SEM LOCAL)' END))) AS NVARCHAR(160))"
        )
        ret_rec_local_nome = (
            "CAST(RTRIM(LTRIM(ISNULL(NULLIF(LE.NOM_LOCAL, ''), "
            "CASE WHEN COALESCE(NE.COD_LOCAL, PF.COD_LOCAL) IS NOT NULL "
            "THEN N'LOCAL #' + CAST(COALESCE(NE.COD_LOCAL, PF.COD_LOCAL) AS NVARCHAR(20)) "
            "ELSE N'(SEM LOCAL)' END))) AS NVARCHAR(160))"
        )
        returns_mestre_sql = f"""
        SELECT
            B.branch_id,
            B.filial_nome,
            CAST(NULL AS INT) AS cod_nf_venda,
            CAST(NF.DAT_EMISSAO_NF AS DATE) AS data_emissao,
            CAST(RTRIM(LTRIM(ISNULL(CAST(NF.NRO_NOTA_FISCAL AS VARCHAR(40)), CAST(NF.COD_NF AS VARCHAR(40))))) AS NVARCHAR(40)) AS nro_nf,
            N'EDEVSIM' AS identificador_fiscal,
            N'DEVOLUÇÃO DE VENDA (EMITIDA)' AS operacao_fiscal,
            {param_expr} AS parametro_fiscal,
            N'DEVOLUÇÃO' AS gerou_financeiro,
            CAST(RTRIM(LTRIM(ISNULL(NFI.COD_NATUREZA, ''))) AS NVARCHAR(20)) AS cfop,
            ISNULL(COALESCE(PV.COD_LOCAL, PF.COD_LOCAL), 0) AS cod_local,
            {ret_emit_local_nome} AS local_estoque,
            ISNULL(NF.COD_CLI, 0) AS cod_cli,
            CAST(RTRIM(LTRIM(ISNULL(C.NOM_CLI, N'(CONSUMIDOR / NÃO IDENTIFICADO)'))) AS NVARCHAR(255)) AS cliente_nome,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(C.CNPJ, ''), ISNULL(C.CPF, '')))) AS NVARCHAR(40)) AS cliente_documento,
            NFI.COD_ITEM AS cod_item,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100)) AS isbn,
            CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(400)) AS titulo,
            CAST(RTRIM(LTRIM(ISNULL(ED.NOM_FANTASIA, ISNULL(ED.NOM_EDITORA, N'(SEM EDITORA)')))) AS NVARCHAR(250)) AS editora,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(G.NOM_GENERO, ''), N'(SEM GÊNERO)'))) AS NVARCHAR(250)) AS assunto,
            CAST(0.0 AS FLOAT) AS qtd_vendida,
            CAST(ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS qtd_devolvida,
            CAST(0.0 AS FLOAT) AS valor_bruto,
            CAST(0.0 AS FLOAT) AS valor_liquido,
            CAST(ISNULL(NFI.VLR_LIQUIDO_ITEM, 0) * ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS valor_devolvido
        FROM NF_ITENS NFI WITH (NOLOCK)
        INNER JOIN NF_MESTRE NF WITH (NOLOCK)
            ON NF.COD_NF = NFI.COD_NF AND NF.COD_FILIAL = NFI.COD_FILIAL AND NF.COD_EMPRESA = NFI.COD_EMPRESA
        INNER JOIN SelectedBranches B
            ON B.cod_empresa = NF.COD_EMPRESA AND B.cod_filial = NF.COD_FILIAL
        LEFT JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
            ON PF.COD_EMPRESA = NF.COD_EMPRESA AND PF.COD_FILIAL = NF.COD_FILIAL AND PF.COD_PARAM_FISCAL = NF.COD_PARAM_FISCAL
        LEFT JOIN PEDIDOS_VENDA PV WITH (NOLOCK)
            ON PV.COD_EMPRESA = NF.COD_EMPRESA AND PV.COD_FILIAL = NF.COD_FILIAL AND PV.COD_CLI = NF.COD_CLI AND PV.COD_PED_VENDA = NF.COD_PED_VENDA
        LEFT JOIN LOCAL_ESTOQUE LE WITH (NOLOCK)
            ON LE.COD_EMPRESA = NF.COD_EMPRESA AND LE.COD_FILIAL = NF.COD_FILIAL AND LE.COD_LOCAL = COALESCE(PV.COD_LOCAL, PF.COD_LOCAL)
        LEFT JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK) ON I.COD_ITEM = NFI.COD_ITEM
        LEFT JOIN EDITORA ED WITH (NOLOCK) ON ED.COD_EDITORA = I.COD_EDITORA
        LEFT JOIN TABELA_GENERO G WITH (NOLOCK) ON G.COD_GENERO = I.COD_GENERO
        LEFT JOIN CLIENTES C WITH (NOLOCK) ON C.COD_CLI = NF.COD_CLI
        WHERE NF.DAT_EMISSAO_NF >= CONVERT(DATETIME, %s, 120)
          AND NF.DAT_EMISSAO_NF <= CONVERT(DATETIME, %s, 120)
          AND ISNULL(NF.SIT_NF, '') NOT IN ('C', 'CAN')
          AND (
              RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'EDEVSIM'
              OR REPLACE(RTRIM(LTRIM(ISNULL(NFI.COD_NATUREZA, ''))), '.', '') IN ({dev_cfop_in})
          )
    """
        returns_entrada_sql = f"""
        SELECT
            B.branch_id,
            B.filial_nome,
            CAST(NULL AS INT) AS cod_nf_venda,
            CAST(NE.DAT_EMISSAO_NF AS DATE) AS data_emissao,
            CAST(RTRIM(LTRIM(ISNULL(CAST(NE.NRO_NOTA_FISCAL AS VARCHAR(40)), CAST(NE.COD_NF_ENTRADA AS VARCHAR(40))))) AS NVARCHAR(40)) AS nro_nf,
            N'EDEVSIM' AS identificador_fiscal,
            N'DEVOLUÇÃO DE VENDA (RECEBIDA)' AS operacao_fiscal,
            {param_expr} AS parametro_fiscal,
            N'DEVOLUÇÃO' AS gerou_financeiro,
            CAST(RTRIM(LTRIM(ISNULL(INF.COD_NATUREZA, ''))) AS NVARCHAR(20)) AS cfop,
            ISNULL(COALESCE(NE.COD_LOCAL, PF.COD_LOCAL), 0) AS cod_local,
            {ret_rec_local_nome} AS local_estoque,
            ISNULL(NE.COD_CLI, 0) AS cod_cli,
            CAST(RTRIM(LTRIM(ISNULL(C.NOM_CLI, N'(CONSUMIDOR / NÃO IDENTIFICADO)'))) AS NVARCHAR(255)) AS cliente_nome,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(C.CNPJ, ''), ISNULL(C.CPF, '')))) AS NVARCHAR(40)) AS cliente_documento,
            INF.COD_ITEM AS cod_item,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100)) AS isbn,
            CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(400)) AS titulo,
            CAST(RTRIM(LTRIM(ISNULL(ED.NOM_FANTASIA, ISNULL(ED.NOM_EDITORA, N'(SEM EDITORA)')))) AS NVARCHAR(250)) AS editora,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(G.NOM_GENERO, ''), N'(SEM GÊNERO)'))) AS NVARCHAR(250)) AS assunto,
            CAST(0.0 AS FLOAT) AS qtd_vendida,
            CAST(ISNULL(INF.QTD_ITENS, 0) AS FLOAT) AS qtd_devolvida,
            CAST(0.0 AS FLOAT) AS valor_bruto,
            CAST(0.0 AS FLOAT) AS valor_liquido,
            CAST(ISNULL(INF.VLR_LIQUIDO_ITEM, 0) * ISNULL(INF.QTD_ITENS, 0) AS FLOAT) AS valor_devolvido
        FROM ITENS_NOTAS_FISCAIS INF WITH (NOLOCK)
        INNER JOIN NF_ENTRADA NE WITH (NOLOCK)
            ON NE.COD_NF_ENTRADA = INF.COD_NF_ENTRADA AND NE.COD_FILIAL = INF.COD_FILIAL AND NE.COD_EMPRESA = INF.COD_EMPRESA
        INNER JOIN SelectedBranches B
            ON B.cod_empresa = NE.COD_EMPRESA AND B.cod_filial = NE.COD_FILIAL
        LEFT JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
            ON PF.COD_EMPRESA = NE.COD_EMPRESA AND PF.COD_FILIAL = NE.COD_FILIAL AND PF.COD_PARAM_FISCAL = NE.COD_PARAM_FISCAL
        LEFT JOIN LOCAL_ESTOQUE LE WITH (NOLOCK)
            ON LE.COD_EMPRESA = NE.COD_EMPRESA AND LE.COD_FILIAL = NE.COD_FILIAL AND LE.COD_LOCAL = COALESCE(NE.COD_LOCAL, PF.COD_LOCAL)
        LEFT JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK) ON I.COD_ITEM = INF.COD_ITEM
        LEFT JOIN EDITORA ED WITH (NOLOCK) ON ED.COD_EDITORA = I.COD_EDITORA
        LEFT JOIN TABELA_GENERO G WITH (NOLOCK) ON G.COD_GENERO = I.COD_GENERO
        LEFT JOIN CLIENTES C WITH (NOLOCK) ON C.COD_CLI = NE.COD_CLI
        WHERE NE.DAT_EMISSAO_NF >= CONVERT(DATETIME, %s, 120)
          AND NE.DAT_EMISSAO_NF <= CONVERT(DATETIME, %s, 120)
          AND ISNULL(NE.SIT_NF, '') NOT IN ('C', 'CAN')
          AND (
              RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'EDEVSIM'
              OR REPLACE(RTRIM(LTRIM(ISNULL(INF.COD_NATUREZA, ''))), '.', '') IN ({dev_cfop_in})
          )
    """
        union_branches.extend([returns_mestre_sql, returns_entrada_sql])
        returns_params.extend([dt_from, dt_to, dt_from, dt_to])
        tables_used.extend(["NF_ENTRADA (NOLOCK)", "ITENS_NOTAS_FISCAIS (NOLOCK)"])

    cte_base = f"""
    RawSalesAndReturns AS (
        {"UNION ALL".join(union_branches)}
    ),
    BaseRows AS (
        SELECT U.*
        FROM RawSalesAndReturns U
        WHERE {' AND '.join(shared_parts)}
    )"""

    if clean_spec.group_by == "NONE":
        cte_final = """
    FinalSet AS (
        SELECT
            data_emissao, nro_nf, identificador_fiscal, operacao_fiscal, parametro_fiscal, gerou_financeiro,
            cfop, filial_nome, cod_local, local_estoque, cod_cli, cliente_nome, cliente_documento,
            isbn, titulo, editora, assunto,
            CASE WHEN cod_nf_venda IS NOT NULL THEN 1 ELSE 0 END AS qtd_nfs,
            1 AS qtd_skus,
            qtd_vendida,
            qtd_devolvida,
            CASE WHEN qtd_vendida > 0 THEN ROUND(valor_liquido / qtd_vendida, 2) ELSE 0.0 END AS preco_unitario,
            ROUND(valor_bruto, 2) AS valor_bruto,
            ROUND(valor_liquido, 2) AS valor_liquido,
            ROUND(valor_devolvido, 2) AS valor_devolvido,
            ROUND(valor_liquido - valor_devolvido, 2) AS venda_liquida_real,
            CASE WHEN valor_bruto > 0 THEN ROUND(((valor_bruto - valor_liquido) / valor_bruto) * 100.0, 2) ELSE 0.0 END AS desconto_pct
        FROM BaseRows
    )"""
        tie = "F.nro_nf DESC"
    elif clean_spec.group_by == "ITEM":
        cte_final = """
    FinalSet AS (
        SELECT
            NULL AS data_emissao, N'' AS nro_nf, N'' AS identificador_fiscal, N'' AS operacao_fiscal, N'' AS parametro_fiscal, N'' AS gerou_financeiro,
            N'' AS cfop, N'Todas' AS filial_nome, 0 AS cod_local, N'' AS local_estoque, 0 AS cod_cli, N'' AS cliente_nome, N'' AS cliente_documento,
            MAX(isbn) AS isbn, MAX(titulo) AS titulo, MAX(editora) AS editora, MAX(assunto) AS assunto,
            COUNT(DISTINCT cod_nf_venda) AS qtd_nfs, 1 AS qtd_skus,
            SUM(qtd_vendida) AS qtd_vendida,
            SUM(qtd_devolvida) AS qtd_devolvida,
            CASE WHEN SUM(qtd_vendida) > 0 THEN ROUND(SUM(valor_liquido) / SUM(qtd_vendida), 2) ELSE 0.0 END AS preco_unitario,
            ROUND(SUM(valor_bruto), 2) AS valor_bruto,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_devolvido), 2) AS valor_devolvido,
            ROUND(SUM(valor_liquido) - SUM(valor_devolvido), 2) AS venda_liquida_real,
            CASE WHEN SUM(valor_bruto) > 0 THEN ROUND(((SUM(valor_bruto) - SUM(valor_liquido)) / SUM(valor_bruto)) * 100.0, 2) ELSE 0.0 END AS desconto_pct
        FROM BaseRows GROUP BY cod_item
    )"""
        tie = "F.isbn ASC"
    elif clean_spec.group_by == "EDITORA":
        cte_final = """
    FinalSet AS (
        SELECT
            NULL AS data_emissao, N'' AS nro_nf, N'' AS identificador_fiscal, N'' AS operacao_fiscal, N'' AS parametro_fiscal, N'' AS gerou_financeiro,
            N'' AS cfop, N'Todas' AS filial_nome, 0 AS cod_local, N'' AS local_estoque, 0 AS cod_cli, N'' AS cliente_nome, N'' AS cliente_documento,
            N'' AS isbn, N'' AS titulo,
            CASE WHEN RTRIM(LTRIM(ISNULL(editora, ''))) = '' THEN N'(SEM EDITORA)' ELSE editora END AS editora,
            N'' AS assunto,
            COUNT(DISTINCT cod_nf_venda) AS qtd_nfs, COUNT(DISTINCT cod_item) AS qtd_skus,
            SUM(qtd_vendida) AS qtd_vendida,
            SUM(qtd_devolvida) AS qtd_devolvida,
            CASE WHEN SUM(qtd_vendida) > 0 THEN ROUND(SUM(valor_liquido) / SUM(qtd_vendida), 2) ELSE 0.0 END AS preco_unitario,
            ROUND(SUM(valor_bruto), 2) AS valor_bruto,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_devolvido), 2) AS valor_devolvido,
            ROUND(SUM(valor_liquido) - SUM(valor_devolvido), 2) AS venda_liquida_real,
            CASE WHEN SUM(valor_bruto) > 0 THEN ROUND(((SUM(valor_bruto) - SUM(valor_liquido)) / SUM(valor_bruto)) * 100.0, 2) ELSE 0.0 END AS desconto_pct
        FROM BaseRows GROUP BY CASE WHEN RTRIM(LTRIM(ISNULL(editora, ''))) = '' THEN N'(SEM EDITORA)' ELSE editora END
    )"""
        tie = "F.editora ASC"
    elif clean_spec.group_by == "GENERO":
        cte_final = """
    FinalSet AS (
        SELECT
            NULL AS data_emissao, N'' AS nro_nf, N'' AS identificador_fiscal, N'' AS operacao_fiscal, N'' AS parametro_fiscal, N'' AS gerou_financeiro,
            N'' AS cfop, N'Todas' AS filial_nome, 0 AS cod_local, N'' AS local_estoque, 0 AS cod_cli, N'' AS cliente_nome, N'' AS cliente_documento,
            N'' AS isbn, N'' AS titulo, N'' AS editora,
            CASE WHEN RTRIM(LTRIM(ISNULL(assunto, ''))) = '' THEN N'(SEM GÊNERO)' ELSE assunto END AS assunto,
            COUNT(DISTINCT cod_nf_venda) AS qtd_nfs, COUNT(DISTINCT cod_item) AS qtd_skus,
            SUM(qtd_vendida) AS qtd_vendida,
            SUM(qtd_devolvida) AS qtd_devolvida,
            CASE WHEN SUM(qtd_vendida) > 0 THEN ROUND(SUM(valor_liquido) / SUM(qtd_vendida), 2) ELSE 0.0 END AS preco_unitario,
            ROUND(SUM(valor_bruto), 2) AS valor_bruto,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_devolvido), 2) AS valor_devolvido,
            ROUND(SUM(valor_liquido) - SUM(valor_devolvido), 2) AS venda_liquida_real,
            CASE WHEN SUM(valor_bruto) > 0 THEN ROUND(((SUM(valor_bruto) - SUM(valor_liquido)) / SUM(valor_bruto)) * 100.0, 2) ELSE 0.0 END AS desconto_pct
        FROM BaseRows GROUP BY CASE WHEN RTRIM(LTRIM(ISNULL(assunto, ''))) = '' THEN N'(SEM GÊNERO)' ELSE assunto END
    )"""
        tie = "F.assunto ASC"
    elif clean_spec.group_by == "CLIENTE":
        cte_final = """
    FinalSet AS (
        SELECT
            NULL AS data_emissao, N'' AS nro_nf, N'' AS identificador_fiscal, N'' AS operacao_fiscal, N'' AS parametro_fiscal, N'' AS gerou_financeiro,
            N'' AS cfop, N'Todas' AS filial_nome, 0 AS cod_local, N'' AS local_estoque,
            cod_cli, MAX(cliente_nome) AS cliente_nome, MAX(cliente_documento) AS cliente_documento,
            N'' AS isbn, N'' AS titulo, N'' AS editora, N'' AS assunto,
            COUNT(DISTINCT cod_nf_venda) AS qtd_nfs, COUNT(DISTINCT cod_item) AS qtd_skus,
            SUM(qtd_vendida) AS qtd_vendida,
            SUM(qtd_devolvida) AS qtd_devolvida,
            CASE WHEN SUM(qtd_vendida) > 0 THEN ROUND(SUM(valor_liquido) / SUM(qtd_vendida), 2) ELSE 0.0 END AS preco_unitario,
            ROUND(SUM(valor_bruto), 2) AS valor_bruto,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_devolvido), 2) AS valor_devolvido,
            ROUND(SUM(valor_liquido) - SUM(valor_devolvido), 2) AS venda_liquida_real,
            CASE WHEN SUM(valor_bruto) > 0 THEN ROUND(((SUM(valor_bruto) - SUM(valor_liquido)) / SUM(valor_bruto)) * 100.0, 2) ELSE 0.0 END AS desconto_pct
        FROM BaseRows GROUP BY cod_cli
    )"""
        tie = "F.cliente_nome ASC"
    elif clean_spec.group_by == "LOCAL_ESTOQUE":
        cte_final = """
    FinalSet AS (
        SELECT
            NULL AS data_emissao, N'' AS nro_nf, N'' AS identificador_fiscal, N'' AS operacao_fiscal, N'' AS parametro_fiscal, N'' AS gerou_financeiro,
            N'' AS cfop, filial_nome, cod_local, local_estoque, 0 AS cod_cli, N'' AS cliente_nome, N'' AS cliente_documento,
            N'' AS isbn, N'' AS titulo, N'' AS editora, N'' AS assunto,
            COUNT(DISTINCT cod_nf_venda) AS qtd_nfs, COUNT(DISTINCT cod_item) AS qtd_skus,
            SUM(qtd_vendida) AS qtd_vendida,
            SUM(qtd_devolvida) AS qtd_devolvida,
            CASE WHEN SUM(qtd_vendida) > 0 THEN ROUND(SUM(valor_liquido) / SUM(qtd_vendida), 2) ELSE 0.0 END AS preco_unitario,
            ROUND(SUM(valor_bruto), 2) AS valor_bruto,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_devolvido), 2) AS valor_devolvido,
            ROUND(SUM(valor_liquido) - SUM(valor_devolvido), 2) AS venda_liquida_real,
            CASE WHEN SUM(valor_bruto) > 0 THEN ROUND(((SUM(valor_bruto) - SUM(valor_liquido)) / SUM(valor_bruto)) * 100.0, 2) ELSE 0.0 END AS desconto_pct
        FROM BaseRows GROUP BY branch_id, filial_nome, cod_local, local_estoque
    )"""
        tie = "F.local_estoque ASC"
    elif clean_spec.group_by == "OPERACAO":
        cte_final = """
    FinalSet AS (
        SELECT
            NULL AS data_emissao, N'' AS nro_nf, identificador_fiscal, operacao_fiscal, N'' AS parametro_fiscal, N'' AS gerou_financeiro,
            N'' AS cfop, N'Todas' AS filial_nome, 0 AS cod_local, N'' AS local_estoque, 0 AS cod_cli, N'' AS cliente_nome, N'' AS cliente_documento,
            N'' AS isbn, N'' AS titulo, N'' AS editora, N'' AS assunto,
            COUNT(DISTINCT cod_nf_venda) AS qtd_nfs, COUNT(DISTINCT cod_item) AS qtd_skus,
            SUM(qtd_vendida) AS qtd_vendida,
            SUM(qtd_devolvida) AS qtd_devolvida,
            CASE WHEN SUM(qtd_vendida) > 0 THEN ROUND(SUM(valor_liquido) / SUM(qtd_vendida), 2) ELSE 0.0 END AS preco_unitario,
            ROUND(SUM(valor_bruto), 2) AS valor_bruto,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_devolvido), 2) AS valor_devolvido,
            ROUND(SUM(valor_liquido) - SUM(valor_devolvido), 2) AS venda_liquida_real,
            CASE WHEN SUM(valor_bruto) > 0 THEN ROUND(((SUM(valor_bruto) - SUM(valor_liquido)) / SUM(valor_bruto)) * 100.0, 2) ELSE 0.0 END AS desconto_pct
        FROM BaseRows GROUP BY identificador_fiscal, operacao_fiscal
    )"""
        tie = "F.operacao_fiscal ASC"
    else:  # FILIAL
        cte_final = """
    FinalSet AS (
        SELECT
            NULL AS data_emissao, N'' AS nro_nf, N'' AS identificador_fiscal, N'' AS operacao_fiscal, N'' AS parametro_fiscal, N'' AS gerou_financeiro,
            N'' AS cfop, filial_nome, 0 AS cod_local, N'' AS local_estoque, 0 AS cod_cli, N'' AS cliente_nome, N'' AS cliente_documento,
            N'' AS isbn, N'' AS titulo, N'' AS editora, N'' AS assunto,
            COUNT(DISTINCT cod_nf_venda) AS qtd_nfs, COUNT(DISTINCT cod_item) AS qtd_skus,
            SUM(qtd_vendida) AS qtd_vendida,
            SUM(qtd_devolvida) AS qtd_devolvida,
            CASE WHEN SUM(qtd_vendida) > 0 THEN ROUND(SUM(valor_liquido) / SUM(qtd_vendida), 2) ELSE 0.0 END AS preco_unitario,
            ROUND(SUM(valor_bruto), 2) AS valor_bruto,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_devolvido), 2) AS valor_devolvido,
            ROUND(SUM(valor_liquido) - SUM(valor_devolvido), 2) AS venda_liquida_real,
            CASE WHEN SUM(valor_bruto) > 0 THEN ROUND(((SUM(valor_bruto) - SUM(valor_liquido)) / SUM(valor_bruto)) * 100.0, 2) ELSE 0.0 END AS desconto_pct
        FROM BaseRows GROUP BY branch_id, filial_nome
    )"""
        tie = "F.filial_nome ASC"

    cte_header = f";WITH {cte_branches},{cte_base},{cte_final}"
    post_where_sql = " AND ".join(post_parts)
    summary_sql = f"""{cte_header}
    SELECT
        COUNT(*) AS total_rows,
        SUM(ISNULL(F.qtd_nfs, 0)) AS total_skus,
        SUM(ISNULL(F.qtd_vendida, 0)) AS metric_1,
        CASE WHEN SUM(ISNULL(F.valor_bruto, 0)) > 0
            THEN ROUND(((SUM(ISNULL(F.valor_bruto, 0)) - SUM(ISNULL(F.valor_liquido, 0))) / SUM(ISNULL(F.valor_bruto, 0))) * 100.0, 2)
            ELSE 0.0 END AS metric_2,
        ROUND(SUM(ISNULL(F.valor_bruto, 0)), 2) AS metric_3,
        ROUND(SUM(ISNULL(F.valor_liquido, 0)), 2) AS metric_4,
        SUM(ISNULL(F.qtd_devolvida, 0)) AS qtd_devolvida,
        ROUND(SUM(ISNULL(F.valor_devolvido, 0)), 2) AS valor_devolvido,
        ROUND(SUM(ISNULL(F.venda_liquida_real, 0)), 2) AS venda_liquida_real
    FROM FinalSet F WHERE {post_where_sql}
    """
    data_sql, pag_mode = _finalize_paginated_query(
        cte_header, clean_spec, post_where_sql, tie, legacy_pagination, page, page_size, for_export, export_limit
    )
    return {
        "spec": clean_spec,
        "summary_sql": summary_sql,
        "data_sql": data_sql,
        "params": tuple(sales_params + returns_params + shared_params + post_params),
        "tables_used": tables_used,
        "pagination_mode": pag_mode,
        "uses_local_stock": False,
    }


# ── 2B. COMPILADOR: notas_fiscais (Emitidas & Recebidas + Financeiro + Volumes) ─
def _compile_notas_fiscais(
    clean_spec: ReportSpec,
    target_branches: List[Dict[str, Any]],
    legacy_pagination: bool,
    page: int,
    page_size: int,
    for_export: bool,
    export_limit: Optional[int],
) -> Dict[str, Any]:
    ds_fields = get_dataset_meta("notas_fiscais")["fields"]
    cte_branches, _, _ = _build_branches_cte(target_branches, include_locals=False)

    dt_from = f"{clean_spec.date_from} 00:00:00"
    dt_to = f"{clean_spec.date_to} 23:59:59"

    # Poda inteligente de braços: evita ler NF_ENTRADA se o filtro exige EMITIDA, e vice-versa!
    include_emitidas = True
    include_recebidas = True
    for f in clean_spec.filters:
        if f.field == "tipo_nota" and f.operator == "eq":
            v = str(f.value or "").strip().upper()
            if v == "EMITIDA":
                include_recebidas = False
            elif v == "RECEBIDA":
                include_emitidas = False
        elif f.field == "tipo_nota" and f.operator == "neq":
            v = str(f.value or "").strip().upper()
            if v == "EMITIDA":
                include_emitidas = False
            elif v == "RECEBIDA":
                include_recebidas = False
        elif f.field == "identificador_fiscal" and f.operator == "eq":
            v = str(f.value or "").strip().upper()
            if v.startswith("S"):
                include_recebidas = False
            elif v.startswith("E") and v not in ("EDEVSIM", "EDEVOLU"):
                # EDEVSIM (Devolução de Venda) e EDEVOLU (Devolução de Consignação) podem existir tanto em NF_MESTRE quanto em NF_ENTRADA
                include_emitidas = False

    if not include_emitidas and not include_recebidas:
        include_emitidas = True

    id_saida = _sql_identificador_saida_expr("SE.COD_NATUREZA", "PF")
    op_saida = _sql_operacao_saida_expr("SE.COD_NATUREZA", "PF")
    id_entrada = _sql_identificador_entrada_expr("SR.COD_NATUREZA", "PF")
    op_entrada = _sql_operacao_entrada_expr("SR.COD_NATUREZA", "PF")

    helper_ctes: List[str] = [
        """
    FornecUnico AS (
        SELECT
            FG.COD_EMPRESA,
            FG.COD_FILIAL,
            FG.COD_FORNECEDOR,
            MAX(FG.NOM_FORNECEDOR) AS NOM_FORNECEDOR,
            MAX(NULLIF(FG.CNPF_CNPJ, '')) AS CNPF_CNPJ,
            MAX(NULLIF(FG.CPF, '')) AS CPF
        FROM FORNECEDORES_GERAL FG WITH (NOLOCK)
        INNER JOIN SelectedBranches B
            ON B.cod_empresa = FG.COD_EMPRESA AND B.cod_filial = FG.COD_FILIAL
        GROUP BY FG.COD_EMPRESA, FG.COD_FILIAL, FG.COD_FORNECEDOR
    )"""
    ]

    union_parts: List[str] = []
    pre_params: List[Any] = []
    tables_used: List[str] = ["PARAMETROS_FISCAIS (NOLOCK)", "FORNECEDORES_GERAL (NOLOCK)"]

    if include_emitidas:
        helper_ctes.append(
            """
    ScopedEmitidas AS (
        SELECT
            B.branch_id,
            B.filial_nome,
            NF.COD_EMPRESA,
            NF.COD_FILIAL,
            NF.COD_NF,
            NF.DAT_EMISSAO_NF,
            NF.DAT_SAIDA_NF,
            NF.NRO_NOTA_FISCAL,
            NF.SERIE_FISCAL,
            NF.SIT_NF,
            NF.COD_PED_VENDA,
            NF.CHAVE_ACESSO_NFE,
            NF.STA_CLI,
            NF.COD_CLI,
            NF.COD_PARAM_FISCAL,
            NF.COD_NATUREZA,
            NF.VOLUME_NF,
            NF.PES_VOLUME,
            NF.PESO_LIQUIDO,
            NF.VLR_BRUTO_NF,
            NF.VLR_DESCONTO_NF,
            NF.VLR_FRETE_NF,
            NF.VLR_LIQUIDO_NF
        FROM NF_MESTRE NF WITH (NOLOCK)
        INNER JOIN SelectedBranches B
            ON B.cod_empresa = NF.COD_EMPRESA AND B.cod_filial = NF.COD_FILIAL
        WHERE NF.DAT_EMISSAO_NF >= CONVERT(DATETIME, %s, 120)
          AND NF.DAT_EMISSAO_NF <= CONVERT(DATETIME, %s, 120)
    ),
    FinCR AS (
        SELECT
            LR.COD_EMPRESA,
            LR.COD_FILIAL,
            LR.COD_CLI,
            LR.COD_NF,
            COUNT(*) AS qtd_titulos_fin,
            SUM(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0))) AS valor_financeiro
        FROM LANCTOS_CRECEBER LR WITH (NOLOCK)
        INNER JOIN ScopedEmitidas SE
            ON SE.COD_EMPRESA = LR.COD_EMPRESA
           AND SE.COD_FILIAL = LR.COD_FILIAL
           AND SE.COD_CLI = LR.COD_CLI
           AND SE.COD_NF = LR.COD_NF
        WHERE ISNULL(LR.STA_LANCTO_CRECEBER, '') NOT IN ('C', 'CA', 'CAN')
        GROUP BY LR.COD_EMPRESA, LR.COD_FILIAL, LR.COD_CLI, LR.COD_NF
    ),
    ItOut AS (
        SELECT
            NFI.COD_EMPRESA,
            NFI.COD_FILIAL,
            NFI.COD_NF,
            COUNT(*) AS qtd_itens,
            SUM(ISNULL(NFI.QTD_ITENS, 0)) AS qtd_exemplares
        FROM NF_ITENS NFI WITH (NOLOCK)
        INNER JOIN ScopedEmitidas SE
            ON SE.COD_EMPRESA = NFI.COD_EMPRESA
           AND SE.COD_FILIAL = NFI.COD_FILIAL
           AND SE.COD_NF = NFI.COD_NF
        GROUP BY NFI.COD_EMPRESA, NFI.COD_FILIAL, NFI.COD_NF
    )"""
        )
        union_parts.append(
            f"""
        SELECT
            SE.branch_id,
            SE.filial_nome,
            SE.COD_EMPRESA AS _cod_empresa,
            SE.COD_FILIAL AS _cod_filial,
            SE.COD_NF AS _cod_nf,
            N'EMITIDA' AS _tipo_nota,
            N'EMITIDA' AS tipo_nota,
            CAST(SE.DAT_EMISSAO_NF AS DATE) AS data_emissao,
            CAST(ISNULL(SE.DAT_SAIDA_NF, SE.DAT_EMISSAO_NF) AS DATE) AS data_recepcao,
            CAST(RTRIM(LTRIM(ISNULL(CAST(SE.NRO_NOTA_FISCAL AS VARCHAR(40)), CAST(SE.COD_NF AS VARCHAR(40))))) AS NVARCHAR(40)) AS nro_nf,
            CAST(RTRIM(LTRIM(ISNULL(SE.SERIE_FISCAL, ''))) AS NVARCHAR(20)) AS serie,
            CASE WHEN ISNULL(SE.SIT_NF, '') IN ('C', 'CAN') THEN N'CANCELADA' ELSE N'ATIVA' END AS situacao_nf,
            CAST(ISNULL(CAST(SE.COD_PED_VENDA AS VARCHAR(40)), '') AS NVARCHAR(40)) AS cod_pedido,
            CAST(RTRIM(LTRIM(ISNULL(SE.CHAVE_ACESSO_NFE, ''))) AS NVARCHAR(60)) AS chave_nfe,
            CASE WHEN UPPER(ISNULL(SE.STA_CLI, 'C')) = 'F' THEN N'FORNECEDOR' ELSE N'CLIENTE' END AS tipo_parceiro,
            ISNULL(SE.COD_CLI, 0) AS cod_parceiro,
            CAST(RTRIM(LTRIM(CASE
                WHEN UPPER(ISNULL(SE.STA_CLI, 'C')) = 'F' THEN ISNULL(F_OUT.NOM_FORNECEDOR, N'(FORNECEDOR NÃO IDENTIFICADO)')
                ELSE ISNULL(C.NOM_CLI, N'(CONSUMIDOR / NÃO IDENTIFICADO)')
            END)) AS NVARCHAR(255)) AS parceiro_nome,
            CAST(RTRIM(LTRIM(CASE
                WHEN UPPER(ISNULL(SE.STA_CLI, 'C')) = 'F' THEN ISNULL(F_OUT.CNPF_CNPJ, ISNULL(F_OUT.CPF, ''))
                ELSE ISNULL(NULLIF(C.CNPJ, ''), ISNULL(C.CPF, ''))
            END)) AS NVARCHAR(40)) AS parceiro_documento,
            {id_saida} AS identificador_fiscal,
            {op_saida} AS operacao_fiscal,
            CAST(RTRIM(LTRIM(ISNULL(PF.DESC_PARAM_FISCAL, ''))) AS NVARCHAR(160)) AS parametro_fiscal,
            CAST(RTRIM(LTRIM(ISNULL(SE.COD_NATUREZA, ''))) AS NVARCHAR(20)) AS cfop,
            CASE WHEN ISNULL(FIN.qtd_titulos_fin, 0) > 0 THEN N'SIM' ELSE N'NÃO' END AS gerou_financeiro,
            ISNULL(FIN.qtd_titulos_fin, 0) AS qtd_titulos_fin,
            CAST(ISNULL(FIN.valor_financeiro, 0) AS FLOAT) AS valor_financeiro,
            ISNULL(CAST(SE.VOLUME_NF AS INT), 0) AS volume_nf,
            CAST(ISNULL(SE.PES_VOLUME, ISNULL(SE.PESO_LIQUIDO, 0)) AS FLOAT) AS peso_bruto,
            ISNULL(IT.qtd_itens, 0) AS qtd_itens,
            CAST(ISNULL(IT.qtd_exemplares, 0) AS FLOAT) AS qtd_exemplares,
            CAST(ISNULL(SE.VLR_BRUTO_NF, 0) AS FLOAT) AS valor_bruto,
            CAST(ISNULL(SE.VLR_DESCONTO_NF, 0) AS FLOAT) AS valor_desconto,
            CAST(ISNULL(SE.VLR_FRETE_NF, 0) AS FLOAT) AS valor_frete,
            CAST(ISNULL(SE.VLR_LIQUIDO_NF, 0) AS FLOAT) AS valor_liquido
        FROM ScopedEmitidas SE
        LEFT JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
            ON PF.COD_EMPRESA = SE.COD_EMPRESA AND PF.COD_FILIAL = SE.COD_FILIAL AND PF.COD_PARAM_FISCAL = SE.COD_PARAM_FISCAL
        LEFT JOIN CLIENTES C WITH (NOLOCK)
            ON UPPER(ISNULL(SE.STA_CLI, 'C')) <> 'F' AND C.COD_CLI = SE.COD_CLI
        LEFT JOIN FornecUnico F_OUT
            ON UPPER(ISNULL(SE.STA_CLI, 'C')) = 'F'
           AND F_OUT.COD_EMPRESA = SE.COD_EMPRESA
           AND F_OUT.COD_FILIAL = SE.COD_FILIAL
           AND F_OUT.COD_FORNECEDOR = SE.COD_CLI
        LEFT JOIN FinCR FIN
            ON FIN.COD_EMPRESA = SE.COD_EMPRESA
           AND FIN.COD_FILIAL = SE.COD_FILIAL
           AND FIN.COD_CLI = SE.COD_CLI
           AND FIN.COD_NF = SE.COD_NF
        LEFT JOIN ItOut IT
            ON IT.COD_EMPRESA = SE.COD_EMPRESA
           AND IT.COD_FILIAL = SE.COD_FILIAL
           AND IT.COD_NF = SE.COD_NF
    """
        )
        pre_params.extend([dt_from, dt_to])
        tables_used.extend(["NF_MESTRE (NOLOCK)", "NF_ITENS (NOLOCK)", "LANCTOS_CRECEBER (NOLOCK)", "CLIENTES (NOLOCK)"])

    if include_recebidas:
        helper_ctes.append(
            """
    ScopedRecebidas AS (
        SELECT
            B.branch_id,
            B.filial_nome,
            NE.COD_EMPRESA,
            NE.COD_FILIAL,
            NE.COD_NF_ENTRADA,
            NE.DAT_EMISSAO_NF,
            NE.DAT_RECEPCAO_NF,
            NE.NRO_NOTA_FISCAL,
            NE.SERIE_FISCAL,
            NE.SIT_NF,
            NE.COD_PEDIDO,
            NE.CHAVE_ACESSO_NFE,
            NE.COD_FORNECEDOR,
            NE.COD_CLI,
            NE.COD_PARAM_FISCAL,
            NE.COD_NATUREZA,
            NE.VOLUME_NF,
            NE.VLR_BRUTO_NF,
            NE.VLR_DESCONTO_NF,
            NE.VLR_FRETE_NF,
            NE.VLR_LIQUIDO_NF
        FROM NF_ENTRADA NE WITH (NOLOCK)
        INNER JOIN SelectedBranches B
            ON B.cod_empresa = NE.COD_EMPRESA AND B.cod_filial = NE.COD_FILIAL
        WHERE NE.DAT_EMISSAO_NF >= CONVERT(DATETIME, %s, 120)
          AND NE.DAT_EMISSAO_NF <= CONVERT(DATETIME, %s, 120)
    ),
    FinCP AS (
        SELECT
            LP.COD_EMPRESA,
            LP.COD_FILIAL,
            LP.COD_NF_ENTRADA,
            COUNT(*) AS qtd_titulos_fin,
            SUM(ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0))) AS valor_financeiro
        FROM LANCTOS_CPAGAR_GERAL LP WITH (NOLOCK)
        INNER JOIN ScopedRecebidas SR
            ON SR.COD_EMPRESA = LP.COD_EMPRESA
           AND SR.COD_FILIAL = LP.COD_FILIAL
           AND SR.COD_NF_ENTRADA = LP.COD_NF_ENTRADA
        WHERE ISNULL(LP.STA_LANCTO_CPAGAR, '') NOT IN ('C', 'CA', 'CAN')
        GROUP BY LP.COD_EMPRESA, LP.COD_FILIAL, LP.COD_NF_ENTRADA
    ),
    ItIn AS (
        SELECT
            INF.COD_EMPRESA,
            INF.COD_FILIAL,
            INF.COD_NF_ENTRADA,
            COUNT(*) AS qtd_itens,
            SUM(ISNULL(INF.QTD_ITENS, 0)) AS qtd_exemplares
        FROM ITENS_NOTAS_FISCAIS INF WITH (NOLOCK)
        INNER JOIN ScopedRecebidas SR
            ON SR.COD_EMPRESA = INF.COD_EMPRESA
           AND SR.COD_FILIAL = INF.COD_FILIAL
           AND SR.COD_NF_ENTRADA = INF.COD_NF_ENTRADA
        GROUP BY INF.COD_EMPRESA, INF.COD_FILIAL, INF.COD_NF_ENTRADA
    )"""
        )
        union_parts.append(
            f"""
        SELECT
            SR.branch_id,
            SR.filial_nome,
            SR.COD_EMPRESA AS _cod_empresa,
            SR.COD_FILIAL AS _cod_filial,
            SR.COD_NF_ENTRADA AS _cod_nf,
            N'RECEBIDA' AS _tipo_nota,
            N'RECEBIDA' AS tipo_nota,
            CAST(SR.DAT_EMISSAO_NF AS DATE) AS data_emissao,
            CAST(ISNULL(SR.DAT_RECEPCAO_NF, SR.DAT_EMISSAO_NF) AS DATE) AS data_recepcao,
            CAST(RTRIM(LTRIM(ISNULL(CAST(SR.NRO_NOTA_FISCAL AS VARCHAR(40)), CAST(SR.COD_NF_ENTRADA AS VARCHAR(40))))) AS NVARCHAR(40)) AS nro_nf,
            CAST(RTRIM(LTRIM(ISNULL(SR.SERIE_FISCAL, ''))) AS NVARCHAR(20)) AS serie,
            CASE WHEN ISNULL(SR.SIT_NF, '') IN ('C', 'CAN') THEN N'CANCELADA' ELSE N'ATIVA' END AS situacao_nf,
            CAST(ISNULL(CAST(SR.COD_PEDIDO AS VARCHAR(40)), '') AS NVARCHAR(40)) AS cod_pedido,
            CAST(RTRIM(LTRIM(ISNULL(SR.CHAVE_ACESSO_NFE, ''))) AS NVARCHAR(60)) AS chave_nfe,
            CASE WHEN ISNULL(SR.COD_FORNECEDOR, 0) > 0 THEN N'FORNECEDOR' ELSE N'CLIENTE' END AS tipo_parceiro,
            CASE WHEN ISNULL(SR.COD_FORNECEDOR, 0) > 0 THEN ISNULL(SR.COD_FORNECEDOR, 0) ELSE ISNULL(SR.COD_CLI, 0) END AS cod_parceiro,
            CAST(RTRIM(LTRIM(CASE
                WHEN ISNULL(SR.COD_FORNECEDOR, 0) > 0 THEN ISNULL(F_IN.NOM_FORNECEDOR, N'(FORNECEDOR NÃO IDENTIFICADO)')
                ELSE ISNULL(C_IN.NOM_CLI, N'(CLIENTE NÃO IDENTIFICADO)')
            END)) AS NVARCHAR(255)) AS parceiro_nome,
            CAST(RTRIM(LTRIM(CASE
                WHEN ISNULL(SR.COD_FORNECEDOR, 0) > 0 THEN ISNULL(F_IN.CNPF_CNPJ, ISNULL(F_IN.CPF, ''))
                ELSE ISNULL(NULLIF(C_IN.CNPJ, ''), ISNULL(C_IN.CPF, ''))
            END)) AS NVARCHAR(40)) AS parceiro_documento,
            {id_entrada} AS identificador_fiscal,
            {op_entrada} AS operacao_fiscal,
            CAST(RTRIM(LTRIM(ISNULL(PF.DESC_PARAM_FISCAL, ''))) AS NVARCHAR(160)) AS parametro_fiscal,
            CAST(RTRIM(LTRIM(ISNULL(SR.COD_NATUREZA, ''))) AS NVARCHAR(20)) AS cfop,
            CASE WHEN ISNULL(FIN.qtd_titulos_fin, 0) > 0 THEN N'SIM' ELSE N'NÃO' END AS gerou_financeiro,
            ISNULL(FIN.qtd_titulos_fin, 0) AS qtd_titulos_fin,
            CAST(ISNULL(FIN.valor_financeiro, 0) AS FLOAT) AS valor_financeiro,
            ISNULL(CAST(SR.VOLUME_NF AS INT), 0) AS volume_nf,
            CAST(0.0 AS FLOAT) AS peso_bruto,
            ISNULL(IT.qtd_itens, 0) AS qtd_itens,
            CAST(ISNULL(IT.qtd_exemplares, 0) AS FLOAT) AS qtd_exemplares,
            CAST(ISNULL(SR.VLR_BRUTO_NF, 0) AS FLOAT) AS valor_bruto,
            CAST(ISNULL(SR.VLR_DESCONTO_NF, 0) AS FLOAT) AS valor_desconto,
            CAST(ISNULL(SR.VLR_FRETE_NF, 0) AS FLOAT) AS valor_frete,
            CAST(ISNULL(SR.VLR_LIQUIDO_NF, 0) AS FLOAT) AS valor_liquido
        FROM ScopedRecebidas SR
        LEFT JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
            ON PF.COD_EMPRESA = SR.COD_EMPRESA AND PF.COD_FILIAL = SR.COD_FILIAL AND PF.COD_PARAM_FISCAL = SR.COD_PARAM_FISCAL
        LEFT JOIN FornecUnico F_IN
            ON ISNULL(SR.COD_FORNECEDOR, 0) > 0
           AND F_IN.COD_EMPRESA = SR.COD_EMPRESA
           AND F_IN.COD_FILIAL = SR.COD_FILIAL
           AND F_IN.COD_FORNECEDOR = SR.COD_FORNECEDOR
        LEFT JOIN CLIENTES C_IN WITH (NOLOCK)
            ON ISNULL(SR.COD_FORNECEDOR, 0) <= 0 AND ISNULL(SR.COD_CLI, 0) > 0 AND C_IN.COD_CLI = SR.COD_CLI
        LEFT JOIN FinCP FIN
            ON FIN.COD_EMPRESA = SR.COD_EMPRESA
           AND FIN.COD_FILIAL = SR.COD_FILIAL
           AND FIN.COD_NF_ENTRADA = SR.COD_NF_ENTRADA
        LEFT JOIN ItIn IT
            ON IT.COD_EMPRESA = SR.COD_EMPRESA
           AND IT.COD_FILIAL = SR.COD_FILIAL
           AND IT.COD_NF_ENTRADA = SR.COD_NF_ENTRADA
    """
        )
        pre_params.extend([dt_from, dt_to])
        tables_used.extend(["NF_ENTRADA (NOLOCK)", "ITENS_NOTAS_FISCAIS (NOLOCK)", "LANCTOS_CPAGAR_GERAL (NOLOCK)"])

    # Filtros sobre atributos da nota (aplicados ANTES do GROUP BY) vs. métricas agregadas (DEPOIS do GROUP BY)
    base_filter_fields = {
        "tipo_nota", "nro_nf", "serie", "situacao_nf", "cod_pedido", "chave_nfe",
        "tipo_parceiro", "cod_parceiro", "parceiro_nome", "parceiro_documento",
        "identificador_fiscal", "operacao_fiscal", "parametro_fiscal", "cfop", "gerou_financeiro",
    }
    base_col_map = {k: f"U.{k}" for k in base_filter_fields}
    post_filter_fields = {
        "qtd_titulos_fin", "valor_financeiro", "volume_nf", "peso_bruto",
        "qtd_itens", "qtd_exemplares", "valor_bruto", "valor_desconto", "valor_frete", "valor_liquido",
    }
    post_col_map = {k: f"F.{k}" for k in post_filter_fields}

    base_where_parts, base_where_params = ["1 = 1"], []
    post_parts, post_params = ["1 = 1"], []

    for f in clean_spec.filters:
        if f.field in base_col_map:
            c, p = _compile_filter_clause(f, base_col_map, ds_fields)
            if c:
                base_where_parts.append(c)
                base_where_params.extend(p)
        elif f.field in post_col_map:
            c, p = _compile_filter_clause(f, post_col_map, ds_fields)
            if c:
                post_parts.append(c)
                post_params.extend(p)

    cte_base = f"""{",".join(helper_ctes)},
    RawNotes AS (
        {"UNION ALL".join(union_parts)}
    ),
    BaseRows AS (
        SELECT U.*
        FROM RawNotes U
        WHERE {' AND '.join(base_where_parts)}
    )"""

    extra_cols: Optional[List[str]] = None
    if clean_spec.group_by == "NONE":
        cte_final = """
    FinalSet AS (
        SELECT
            _cod_empresa, _cod_filial, _cod_nf, _tipo_nota,
            tipo_nota, data_emissao, data_recepcao, nro_nf, serie, situacao_nf, cod_pedido, chave_nfe,
            filial_nome, tipo_parceiro, cod_parceiro, parceiro_nome, parceiro_documento,
            identificador_fiscal, operacao_fiscal, parametro_fiscal, cfop,
            gerou_financeiro, qtd_titulos_fin,
            ROUND(valor_financeiro, 2) AS valor_financeiro,
            volume_nf,
            ROUND(peso_bruto, 2) AS peso_bruto,
            qtd_itens, qtd_exemplares,
            1 AS qtd_nfs,
            CASE WHEN tipo_nota = N'EMITIDA' THEN 1 ELSE 0 END AS qtd_emitidas,
            CASE WHEN tipo_nota = N'RECEBIDA' THEN 1 ELSE 0 END AS qtd_recebidas,
            CASE WHEN gerou_financeiro = N'SIM' THEN 1 ELSE 0 END AS qtd_com_financeiro,
            ROUND(valor_bruto, 2) AS valor_bruto,
            ROUND(valor_desconto, 2) AS valor_desconto,
            ROUND(valor_frete, 2) AS valor_frete,
            ROUND(valor_liquido, 2) AS valor_liquido
        FROM BaseRows
    )"""
        tie = "F._cod_nf DESC"
        if not for_export:
            extra_cols = ["_cod_nf", "_cod_empresa", "_cod_filial", "_tipo_nota"]
    elif clean_spec.group_by == "OPERACAO":
        cte_final = """
    FinalSet AS (
        SELECT
            0 AS _cod_empresa, 0 AS _cod_filial, 0 AS _cod_nf, N'' AS _tipo_nota,
            tipo_nota, NULL AS data_emissao, NULL AS data_recepcao, N'' AS nro_nf, N'' AS serie, N'' AS situacao_nf, N'' AS cod_pedido, N'' AS chave_nfe,
            N'Todas' AS filial_nome, N'' AS tipo_parceiro, 0 AS cod_parceiro, N'' AS parceiro_nome, N'' AS parceiro_documento,
            identificador_fiscal, operacao_fiscal, N'' AS parametro_fiscal, N'' AS cfop,
            N'' AS gerou_financeiro,
            SUM(qtd_titulos_fin) AS qtd_titulos_fin,
            ROUND(SUM(valor_financeiro), 2) AS valor_financeiro,
            SUM(volume_nf) AS volume_nf,
            ROUND(SUM(peso_bruto), 2) AS peso_bruto,
            SUM(qtd_itens) AS qtd_itens,
            SUM(qtd_exemplares) AS qtd_exemplares,
            COUNT(*) AS qtd_nfs,
            SUM(CASE WHEN tipo_nota = N'EMITIDA' THEN 1 ELSE 0 END) AS qtd_emitidas,
            SUM(CASE WHEN tipo_nota = N'RECEBIDA' THEN 1 ELSE 0 END) AS qtd_recebidas,
            SUM(CASE WHEN gerou_financeiro = N'SIM' THEN 1 ELSE 0 END) AS qtd_com_financeiro,
            ROUND(SUM(valor_bruto), 2) AS valor_bruto,
            ROUND(SUM(valor_desconto), 2) AS valor_desconto,
            ROUND(SUM(valor_frete), 2) AS valor_frete,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido
        FROM BaseRows
        GROUP BY tipo_nota, identificador_fiscal, operacao_fiscal
    )"""
        tie = "F.operacao_fiscal ASC"
    elif clean_spec.group_by == "PARCEIRO":
        cte_final = """
    FinalSet AS (
        SELECT
            0 AS _cod_empresa, 0 AS _cod_filial, 0 AS _cod_nf, N'' AS _tipo_nota,
            N'Ambas' AS tipo_nota, NULL AS data_emissao, NULL AS data_recepcao, N'' AS nro_nf, N'' AS serie, N'' AS situacao_nf, N'' AS cod_pedido, N'' AS chave_nfe,
            N'Todas' AS filial_nome, tipo_parceiro, cod_parceiro, MAX(parceiro_nome) AS parceiro_nome, MAX(parceiro_documento) AS parceiro_documento,
            N'' AS identificador_fiscal, N'' AS operacao_fiscal, N'' AS parametro_fiscal, N'' AS cfop,
            N'' AS gerou_financeiro,
            SUM(qtd_titulos_fin) AS qtd_titulos_fin,
            ROUND(SUM(valor_financeiro), 2) AS valor_financeiro,
            SUM(volume_nf) AS volume_nf,
            ROUND(SUM(peso_bruto), 2) AS peso_bruto,
            SUM(qtd_itens) AS qtd_itens,
            SUM(qtd_exemplares) AS qtd_exemplares,
            COUNT(*) AS qtd_nfs,
            SUM(CASE WHEN tipo_nota = N'EMITIDA' THEN 1 ELSE 0 END) AS qtd_emitidas,
            SUM(CASE WHEN tipo_nota = N'RECEBIDA' THEN 1 ELSE 0 END) AS qtd_recebidas,
            SUM(CASE WHEN gerou_financeiro = N'SIM' THEN 1 ELSE 0 END) AS qtd_com_financeiro,
            ROUND(SUM(valor_bruto), 2) AS valor_bruto,
            ROUND(SUM(valor_desconto), 2) AS valor_desconto,
            ROUND(SUM(valor_frete), 2) AS valor_frete,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido
        FROM BaseRows
        GROUP BY tipo_parceiro, cod_parceiro
    )"""
        tie = "F.parceiro_nome ASC"
    else:  # FILIAL
        cte_final = """
    FinalSet AS (
        SELECT
            0 AS _cod_empresa, 0 AS _cod_filial, 0 AS _cod_nf, N'' AS _tipo_nota,
            N'Ambas' AS tipo_nota, NULL AS data_emissao, NULL AS data_recepcao, N'' AS nro_nf, N'' AS serie, N'' AS situacao_nf, N'' AS cod_pedido, N'' AS chave_nfe,
            filial_nome, N'' AS tipo_parceiro, 0 AS cod_parceiro, N'' AS parceiro_nome, N'' AS parceiro_documento,
            N'' AS identificador_fiscal, N'' AS operacao_fiscal, N'' AS parametro_fiscal, N'' AS cfop,
            N'' AS gerou_financeiro,
            SUM(qtd_titulos_fin) AS qtd_titulos_fin,
            ROUND(SUM(valor_financeiro), 2) AS valor_financeiro,
            SUM(volume_nf) AS volume_nf,
            ROUND(SUM(peso_bruto), 2) AS peso_bruto,
            SUM(qtd_itens) AS qtd_itens,
            SUM(qtd_exemplares) AS qtd_exemplares,
            COUNT(*) AS qtd_nfs,
            SUM(CASE WHEN tipo_nota = N'EMITIDA' THEN 1 ELSE 0 END) AS qtd_emitidas,
            SUM(CASE WHEN tipo_nota = N'RECEBIDA' THEN 1 ELSE 0 END) AS qtd_recebidas,
            SUM(CASE WHEN gerou_financeiro = N'SIM' THEN 1 ELSE 0 END) AS qtd_com_financeiro,
            ROUND(SUM(valor_bruto), 2) AS valor_bruto,
            ROUND(SUM(valor_desconto), 2) AS valor_desconto,
            ROUND(SUM(valor_frete), 2) AS valor_frete,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido
        FROM BaseRows
        GROUP BY branch_id, filial_nome
    )"""
        tie = "F.filial_nome ASC"

    cte_header = f";WITH {cte_branches},{cte_base},{cte_final}"
    post_where_sql = " AND ".join(post_parts)
    summary_sql = f"""{cte_header}
    SELECT
        COUNT(*) AS total_rows,
        SUM(ISNULL(F.qtd_com_financeiro, 0)) AS total_skus,
        SUM(ISNULL(F.volume_nf, 0)) AS metric_1,
        SUM(ISNULL(F.qtd_exemplares, 0)) AS metric_2,
        ROUND(SUM(ISNULL(F.valor_bruto, 0)), 2) AS metric_3,
        ROUND(SUM(ISNULL(F.valor_liquido, 0)), 2) AS metric_4
    FROM FinalSet F WHERE {post_where_sql}
    """
    data_sql, pag_mode = _finalize_paginated_query(
        cte_header,
        clean_spec,
        post_where_sql,
        tie,
        legacy_pagination,
        page,
        page_size,
        for_export,
        export_limit,
        extra_select_cols=extra_cols,
    )
    return {
        "spec": clean_spec,
        "summary_sql": summary_sql,
        "data_sql": data_sql,
        "params": tuple(pre_params + base_where_params + post_params),
        "tables_used": list(dict.fromkeys(tables_used)),
        "pagination_mode": pag_mode,
        "uses_local_stock": False,
    }


# ── 3. COMPILADOR: fornecedores_cadastro ─────────────────────────────────────
def _compile_fornecedores(
    clean_spec: ReportSpec,
    target_branches: List[Dict[str, Any]],
    legacy_pagination: bool,
    page: int,
    page_size: int,
    for_export: bool,
    export_limit: Optional[int],
) -> Dict[str, Any]:
    ds_fields = get_dataset_meta("fornecedores_cadastro")["fields"]
    cte_branches, _, _ = _build_branches_cte(target_branches, include_locals=False)

    pre_map = {
        "cod_fornecedor": "FG.COD_FORNECEDOR",
        "razao_social": "CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FORNECEDOR, ''))) AS NVARCHAR(255))",
        "nome_fantasia": "CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FANTASIA, ''))) AS NVARCHAR(255))",
        "cnpj": "CAST(RTRIM(LTRIM(ISNULL(NULLIF(FG.CNPF_CNPJ, ''), ISNULL(FG.CPF, '')))) AS NVARCHAR(40))",
        "grupo_fornecedor": "CAST(RTRIM(LTRIM(ISNULL(GF.NOM_GRP_FORNECEDOR, ''))) AS NVARCHAR(200))",
        "email": "CAST(RTRIM(LTRIM(ISNULL(NULLIF(FG.END_EMAIL_PED_COMPRAS, ''), ISNULL(FG.END_EMAIL, '')))) AS NVARCHAR(255))",
        "prazo_pagamentos": "CAST(RTRIM(LTRIM(ISNULL(FG.PRAZO_PAGAMENTOS, ''))) AS NVARCHAR(100))",
        "prazo_entrega": "ISNULL(FG.PRAZO_ENTREGA, 0)",
        "faturamento_minimo": "ISNULL(FG.FAT_MINIMO, 0)",
    }
    post_map = {"qtd_editoras": "F.qtd_editoras"}
    pre_parts, pre_params, post_parts, post_params = ["1 = 1"], [], ["1 = 1"], []
    for f in clean_spec.filters:
        if f.field in pre_map:
            c, p = _compile_filter_clause(f, pre_map, ds_fields)
            if c:
                pre_parts.append(c)
                pre_params.extend(p)
        elif f.field in post_map:
            c, p = _compile_filter_clause(f, post_map, ds_fields)
            if c:
                post_parts.append(c)
                post_params.extend(p)

    cte_base = f"""
    EdCount AS (
        SELECT COD_EMPRESA, COD_FILIAL, COD_GRP_FORNECEDOR, COD_FORNECEDOR, COUNT(DISTINCT COD_EDITORA) AS qtd_ed
        FROM EDITORAS_FORNEC WITH (NOLOCK)
        GROUP BY COD_EMPRESA, COD_FILIAL, COD_GRP_FORNECEDOR, COD_FORNECEDOR
    ),
    BaseRows AS (
        SELECT
            B.branch_id,
            B.filial_nome,
            FG.COD_FORNECEDOR AS cod_fornecedor,
            CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FORNECEDOR, ''))) AS NVARCHAR(255)) AS razao_social,
            CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FANTASIA, ''))) AS NVARCHAR(255)) AS nome_fantasia,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(FG.CNPF_CNPJ, ''), ISNULL(FG.CPF, '')))) AS NVARCHAR(40)) AS cnpj,
            CAST(RTRIM(LTRIM(ISNULL(GF.NOM_GRP_FORNECEDOR, N'(SEM GRUPO)'))) AS NVARCHAR(200)) AS grupo_fornecedor,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(FG.END_EMAIL_PED_COMPRAS, ''), ISNULL(FG.END_EMAIL, '')))) AS NVARCHAR(255)) AS email,
            CAST(RTRIM(LTRIM(ISNULL(FG.PRAZO_PAGAMENTOS, ''))) AS NVARCHAR(100)) AS prazo_pagamentos,
            ISNULL(FG.PRAZO_ENTREGA, 0) AS prazo_entrega,
            CAST(ISNULL(FG.FAT_MINIMO, 0) AS FLOAT) AS faturamento_minimo,
            ISNULL(EC.qtd_ed, 0) AS qtd_editoras
        FROM FORNECEDORES_GERAL FG WITH (NOLOCK)
        INNER JOIN SelectedBranches B ON B.cod_empresa = FG.COD_EMPRESA AND B.cod_filial = FG.COD_FILIAL
        LEFT JOIN GRUPO_FORNECEDORES GF WITH (NOLOCK)
            ON GF.COD_EMPRESA = FG.COD_EMPRESA AND GF.COD_FILIAL = FG.COD_FILIAL AND GF.COD_GRP_FORNECEDOR = FG.COD_GRP_FORNECEDOR
        LEFT JOIN EdCount EC
            ON EC.COD_EMPRESA = FG.COD_EMPRESA AND EC.COD_FILIAL = FG.COD_FILIAL
           AND EC.COD_GRP_FORNECEDOR = FG.COD_GRP_FORNECEDOR AND EC.COD_FORNECEDOR = FG.COD_FORNECEDOR
        WHERE {' AND '.join(pre_parts)}
    )"""

    if clean_spec.group_by == "NONE":
        cte_final = """
    FinalSet AS (
        SELECT
            filial_nome, cod_fornecedor, razao_social, nome_fantasia, cnpj, grupo_fornecedor,
            email, prazo_pagamentos, prazo_entrega, faturamento_minimo,
            1 AS qtd_fornecedores, qtd_editoras
        FROM BaseRows
    )"""
        tie = "F.cod_fornecedor ASC"
    elif clean_spec.group_by == "GRUPO":
        cte_final = """
    FinalSet AS (
        SELECT
            N'Todas' AS filial_nome, 0 AS cod_fornecedor, N'' AS razao_social, N'' AS nome_fantasia, N'' AS cnpj,
            grupo_fornecedor, N'' AS email, N'' AS prazo_pagamentos,
            ROUND(AVG(CAST(NULLIF(prazo_entrega, 0) AS FLOAT)), 0) AS prazo_entrega,
            ROUND(AVG(NULLIF(faturamento_minimo, 0)), 2) AS faturamento_minimo,
            COUNT(*) AS qtd_fornecedores, SUM(qtd_editoras) AS qtd_editoras
        FROM BaseRows GROUP BY grupo_fornecedor
    )"""
        tie = "F.grupo_fornecedor ASC"
    else:
        cte_final = """
    FinalSet AS (
        SELECT
            filial_nome, 0 AS cod_fornecedor, N'' AS razao_social, N'' AS nome_fantasia, N'' AS cnpj,
            N'' AS grupo_fornecedor, N'' AS email, N'' AS prazo_pagamentos,
            ROUND(AVG(CAST(NULLIF(prazo_entrega, 0) AS FLOAT)), 0) AS prazo_entrega,
            ROUND(AVG(NULLIF(faturamento_minimo, 0)), 2) AS faturamento_minimo,
            COUNT(*) AS qtd_fornecedores, SUM(qtd_editoras) AS qtd_editoras
        FROM BaseRows GROUP BY branch_id, filial_nome
    )"""
        tie = "F.filial_nome ASC"

    cte_header = f";WITH {cte_branches},{cte_base},{cte_final}"
    post_where_sql = " AND ".join(post_parts)
    summary_sql = f"""{cte_header}
    SELECT
        COUNT(*) AS total_rows,
        SUM(CASE WHEN LEN(RTRIM(LTRIM(ISNULL(F.cnpj, '')))) >= 11 THEN 1 ELSE 0 END) AS total_skus,
        SUM(ISNULL(F.qtd_editoras, 0)) AS metric_1,
        ISNULL(ROUND(AVG(CAST(NULLIF(F.prazo_entrega, 0) AS FLOAT)), 0), 0) AS metric_2,
        ISNULL(ROUND(AVG(NULLIF(F.faturamento_minimo, 0)), 2), 0) AS metric_3,
        COUNT(DISTINCT NULLIF(F.grupo_fornecedor, '')) AS metric_4
    FROM FinalSet F WHERE {post_where_sql}
    """
    data_sql, pag_mode = _finalize_paginated_query(
        cte_header, clean_spec, post_where_sql, tie, legacy_pagination, page, page_size, for_export, export_limit
    )
    return {
        "spec": clean_spec,
        "summary_sql": summary_sql,
        "data_sql": data_sql,
        "params": tuple(pre_params + post_params),
        "tables_used": ["FORNECEDORES_GERAL (NOLOCK)", "GRUPO_FORNECEDORES (NOLOCK)", "EDITORAS_FORNEC (NOLOCK)"],
        "pagination_mode": pag_mode,
        "uses_local_stock": False,
    }


# ── 4. COMPILADOR: clientes_cnpj ─────────────────────────────────────────────
def _compile_clientes_cnpj(
    clean_spec: ReportSpec,
    target_branches: List[Dict[str, Any]],
    legacy_pagination: bool,
    page: int,
    page_size: int,
    for_export: bool,
    export_limit: Optional[int],
) -> Dict[str, Any]:
    ds_fields = get_dataset_meta("clientes_cnpj")["fields"]
    cte_branches, _, _ = _build_branches_cte(target_branches, include_locals=False)

    if clean_spec.group_by == "FILIAIS_EMPRESA":
        cte_header = f""";WITH {cte_branches},
    FinalSet AS (
        SELECT
            B.filial_nome,
            0 AS cod_cli,
            B.filial_nome AS razao_social,
            B.filial_nome AS nome_fantasia,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(FG.CNPJ, ''), B.filial_cnpj))) AS NVARCHAR(40)) AS documento,
            N'PJ' AS tipo_pessoa,
            N'ATIVA' AS situacao,
            N'' AS email, N'' AS cidade, N'' AS uf, N'' AS cep,
            1 AS qtd_cadastros, 1 AS qtd_pj, 0 AS qtd_pf
        FROM SelectedBranches B
        LEFT JOIN FILIAL_GERAL FG WITH (NOLOCK)
            ON FG.COD_EMPRESA = B.cod_empresa AND FG.COD_FILIAL = B.cod_filial
    )"""
        summary_sql = f"""{cte_header}
        SELECT COUNT(*) AS total_rows, COUNT(*) AS total_skus, COUNT(*) AS metric_1, 0 AS metric_2, 0 AS metric_3, 0 AS metric_4
        FROM FinalSet F
        """
        data_sql, pag_mode = _finalize_paginated_query(
            cte_header, clean_spec, "1 = 1", "F.filial_nome ASC", legacy_pagination, page, page_size, for_export, export_limit
        )
        return {
            "spec": clean_spec,
            "summary_sql": summary_sql,
            "data_sql": data_sql,
            "params": (),
            "tables_used": ["FILIAL_GERAL (NOLOCK)"],
            "pagination_mode": pag_mode,
            "uses_local_stock": False,
        }

    # Lista de clientes Horus (CLIENTES + ENDERECOS_CLIENTE + TABELA_UF + LOCALIDADES)
    post_map = {
        "cod_cli": "F.cod_cli",
        "razao_social": "F.razao_social",
        "nome_fantasia": "F.nome_fantasia",
        "documento": "F.documento",
        "tipo_pessoa": "F.tipo_pessoa",
        "situacao": "F.situacao",
        "email": "F.email",
        "cidade": "F.cidade",
        "uf": "F.uf",
        "cep": "F.cep",
    }
    post_parts, post_params = ["1 = 1"], []
    for f in clean_spec.filters:
        c, p = _compile_filter_clause(f, post_map, ds_fields)
        if c:
            post_parts.append(c)
            post_params.extend(p)

    cte_base = """
    BaseRows AS (
        SELECT
            N'' AS filial_nome,
            C.COD_CLI AS cod_cli,
            CAST(RTRIM(LTRIM(ISNULL(C.NOM_CLI, ''))) AS NVARCHAR(255)) AS razao_social,
            CAST(RTRIM(LTRIM(ISNULL(C.NOM_REDUZIDO, ''))) AS NVARCHAR(255)) AS nome_fantasia,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(C.CNPJ, ''), ISNULL(C.CPF, '')))) AS NVARCHAR(40)) AS documento,
            CASE WHEN LEN(REPLACE(REPLACE(REPLACE(RTRIM(LTRIM(ISNULL(C.CNPJ, ''))), '.', ''), '/', ''), '-', '')) >= 14 THEN N'PJ' ELSE N'PF' END AS tipo_pessoa,
            CASE WHEN UPPER(ISNULL(C.STA_ATIVO, 'S')) = 'S' THEN N'ATIVO' ELSE N'INATIVO' END AS situacao,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(C.EMAIL, ''), ISNULL(C.EMAILB2B, '')))) AS NVARCHAR(255)) AS email,
            CAST(RTRIM(LTRIM(ISNULL(LOC.NOM_LOCAL, ''))) AS NVARCHAR(150)) AS cidade,
            CAST(RTRIM(LTRIM(ISNULL(UF.SIGLA_UF, ''))) AS NVARCHAR(10)) AS uf,
            CAST(RTRIM(LTRIM(ISNULL(E.CEP, ''))) AS NVARCHAR(20)) AS cep
        FROM CLIENTES C WITH (NOLOCK)
        OUTER APPLY (
            SELECT TOP 1 CEP, COD_UF, COD_MUNICIPIO
            FROM ENDERECOS_CLIENTE EC WITH (NOLOCK)
            WHERE EC.COD_CLI = C.COD_CLI
            ORDER BY CASE WHEN EC.STA_DEFAULT = 'S' THEN 0 ELSE 1 END, EC.COD_TPO_END ASC, EC.COD_END ASC
        ) E
        LEFT JOIN TABELA_UF UF WITH (NOLOCK) ON UF.COD_UF = E.COD_UF
        OUTER APPLY (
            SELECT TOP 1 NOM_LOCAL
            FROM LOCALIDADES L WITH (NOLOCK)
            WHERE L.COD_UF = E.COD_UF AND L.COD_LOCAL = E.COD_MUNICIPIO
        ) LOC
    )"""

    if clean_spec.group_by == "UF":
        cte_final = """
    FinalSet AS (
        SELECT
            N'' AS filial_nome, 0 AS cod_cli, N'' AS razao_social, N'' AS nome_fantasia, N'' AS documento,
            N'' AS tipo_pessoa, N'' AS situacao, N'' AS email, N'' AS cidade,
            CASE WHEN RTRIM(LTRIM(ISNULL(uf, ''))) = '' THEN N'(SEM UF)' ELSE uf END AS uf,
            N'' AS cep,
            COUNT(*) AS qtd_cadastros,
            SUM(CASE WHEN tipo_pessoa = N'PJ' THEN 1 ELSE 0 END) AS qtd_pj,
            SUM(CASE WHEN tipo_pessoa = N'PF' THEN 1 ELSE 0 END) AS qtd_pf
        FROM BaseRows
        GROUP BY CASE WHEN RTRIM(LTRIM(ISNULL(uf, ''))) = '' THEN N'(SEM UF)' ELSE uf END
    )"""
        tie = "F.uf ASC"
        post_parts = [p for p in post_parts if "F.uf" in p or p == "1 = 1"]
        post_params = [param for f, param in zip(clean_spec.filters, post_params) if f.field == "uf"]
    else:
        cte_final = """
    FinalSet AS (
        SELECT
            filial_nome, cod_cli, razao_social, nome_fantasia, documento, tipo_pessoa,
            situacao, email, cidade, uf, cep,
            1 AS qtd_cadastros,
            CASE WHEN tipo_pessoa = N'PJ' THEN 1 ELSE 0 END AS qtd_pj,
            CASE WHEN tipo_pessoa = N'PF' THEN 1 ELSE 0 END AS qtd_pf
        FROM BaseRows
    )"""
        tie = "F.cod_cli ASC"

    cte_header = f";WITH {cte_base},{cte_final}"
    post_where_sql = " AND ".join(post_parts)
    summary_sql = f"""{cte_header}
    SELECT
        COUNT(*) AS total_rows,
        SUM(CASE WHEN F.situacao = N'ATIVO' OR F.qtd_cadastros > 1 THEN F.qtd_cadastros ELSE 0 END) AS total_skus,
        SUM(ISNULL(F.qtd_pj, 0)) AS metric_1,
        SUM(ISNULL(F.qtd_pf, 0)) AS metric_2,
        COUNT(DISTINCT NULLIF(F.uf, '')) AS metric_3,
        SUM(CASE WHEN LEN(RTRIM(LTRIM(ISNULL(F.email, '')))) > 3 THEN 1 ELSE 0 END) AS metric_4
    FROM FinalSet F WHERE {post_where_sql}
    """
    data_sql, pag_mode = _finalize_paginated_query(
        cte_header, clean_spec, post_where_sql, tie, legacy_pagination, page, page_size, for_export, export_limit
    )
    return {
        "spec": clean_spec,
        "summary_sql": summary_sql,
        "data_sql": data_sql,
        "params": tuple(post_params),
        "tables_used": ["CLIENTES (NOLOCK)", "ENDERECOS_CLIENTE (NOLOCK)", "TABELA_UF (NOLOCK)", "LOCALIDADES (NOLOCK)"],
        "pagination_mode": pag_mode,
        "uses_local_stock": False,
    }


# ── 5. COMPILADOR: financeiro_receber (Contas a Receber — Clientes) ──────────
def _compile_financeiro_receber(
    clean_spec: ReportSpec,
    target_branches: List[Dict[str, Any]],
    legacy_pagination: bool,
    page: int,
    page_size: int,
    for_export: bool,
    export_limit: Optional[int],
) -> Dict[str, Any]:
    ds_fields = get_dataset_meta("financeiro_receber")["fields"]
    cte_branches, _, _ = _build_branches_cte(target_branches, include_locals=False)

    pre_parts, pre_params = ["ISNULL(LR.STA_LANCTO_CRECEBER, '') NOT IN ('C', 'CA', 'CAN')"], []
    if clean_spec.date_from:
        pre_parts.append("LR.DAT_VENC_CRECEBER >= CONVERT(DATETIME, %s, 120)")
        pre_params.append(f"{clean_spec.date_from} 00:00:00")
    if clean_spec.date_to:
        pre_parts.append("LR.DAT_VENC_CRECEBER <= CONVERT(DATETIME, %s, 120)")
        pre_params.append(f"{clean_spec.date_to} 23:59:59")

    origem_cr_expr = (
        "CAST(CASE WHEN ISNULL(LR.COD_NF, 0) > 0 OR ISNULL(LR.COD_PED_VENDA, 0) > 0 "
        "THEN N'VENDA (NF)' ELSE N'LANÇAMENTO MANUAL' END AS NVARCHAR(40))"
    )
    forma_cr_expr = "CAST(RTRIM(LTRIM(ISNULL(NULLIF(FP.NOM_FORMA, ''), N'(SEM FORMA)'))) AS NVARCHAR(160))"

    pre_map = {
        "nro_lancamento": "LR.NRO_LANCTO_CRECEBER",
        "cod_pedido": "ISNULL(LR.COD_PED_VENDA, 0)",
        "origem_lancamento": origem_cr_expr,
        "forma_pagto_nome": forma_cr_expr,
        "cod_cli": "ISNULL(LR.COD_CLI, 0)",
        "cliente_nome": "CAST(RTRIM(LTRIM(ISNULL(C.NOM_CLI, ''))) AS NVARCHAR(255))",
        "cliente_documento": "CAST(RTRIM(LTRIM(ISNULL(NULLIF(C.CNPJ, ''), ISNULL(C.CPF, '')))) AS NVARCHAR(40))",
    }
    post_fields = {"nro_nf", "dias_atraso", "valor_original", "valor_liquido", "valor_pago", "valor_vencido", "saldo_aberto"}
    post_map = {k: f"F.{k}" for k in post_fields}
    post_parts, post_params = ["1 = 1"], []

    for f in clean_spec.filters:
        if f.field == "status_titulo":
            st = str(f.value or "").strip().upper()
            if st == "ABERTO":
                pre_parts.append("LR.STA_LANCTO_CRECEBER = 'AB'")
            elif st == "VENCIDO":
                pre_parts.append("LR.STA_LANCTO_CRECEBER = 'AB' AND LR.DAT_VENC_CRECEBER < CAST(GETDATE() AS DATE)")
            elif st == "PAGO":
                pre_parts.append("LR.STA_LANCTO_CRECEBER = 'PG'")
        elif f.field in pre_map:
            c, p = _compile_filter_clause(f, pre_map, ds_fields)
            if c:
                pre_parts.append(c)
                pre_params.extend(p)
        elif f.field in post_map:
            c, p = _compile_filter_clause(f, post_map, ds_fields)
            if c:
                post_parts.append(c)
                post_params.extend(p)

    cte_base = f"""
    BaseRows AS (
        SELECT
            B.branch_id,
            B.filial_nome,
            LR.NRO_LANCTO_CRECEBER AS nro_lancamento,
            ISNULL(LR.COD_PED_VENDA, 0) AS cod_pedido,
            CAST(RTRIM(LTRIM(ISNULL(CAST(NF.NRO_NOTA_FISCAL AS VARCHAR(40)), ISNULL(CAST(LR.COD_NF AS VARCHAR(40)), '')))) AS NVARCHAR(40)) AS nro_nf,
            {origem_cr_expr} AS origem_lancamento,
            {forma_cr_expr} AS forma_pagto_nome,
            ISNULL(LR.COD_CLI, 0) AS cod_cli,
            CAST(RTRIM(LTRIM(ISNULL(C.NOM_CLI, N'(CLIENTE NÃO IDENTIFICADO)'))) AS NVARCHAR(255)) AS cliente_nome,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(C.CNPJ, ''), ISNULL(C.CPF, '')))) AS NVARCHAR(40)) AS cliente_documento,
            CASE
                WHEN LR.STA_LANCTO_CRECEBER = 'PG' THEN N'PAGO'
                WHEN LR.STA_LANCTO_CRECEBER = 'AB' AND LR.DAT_VENC_CRECEBER < CAST(GETDATE() AS DATE) THEN N'VENCIDO'
                WHEN LR.STA_LANCTO_CRECEBER = 'AB' THEN N'ABERTO'
                ELSE CAST(ISNULL(LR.STA_LANCTO_CRECEBER, '') AS NVARCHAR(20))
            END AS status_titulo,
            CAST(LR.DAT_VENC_CRECEBER AS DATE) AS data_vencimento,
            CAST(LR.DAT_PAGTO_CRECEBER AS DATE) AS data_pagamento,
            CASE
                WHEN LR.STA_LANCTO_CRECEBER = 'AB' AND LR.DAT_VENC_CRECEBER < CAST(GETDATE() AS DATE)
                    THEN DATEDIFF(day, LR.DAT_VENC_CRECEBER, CAST(GETDATE() AS DATE))
                ELSE 0
            END AS dias_atraso,
            CASE WHEN LR.STA_LANCTO_CRECEBER = 'AB' AND LR.DAT_VENC_CRECEBER < CAST(GETDATE() AS DATE) THEN 1 ELSE 0 END AS is_vencido,
            CAST(ISNULL(LR.VLR_LANCTO_CRECEBER, 0) AS FLOAT) AS valor_original,
            CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) AS FLOAT) AS valor_liquido,
            CAST(ISNULL(LR.VLR_LANCTO_PAGO, 0) AS FLOAT) AS valor_pago,
            CASE
                WHEN LR.STA_LANCTO_CRECEBER = 'AB' THEN
                    CASE
                        WHEN ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) - ISNULL(LR.VLR_LANCTO_PAGO, 0) > 0
                            THEN CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) - ISNULL(LR.VLR_LANCTO_PAGO, 0) AS FLOAT)
                        ELSE CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) AS FLOAT)
                    END
                ELSE 0.0
            END AS saldo_aberto
        FROM LANCTOS_CRECEBER LR WITH (NOLOCK)
        INNER JOIN SelectedBranches B ON B.cod_empresa = LR.COD_EMPRESA AND B.cod_filial = LR.COD_FILIAL
        LEFT JOIN CLIENTES C WITH (NOLOCK) ON C.COD_CLI = LR.COD_CLI
        OUTER APPLY (
            SELECT TOP 1 LRA.COD_FORMA
            FROM LANCTOS_CRECEBERA LRA WITH (NOLOCK)
            WHERE LRA.COD_EMPRESA = LR.COD_EMPRESA
              AND LRA.COD_FILIAL = LR.COD_FILIAL
              AND LRA.COD_CLI = LR.COD_CLI
              AND LRA.NRO_LANCTO_CRECEBER = LR.NRO_LANCTO_CRECEBER
            ORDER BY LRA.COD_PARCELA ASC
        ) PA
        LEFT JOIN FORMA_PAGTO FP WITH (NOLOCK) ON FP.COD_FORMA = PA.COD_FORMA
        LEFT JOIN NF_MESTRE NF WITH (NOLOCK)
            ON NF.COD_EMPRESA = LR.COD_EMPRESA
           AND NF.COD_FILIAL = LR.COD_FILIAL
           AND NF.COD_CLI = LR.COD_CLI
           AND NF.COD_NF = LR.COD_NF
        WHERE {' AND '.join(pre_parts)}
    )"""

    if clean_spec.group_by == "NONE":
        cte_final = """
    FinalSet AS (
        SELECT
            filial_nome, nro_lancamento, nro_nf, cod_pedido, origem_lancamento, forma_pagto_nome,
            cod_cli, cliente_nome, cliente_documento,
            status_titulo, data_vencimento, data_pagamento, dias_atraso,
            1 AS qtd_titulos, is_vencido AS qtd_vencidos,
            ROUND(valor_original, 2) AS valor_original,
            ROUND(valor_liquido, 2) AS valor_liquido,
            ROUND(valor_pago, 2) AS valor_pago,
            ROUND(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END, 2) AS valor_vencido,
            ROUND(saldo_aberto, 2) AS saldo_aberto
        FROM BaseRows
    )"""
        tie = "F.nro_lancamento DESC"
    elif clean_spec.group_by == "CLIENTE":
        cte_final = """
    FinalSet AS (
        SELECT
            N'Todas' AS filial_nome, 0 AS nro_lancamento, N'' AS nro_nf, 0 AS cod_pedido,
            N'' AS origem_lancamento, N'' AS forma_pagto_nome,
            cod_cli, MAX(cliente_nome) AS cliente_nome, MAX(cliente_documento) AS cliente_documento,
            N'' AS status_titulo, NULL AS data_vencimento, NULL AS data_pagamento, MAX(dias_atraso) AS dias_atraso,
            COUNT(*) AS qtd_titulos, SUM(is_vencido) AS qtd_vencidos,
            ROUND(SUM(valor_original), 2) AS valor_original,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END), 2) AS valor_vencido,
            ROUND(SUM(saldo_aberto), 2) AS saldo_aberto
        FROM BaseRows GROUP BY cod_cli
    )"""
        tie = "F.cliente_nome ASC"
    elif clean_spec.group_by == "FORMA_PAGTO":
        cte_final = """
    FinalSet AS (
        SELECT
            N'Todas' AS filial_nome, 0 AS nro_lancamento, N'' AS nro_nf, 0 AS cod_pedido,
            N'' AS origem_lancamento, forma_pagto_nome,
            0 AS cod_cli, N'' AS cliente_nome, N'' AS cliente_documento,
            N'' AS status_titulo, NULL AS data_vencimento, NULL AS data_pagamento, MAX(dias_atraso) AS dias_atraso,
            COUNT(*) AS qtd_titulos, SUM(is_vencido) AS qtd_vencidos,
            ROUND(SUM(valor_original), 2) AS valor_original,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END), 2) AS valor_vencido,
            ROUND(SUM(saldo_aberto), 2) AS saldo_aberto
        FROM BaseRows GROUP BY forma_pagto_nome
    )"""
        tie = "F.forma_pagto_nome ASC"
    elif clean_spec.group_by == "ORIGEM":
        cte_final = """
    FinalSet AS (
        SELECT
            N'Todas' AS filial_nome, 0 AS nro_lancamento, N'' AS nro_nf, 0 AS cod_pedido,
            origem_lancamento, N'' AS forma_pagto_nome,
            0 AS cod_cli, N'' AS cliente_nome, N'' AS cliente_documento,
            N'' AS status_titulo, NULL AS data_vencimento, NULL AS data_pagamento, MAX(dias_atraso) AS dias_atraso,
            COUNT(*) AS qtd_titulos, SUM(is_vencido) AS qtd_vencidos,
            ROUND(SUM(valor_original), 2) AS valor_original,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END), 2) AS valor_vencido,
            ROUND(SUM(saldo_aberto), 2) AS saldo_aberto
        FROM BaseRows GROUP BY origem_lancamento
    )"""
        tie = "F.origem_lancamento ASC"
    else:
        cte_final = """
    FinalSet AS (
        SELECT
            filial_nome, 0 AS nro_lancamento, N'' AS nro_nf, 0 AS cod_pedido,
            N'' AS origem_lancamento, N'' AS forma_pagto_nome,
            0 AS cod_cli, N'' AS cliente_nome, N'' AS cliente_documento,
            N'' AS status_titulo, NULL AS data_vencimento, NULL AS data_pagamento, MAX(dias_atraso) AS dias_atraso,
            COUNT(*) AS qtd_titulos, SUM(is_vencido) AS qtd_vencidos,
            ROUND(SUM(valor_original), 2) AS valor_original,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END), 2) AS valor_vencido,
            ROUND(SUM(saldo_aberto), 2) AS saldo_aberto
        FROM BaseRows GROUP BY branch_id, filial_nome
    )"""
        tie = "F.filial_nome ASC"

    cte_header = f";WITH {cte_branches},{cte_base},{cte_final}"
    post_where_sql = " AND ".join(post_parts)
    summary_sql = f"""{cte_header}
    SELECT
        COUNT(*) AS total_rows,
        SUM(ISNULL(F.qtd_titulos, 0)) AS total_skus,
        SUM(ISNULL(F.qtd_vencidos, 0)) AS metric_1,
        ROUND(SUM(ISNULL(F.valor_vencido, 0)), 2) AS metric_2,
        ROUND(SUM(ISNULL(F.saldo_aberto, 0)), 2) AS metric_3,
        ROUND(SUM(ISNULL(F.valor_pago, 0)), 2) AS metric_4
    FROM FinalSet F WHERE {post_where_sql}
    """
    data_sql, pag_mode = _finalize_paginated_query(
        cte_header, clean_spec, post_where_sql, tie, legacy_pagination, page, page_size, for_export, export_limit
    )
    return {
        "spec": clean_spec,
        "summary_sql": summary_sql,
        "data_sql": data_sql,
        "params": tuple(pre_params + post_params),
        "tables_used": ["LANCTOS_CRECEBER (NOLOCK)", "LANCTOS_CRECEBERA (NOLOCK)", "FORMA_PAGTO (NOLOCK)", "CLIENTES (NOLOCK)", "NF_MESTRE (NOLOCK)"],
        "pagination_mode": pag_mode,
        "uses_local_stock": False,
    }


# ── 6. COMPILADOR: financeiro_pagar (Contas a Pagar + 4 Classificações Despesa) ─
def _compile_financeiro_pagar(
    clean_spec: ReportSpec,
    target_branches: List[Dict[str, Any]],
    legacy_pagination: bool,
    page: int,
    page_size: int,
    for_export: bool,
    export_limit: Optional[int],
) -> Dict[str, Any]:
    ds_fields = get_dataset_meta("financeiro_pagar")["fields"]
    cte_branches, _, _ = _build_branches_cte(target_branches, include_locals=False)

    pre_parts, pre_params = ["ISNULL(CP.STA_LANCTO_CPAGAR, '') NOT IN ('C', 'CA', 'CAN')"], []
    if clean_spec.date_from:
        pre_parts.append("CP.DAT_VENC_CPAGAR >= CONVERT(DATETIME, %s, 120)")
        pre_params.append(f"{clean_spec.date_from} 00:00:00")
    if clean_spec.date_to:
        pre_parts.append("CP.DAT_VENC_CPAGAR <= CONVERT(DATETIME, %s, 120)")
        pre_params.append(f"{clean_spec.date_to} 23:59:59")

    origem_cp_expr = (
        "CAST(CASE "
        "WHEN ISNULL(CP.NRO_LANCTO_PROJ, 0) > 0 THEN N'PROJEÇÃO' "
        "WHEN ISNULL(CP.COD_NF_ENTRADA, 0) > 0 OR ISNULL(CP.COD_NF, 0) > 0 THEN N'COMPRA (NF)' "
        "ELSE N'LANÇAMENTO MANUAL' END AS NVARCHAR(40))"
    )
    dep_expr = "CAST(RTRIM(LTRIM(ISNULL(NULLIF(DEP.NOM_DEPARTAMENTO, ''), N'(SEM DEPARTAMENTO)'))) AS NVARCHAR(200))"
    cc_expr = "CAST(RTRIM(LTRIM(ISNULL(NULLIF(CC.NOM_CENTRO_CUSTO, ''), N'(SEM CENTRO DE CUSTO)'))) AS NVARCHAR(200))"
    gdesp_expr = "CAST(RTRIM(LTRIM(ISNULL(NULLIF(DGG.NOM_GRUP_DESP, ''), N'(SEM GRUPO DE DESPESA)'))) AS NVARCHAR(200))"
    desp_expr = "CAST(RTRIM(LTRIM(ISNULL(NULLIF(DG.NOM_DESPESA, ''), N'(SEM DESPESA)'))) AS NVARCHAR(200))"
    fp_expr = "CAST(RTRIM(LTRIM(ISNULL(NULLIF(FP.NOM_FORMA, ''), N'(SEM FORMA)'))) AS NVARCHAR(160))"

    pre_map = {
        "nro_lancamento": "CP.NRO_LANCTO_CPAGAR",
        "nro_duplicata": "CAST(RTRIM(LTRIM(ISNULL(CP.NRO_DUPLICATA, ''))) AS NVARCHAR(60))",
        "origem_lancamento": origem_cp_expr,
        "cod_fornecedor": "ISNULL(CP.COD_FORNECEDOR, 0)",
        "fornecedor_nome": "CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FORNECEDOR, ''))) AS NVARCHAR(255))",
        "fornecedor_cnpj": "CAST(RTRIM(LTRIM(ISNULL(NULLIF(FG.CNPF_CNPJ, ''), ISNULL(FG.CPF, '')))) AS NVARCHAR(40))",
        "departamento_nome": dep_expr,
        "centro_custo_nome": cc_expr,
        "grupo_despesa_nome": gdesp_expr,
        "despesa_nome": desp_expr,
        "forma_pagto_nome": fp_expr,
        "observacao": "CAST(RTRIM(LTRIM(ISNULL(CP.OBS_CPAGAR, ''))) AS NVARCHAR(400))",
    }
    post_fields = {"dias_atraso", "valor_original", "valor_liquido", "valor_pago", "valor_vencido", "saldo_aberto"}
    post_map = {k: f"F.{k}" for k in post_fields}
    post_parts, post_params = ["1 = 1"], []

    for f in clean_spec.filters:
        if f.field == "status_titulo":
            st = str(f.value or "").strip().upper()
            if st == "ABERTO":
                pre_parts.append("CP.STA_LANCTO_CPAGAR = 'AB'")
            elif st == "VENCIDO":
                pre_parts.append("CP.STA_LANCTO_CPAGAR = 'AB' AND CP.DAT_VENC_CPAGAR < CAST(GETDATE() AS DATE)")
            elif st == "PAGO":
                pre_parts.append("CP.STA_LANCTO_CPAGAR = 'PG'")
        elif f.field in pre_map:
            c, p = _compile_filter_clause(f, pre_map, ds_fields)
            if c:
                pre_parts.append(c)
                pre_params.extend(p)
        elif f.field in post_map:
            c, p = _compile_filter_clause(f, post_map, ds_fields)
            if c:
                post_parts.append(c)
                post_params.extend(p)

    cte_base = f"""
    BaseRows AS (
        SELECT
            B.branch_id,
            B.filial_nome,
            CP.NRO_LANCTO_CPAGAR AS nro_lancamento,
            CAST(RTRIM(LTRIM(ISNULL(CP.NRO_DUPLICATA, ''))) AS NVARCHAR(60)) AS nro_duplicata,
            {origem_cp_expr} AS origem_lancamento,
            ISNULL(CP.COD_FORNECEDOR, 0) AS cod_fornecedor,
            CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FORNECEDOR, N'(FORNECEDOR NÃO IDENTIFICADO)'))) AS NVARCHAR(255)) AS fornecedor_nome,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(FG.CNPF_CNPJ, ''), ISNULL(FG.CPF, '')))) AS NVARCHAR(40)) AS fornecedor_cnpj,
            {dep_expr} AS departamento_nome,
            {cc_expr} AS centro_custo_nome,
            {gdesp_expr} AS grupo_despesa_nome,
            {desp_expr} AS despesa_nome,
            {fp_expr} AS forma_pagto_nome,
            CAST(RTRIM(LTRIM(ISNULL(CP.OBS_CPAGAR, ''))) AS NVARCHAR(400)) AS observacao,
            CASE
                WHEN CP.STA_LANCTO_CPAGAR = 'PG' THEN N'PAGO'
                WHEN CP.STA_LANCTO_CPAGAR = 'AB' AND CP.DAT_VENC_CPAGAR < CAST(GETDATE() AS DATE) THEN N'VENCIDO'
                WHEN CP.STA_LANCTO_CPAGAR = 'AB' THEN N'ABERTO'
                ELSE CAST(ISNULL(CP.STA_LANCTO_CPAGAR, '') AS NVARCHAR(20))
            END AS status_titulo,
            CAST(CP.DAT_EMISS_CPAGAR AS DATE) AS data_emissao,
            CAST(CP.DAT_VENC_CPAGAR AS DATE) AS data_vencimento,
            CAST(CP.DAT_PAGTO_CPAGAR AS DATE) AS data_pagamento,
            CASE
                WHEN CP.STA_LANCTO_CPAGAR = 'AB' AND CP.DAT_VENC_CPAGAR < CAST(GETDATE() AS DATE)
                    THEN DATEDIFF(day, CP.DAT_VENC_CPAGAR, CAST(GETDATE() AS DATE))
                ELSE 0
            END AS dias_atraso,
            CASE WHEN CP.STA_LANCTO_CPAGAR = 'AB' AND CP.DAT_VENC_CPAGAR < CAST(GETDATE() AS DATE) THEN 1 ELSE 0 END AS is_vencido,
            CAST(ISNULL(CP.VLR_LANCTO_CPAGAR, 0) AS FLOAT) AS valor_original,
            CAST(ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) AS FLOAT) AS valor_liquido,
            CAST(ISNULL(CP.VLR_LANCTO_PAGO, 0) AS FLOAT) AS valor_pago,
            CASE
                WHEN CP.STA_LANCTO_CPAGAR = 'AB' THEN
                    CASE
                        WHEN ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(CP.VLR_LANCTO_PAGO, 0) > 0
                            THEN CAST(ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(CP.VLR_LANCTO_PAGO, 0) AS FLOAT)
                        ELSE CAST(ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) AS FLOAT)
                    END
                ELSE 0.0
            END AS saldo_aberto
        FROM LANCTOS_CPAGAR_GERAL CP WITH (NOLOCK)
        INNER JOIN SelectedBranches B ON B.cod_empresa = CP.COD_EMPRESA AND B.cod_filial = CP.COD_FILIAL
        LEFT JOIN FORNECEDORES_GERAL FG WITH (NOLOCK)
            ON FG.COD_EMPRESA = CP.COD_EMPRESA
           AND FG.COD_FILIAL = CP.COD_FILIAL
           AND FG.COD_GRP_FORNECEDOR = CP.COD_GRP_FORNECEDOR
           AND FG.COD_FORNECEDOR = CP.COD_FORNECEDOR
        LEFT JOIN DEPARTAMENTOS_GERAL DEP WITH (NOLOCK)
            ON DEP.COD_EMPRESA = CP.COD_EMPRESA
           AND DEP.COD_FILIAL = CP.COD_FILIAL
           AND DEP.COD_DEPARTAMENTO = CP.COD_DEPARTAMENTO
        LEFT JOIN CENTRO_CUSTOS_GERAL CC WITH (NOLOCK)
            ON CC.COD_EMPRESA = CP.COD_EMPRESA
           AND CC.COD_FILIAL = CP.COD_FILIAL
           AND CC.COD_DEPARTAMENTO = CP.COD_DEPARTAMENTO
           AND CC.COD_CENTRO_CUSTO = CP.COD_CENTRO_CUSTO
        LEFT JOIN DESPESAGRP_GERAL DGG WITH (NOLOCK) ON DGG.COD_GRUP_DESP = CP.COD_GRUP_DESP
        LEFT JOIN DESPESAS_GERAL DG WITH (NOLOCK) ON DG.COD_DESPESA = CP.COD_DESPESA
        LEFT JOIN FORMA_PAGTO FP WITH (NOLOCK) ON FP.COD_FORMA = CP.COD_FORMA
        WHERE {' AND '.join(pre_parts)}
    )"""

    if clean_spec.group_by == "NONE":
        cte_final = """
    FinalSet AS (
        SELECT
            filial_nome, nro_lancamento, nro_duplicata, origem_lancamento, cod_fornecedor, fornecedor_nome, fornecedor_cnpj,
            departamento_nome, centro_custo_nome, grupo_despesa_nome, despesa_nome, forma_pagto_nome,
            observacao, status_titulo, data_emissao, data_vencimento, data_pagamento, dias_atraso,
            1 AS qtd_titulos, is_vencido AS qtd_vencidos,
            ROUND(valor_original, 2) AS valor_original,
            ROUND(valor_liquido, 2) AS valor_liquido,
            ROUND(valor_pago, 2) AS valor_pago,
            ROUND(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END, 2) AS valor_vencido,
            ROUND(saldo_aberto, 2) AS saldo_aberto
        FROM BaseRows
    )"""
        tie = "F.nro_lancamento DESC"
    elif clean_spec.group_by == "FORNECEDOR":
        cte_final = """
    FinalSet AS (
        SELECT
            N'Todas' AS filial_nome, 0 AS nro_lancamento, N'' AS nro_duplicata, N'' AS origem_lancamento,
            cod_fornecedor, MAX(fornecedor_nome) AS fornecedor_nome, MAX(fornecedor_cnpj) AS fornecedor_cnpj,
            N'' AS departamento_nome, N'' AS centro_custo_nome, N'' AS grupo_despesa_nome, N'' AS despesa_nome, N'' AS forma_pagto_nome,
            N'' AS observacao, N'' AS status_titulo,
            NULL AS data_emissao, NULL AS data_vencimento, NULL AS data_pagamento, MAX(dias_atraso) AS dias_atraso,
            COUNT(*) AS qtd_titulos, SUM(is_vencido) AS qtd_vencidos,
            ROUND(SUM(valor_original), 2) AS valor_original,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END), 2) AS valor_vencido,
            ROUND(SUM(saldo_aberto), 2) AS saldo_aberto
        FROM BaseRows GROUP BY cod_fornecedor
    )"""
        tie = "F.fornecedor_nome ASC"
    elif clean_spec.group_by == "DEPARTAMENTO":
        cte_final = """
    FinalSet AS (
        SELECT
            N'Todas' AS filial_nome, 0 AS nro_lancamento, N'' AS nro_duplicata, N'' AS origem_lancamento,
            0 AS cod_fornecedor, N'' AS fornecedor_nome, N'' AS fornecedor_cnpj,
            departamento_nome, N'' AS centro_custo_nome, N'' AS grupo_despesa_nome, N'' AS despesa_nome, N'' AS forma_pagto_nome,
            N'' AS observacao, N'' AS status_titulo,
            NULL AS data_emissao, NULL AS data_vencimento, NULL AS data_pagamento, MAX(dias_atraso) AS dias_atraso,
            COUNT(*) AS qtd_titulos, SUM(is_vencido) AS qtd_vencidos,
            ROUND(SUM(valor_original), 2) AS valor_original,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END), 2) AS valor_vencido,
            ROUND(SUM(saldo_aberto), 2) AS saldo_aberto
        FROM BaseRows GROUP BY departamento_nome
    )"""
        tie = "F.departamento_nome ASC"
    elif clean_spec.group_by == "CENTRO_CUSTO":
        cte_final = """
    FinalSet AS (
        SELECT
            N'Todas' AS filial_nome, 0 AS nro_lancamento, N'' AS nro_duplicata, N'' AS origem_lancamento,
            0 AS cod_fornecedor, N'' AS fornecedor_nome, N'' AS fornecedor_cnpj,
            departamento_nome, centro_custo_nome, N'' AS grupo_despesa_nome, N'' AS despesa_nome, N'' AS forma_pagto_nome,
            N'' AS observacao, N'' AS status_titulo,
            NULL AS data_emissao, NULL AS data_vencimento, NULL AS data_pagamento, MAX(dias_atraso) AS dias_atraso,
            COUNT(*) AS qtd_titulos, SUM(is_vencido) AS qtd_vencidos,
            ROUND(SUM(valor_original), 2) AS valor_original,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END), 2) AS valor_vencido,
            ROUND(SUM(saldo_aberto), 2) AS saldo_aberto
        FROM BaseRows GROUP BY departamento_nome, centro_custo_nome
    )"""
        tie = "F.centro_custo_nome ASC"
    elif clean_spec.group_by == "GRUPO_DESPESA":
        cte_final = """
    FinalSet AS (
        SELECT
            N'Todas' AS filial_nome, 0 AS nro_lancamento, N'' AS nro_duplicata, N'' AS origem_lancamento,
            0 AS cod_fornecedor, N'' AS fornecedor_nome, N'' AS fornecedor_cnpj,
            N'' AS departamento_nome, N'' AS centro_custo_nome, grupo_despesa_nome, N'' AS despesa_nome, N'' AS forma_pagto_nome,
            N'' AS observacao, N'' AS status_titulo,
            NULL AS data_emissao, NULL AS data_vencimento, NULL AS data_pagamento, MAX(dias_atraso) AS dias_atraso,
            COUNT(*) AS qtd_titulos, SUM(is_vencido) AS qtd_vencidos,
            ROUND(SUM(valor_original), 2) AS valor_original,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END), 2) AS valor_vencido,
            ROUND(SUM(saldo_aberto), 2) AS saldo_aberto
        FROM BaseRows GROUP BY grupo_despesa_nome
    )"""
        tie = "F.grupo_despesa_nome ASC"
    elif clean_spec.group_by == "DESPESA":
        cte_final = """
    FinalSet AS (
        SELECT
            N'Todas' AS filial_nome, 0 AS nro_lancamento, N'' AS nro_duplicata, N'' AS origem_lancamento,
            0 AS cod_fornecedor, N'' AS fornecedor_nome, N'' AS fornecedor_cnpj,
            N'' AS departamento_nome, N'' AS centro_custo_nome, grupo_despesa_nome, despesa_nome, N'' AS forma_pagto_nome,
            N'' AS observacao, N'' AS status_titulo,
            NULL AS data_emissao, NULL AS data_vencimento, NULL AS data_pagamento, MAX(dias_atraso) AS dias_atraso,
            COUNT(*) AS qtd_titulos, SUM(is_vencido) AS qtd_vencidos,
            ROUND(SUM(valor_original), 2) AS valor_original,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END), 2) AS valor_vencido,
            ROUND(SUM(saldo_aberto), 2) AS saldo_aberto
        FROM BaseRows GROUP BY grupo_despesa_nome, despesa_nome
    )"""
        tie = "F.despesa_nome ASC"
    elif clean_spec.group_by == "ORIGEM":
        cte_final = """
    FinalSet AS (
        SELECT
            N'Todas' AS filial_nome, 0 AS nro_lancamento, N'' AS nro_duplicata, origem_lancamento,
            0 AS cod_fornecedor, N'' AS fornecedor_nome, N'' AS fornecedor_cnpj,
            N'' AS departamento_nome, N'' AS centro_custo_nome, N'' AS grupo_despesa_nome, N'' AS despesa_nome, N'' AS forma_pagto_nome,
            N'' AS observacao, N'' AS status_titulo,
            NULL AS data_emissao, NULL AS data_vencimento, NULL AS data_pagamento, MAX(dias_atraso) AS dias_atraso,
            COUNT(*) AS qtd_titulos, SUM(is_vencido) AS qtd_vencidos,
            ROUND(SUM(valor_original), 2) AS valor_original,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END), 2) AS valor_vencido,
            ROUND(SUM(saldo_aberto), 2) AS saldo_aberto
        FROM BaseRows GROUP BY origem_lancamento
    )"""
        tie = "F.origem_lancamento ASC"
    else:
        cte_final = """
    FinalSet AS (
        SELECT
            filial_nome, 0 AS nro_lancamento, N'' AS nro_duplicata, N'' AS origem_lancamento,
            0 AS cod_fornecedor, N'' AS fornecedor_nome, N'' AS fornecedor_cnpj,
            N'' AS departamento_nome, N'' AS centro_custo_nome, N'' AS grupo_despesa_nome, N'' AS despesa_nome, N'' AS forma_pagto_nome,
            N'' AS observacao, N'' AS status_titulo,
            NULL AS data_emissao, NULL AS data_vencimento, NULL AS data_pagamento, MAX(dias_atraso) AS dias_atraso,
            COUNT(*) AS qtd_titulos, SUM(is_vencido) AS qtd_vencidos,
            ROUND(SUM(valor_original), 2) AS valor_original,
            ROUND(SUM(valor_liquido), 2) AS valor_liquido,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(CASE WHEN is_vencido = 1 THEN saldo_aberto ELSE 0.0 END), 2) AS valor_vencido,
            ROUND(SUM(saldo_aberto), 2) AS saldo_aberto
        FROM BaseRows GROUP BY branch_id, filial_nome
    )"""
        tie = "F.filial_nome ASC"

    cte_header = f";WITH {cte_branches},{cte_base},{cte_final}"
    post_where_sql = " AND ".join(post_parts)
    summary_sql = f"""{cte_header}
    SELECT
        COUNT(*) AS total_rows,
        SUM(ISNULL(F.qtd_titulos, 0)) AS total_skus,
        SUM(ISNULL(F.qtd_vencidos, 0)) AS metric_1,
        ROUND(SUM(ISNULL(F.valor_vencido, 0)), 2) AS metric_2,
        ROUND(SUM(ISNULL(F.saldo_aberto, 0)), 2) AS metric_3,
        ROUND(SUM(ISNULL(F.valor_pago, 0)), 2) AS metric_4
    FROM FinalSet F WHERE {post_where_sql}
    """
    data_sql, pag_mode = _finalize_paginated_query(
        cte_header, clean_spec, post_where_sql, tie, legacy_pagination, page, page_size, for_export, export_limit
    )
    return {
        "spec": clean_spec,
        "summary_sql": summary_sql,
        "data_sql": data_sql,
        "params": tuple(pre_params + post_params),
        "tables_used": [
            "LANCTOS_CPAGAR_GERAL (NOLOCK)",
            "FORNECEDORES_GERAL (NOLOCK)",
            "DEPARTAMENTOS_GERAL (NOLOCK)",
            "CENTRO_CUSTOS_GERAL (NOLOCK)",
            "DESPESAGRP_GERAL (NOLOCK)",
            "DESPESAS_GERAL (NOLOCK)",
            "FORMA_PAGTO (NOLOCK)",
        ],
        "pagination_mode": pag_mode,
        "uses_local_stock": False,
    }


# ── 7. COMPILADOR: fluxo_caixa (Previsto & Realizado — Entradas + Saídas) ────
def _compile_fluxo_caixa(
    clean_spec: ReportSpec,
    target_branches: List[Dict[str, Any]],
    legacy_pagination: bool,
    page: int,
    page_size: int,
    for_export: bool,
    export_limit: Optional[int],
) -> Dict[str, Any]:
    ds_fields = get_dataset_meta("fluxo_caixa")["fields"]
    cte_branches, _, _ = _build_branches_cte(target_branches, include_locals=False)

    dt_from = f"{clean_spec.date_from} 00:00:00"
    dt_to = f"{clean_spec.date_to} 23:59:59"

    include_entradas = True
    include_saidas = True
    for f in clean_spec.filters:
        if f.field == "direcao" and f.operator == "eq":
            v = str(f.value or "").strip().upper()
            if v == "ENTRADA":
                include_saidas = False
            elif v in ("SAÍDA", "SAIDA"):
                include_entradas = False
        elif f.field == "origem_lancamento" and f.operator == "eq":
            v = str(f.value or "").strip().upper()
            if v == "VENDA (NF)":
                include_saidas = False
            elif v in ("COMPRA (NF)", "PROJEÇÃO", "PROJECAO"):
                include_entradas = False
    if not include_entradas and not include_saidas:
        include_entradas = True

    need_detail_joins = (
        clean_spec.group_by == "NONE"
        or any(f.field in ("parceiro_nome", "classificacao") for f in clean_spec.filters)
    )

    if need_detail_joins:
        cr_partner_expr = "CAST(RTRIM(LTRIM(ISNULL(C.NOM_CLI, N'(CLIENTE NÃO IDENTIFICADO)'))) AS NVARCHAR(255))"
        cr_class_expr = "CAST(RTRIM(LTRIM(ISNULL(NULLIF(FP.NOM_FORMA, ''), N'Recebimento de Cliente'))) AS NVARCHAR(200))"
        cr_extra_joins = """
        LEFT JOIN CLIENTES C WITH (NOLOCK) ON C.COD_CLI = LR.COD_CLI
        OUTER APPLY (
            SELECT TOP 1 LRA.COD_FORMA
            FROM LANCTOS_CRECEBERA LRA WITH (NOLOCK)
            WHERE LRA.COD_EMPRESA = LR.COD_EMPRESA
              AND LRA.COD_FILIAL = LR.COD_FILIAL
              AND LRA.COD_CLI = LR.COD_CLI
              AND LRA.NRO_LANCTO_CRECEBER = LR.NRO_LANCTO_CRECEBER
            ORDER BY LRA.COD_PARCELA ASC
        ) PA
        LEFT JOIN FORMA_PAGTO FP WITH (NOLOCK) ON FP.COD_FORMA = PA.COD_FORMA"""
        cp_partner_expr = "CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FORNECEDOR, N'(FORNECEDOR NÃO IDENTIFICADO)'))) AS NVARCHAR(255))"
        cp_class_expr = (
            "CAST(RTRIM(LTRIM(ISNULL(NULLIF(DGG.NOM_GRUP_DESP, ''), '') + "
            "CASE WHEN RTRIM(LTRIM(ISNULL(DG.NOM_DESPESA, ''))) <> '' "
            "THEN CASE WHEN RTRIM(LTRIM(ISNULL(DGG.NOM_GRUP_DESP, ''))) <> '' "
            "THEN N' / ' + RTRIM(LTRIM(DG.NOM_DESPESA)) ELSE RTRIM(LTRIM(DG.NOM_DESPESA)) END "
            "ELSE N'' END)) AS NVARCHAR(200))"
        )
        cp_extra_joins = """
        LEFT JOIN FORNECEDORES_GERAL FG WITH (NOLOCK)
            ON FG.COD_EMPRESA = CP.COD_EMPRESA
           AND FG.COD_FILIAL = CP.COD_FILIAL
           AND FG.COD_GRP_FORNECEDOR = CP.COD_GRP_FORNECEDOR
           AND FG.COD_FORNECEDOR = CP.COD_FORNECEDOR
        LEFT JOIN DESPESAGRP_GERAL DGG WITH (NOLOCK) ON DGG.COD_GRUP_DESP = CP.COD_GRUP_DESP
        LEFT JOIN DESPESAS_GERAL DG WITH (NOLOCK) ON DG.COD_DESPESA = CP.COD_DESPESA"""
    else:
        cr_partner_expr = "CAST(N'' AS NVARCHAR(255))"
        cr_class_expr = "CAST(N'' AS NVARCHAR(200))"
        cr_extra_joins = ""
        cp_partner_expr = "CAST(N'' AS NVARCHAR(255))"
        cp_class_expr = "CAST(N'' AS NVARCHAR(200))"
        cp_extra_joins = ""

    entradas_sql = f"""
        SELECT
            B.branch_id,
            B.filial_nome,
            CASE
                WHEN LR.STA_LANCTO_CRECEBER = 'PG' AND LR.DAT_PAGTO_CRECEBER IS NOT NULL
                    THEN CAST(LR.DAT_PAGTO_CRECEBER AS DATE)
                ELSE CAST(LR.DAT_VENC_CRECEBER AS DATE)
            END AS data_referencia,
            CONVERT(VARCHAR(7),
                CASE
                    WHEN LR.STA_LANCTO_CRECEBER = 'PG' AND LR.DAT_PAGTO_CRECEBER IS NOT NULL
                        THEN LR.DAT_PAGTO_CRECEBER
                    ELSE LR.DAT_VENC_CRECEBER
                END, 120) AS competencia,
            N'ENTRADA' AS direcao,
            CAST(CASE
                WHEN ISNULL(LR.COD_NF, 0) > 0 OR ISNULL(LR.COD_PED_VENDA, 0) > 0 THEN N'VENDA (NF)'
                ELSE N'LANÇAMENTO MANUAL'
            END AS NVARCHAR(40)) AS origem_lancamento,
            CASE
                WHEN LR.STA_LANCTO_CRECEBER = 'PG' THEN N'PAGO'
                WHEN LR.STA_LANCTO_CRECEBER = 'AB' AND LR.DAT_VENC_CRECEBER < CAST(GETDATE() AS DATE) THEN N'VENCIDO'
                WHEN LR.STA_LANCTO_CRECEBER = 'AB' THEN N'ABERTO'
                ELSE CAST(ISNULL(LR.STA_LANCTO_CRECEBER, '') AS NVARCHAR(20))
            END AS status_titulo,
            {cr_partner_expr} AS parceiro_nome,
            {cr_class_expr} AS classificacao,
            CAST(RTRIM(LTRIM(ISNULL(CAST(LR.COD_NF AS VARCHAR(30)), CAST(LR.NRO_LANCTO_CRECEBER AS VARCHAR(30))))) AS NVARCHAR(60)) AS nro_documento,
            CASE
                WHEN LR.STA_LANCTO_CRECEBER = 'AB' THEN
                    CASE
                        WHEN ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) - ISNULL(LR.VLR_LANCTO_PAGO, 0) > 0
                            THEN CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) - ISNULL(LR.VLR_LANCTO_PAGO, 0) AS FLOAT)
                        ELSE CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) AS FLOAT)
                    END
                ELSE 0.0
            END AS valor_a_receber,
            CASE
                WHEN LR.STA_LANCTO_CRECEBER = 'PG' THEN
                    CASE
                        WHEN ISNULL(LR.VLR_LANCTO_PAGO, 0) > 0 THEN CAST(LR.VLR_LANCTO_PAGO AS FLOAT)
                        ELSE CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) AS FLOAT)
                    END
                ELSE CAST(ISNULL(LR.VLR_LANCTO_PAGO, 0) AS FLOAT)
            END AS valor_recebido,
            CAST(0.0 AS FLOAT) AS valor_a_pagar,
            CAST(0.0 AS FLOAT) AS valor_pago
        FROM LANCTOS_CRECEBER LR WITH (NOLOCK)
        INNER JOIN SelectedBranches B ON B.cod_empresa = LR.COD_EMPRESA AND B.cod_filial = LR.COD_FILIAL{cr_extra_joins}
        WHERE ISNULL(LR.STA_LANCTO_CRECEBER, '') NOT IN ('C', 'CA', 'CAN')
          AND (
              (LR.STA_LANCTO_CRECEBER = 'PG' AND LR.DAT_PAGTO_CRECEBER IS NOT NULL
               AND LR.DAT_PAGTO_CRECEBER >= CONVERT(DATETIME, %s, 120)
               AND LR.DAT_PAGTO_CRECEBER <= CONVERT(DATETIME, %s, 120))
              OR
              ((LR.STA_LANCTO_CRECEBER <> 'PG' OR LR.DAT_PAGTO_CRECEBER IS NULL)
               AND LR.DAT_VENC_CRECEBER >= CONVERT(DATETIME, %s, 120)
               AND LR.DAT_VENC_CRECEBER <= CONVERT(DATETIME, %s, 120))
          )
    """

    saidas_sql = f"""
        SELECT
            B.branch_id,
            B.filial_nome,
            CASE
                WHEN CP.STA_LANCTO_CPAGAR = 'PG' AND CP.DAT_PAGTO_CPAGAR IS NOT NULL
                    THEN CAST(CP.DAT_PAGTO_CPAGAR AS DATE)
                ELSE CAST(CP.DAT_VENC_CPAGAR AS DATE)
            END AS data_referencia,
            CONVERT(VARCHAR(7),
                CASE
                    WHEN CP.STA_LANCTO_CPAGAR = 'PG' AND CP.DAT_PAGTO_CPAGAR IS NOT NULL
                        THEN CP.DAT_PAGTO_CPAGAR
                    ELSE CP.DAT_VENC_CPAGAR
                END, 120) AS competencia,
            N'SAÍDA' AS direcao,
            CAST(CASE
                WHEN ISNULL(CP.NRO_LANCTO_PROJ, 0) > 0 THEN N'PROJEÇÃO'
                WHEN ISNULL(CP.COD_NF_ENTRADA, 0) > 0 OR ISNULL(CP.COD_NF, 0) > 0 THEN N'COMPRA (NF)'
                ELSE N'LANÇAMENTO MANUAL'
            END AS NVARCHAR(40)) AS origem_lancamento,
            CASE
                WHEN CP.STA_LANCTO_CPAGAR = 'PG' THEN N'PAGO'
                WHEN CP.STA_LANCTO_CPAGAR = 'AB' AND CP.DAT_VENC_CPAGAR < CAST(GETDATE() AS DATE) THEN N'VENCIDO'
                WHEN CP.STA_LANCTO_CPAGAR = 'AB' THEN N'ABERTO'
                ELSE CAST(ISNULL(CP.STA_LANCTO_CPAGAR, '') AS NVARCHAR(20))
            END AS status_titulo,
            {cp_partner_expr} AS parceiro_nome,
            {cp_class_expr} AS classificacao,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(CP.NRO_DUPLICATA, ''), CAST(CP.NRO_LANCTO_CPAGAR AS VARCHAR(30))))) AS NVARCHAR(60)) AS nro_documento,
            CAST(0.0 AS FLOAT) AS valor_a_receber,
            CAST(0.0 AS FLOAT) AS valor_recebido,
            CASE
                WHEN CP.STA_LANCTO_CPAGAR = 'AB' THEN
                    CASE
                        WHEN ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(CP.VLR_LANCTO_PAGO, 0) > 0
                            THEN CAST(ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(CP.VLR_LANCTO_PAGO, 0) AS FLOAT)
                        ELSE CAST(ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) AS FLOAT)
                    END
                ELSE 0.0
            END AS valor_a_pagar,
            CASE
                WHEN CP.STA_LANCTO_CPAGAR = 'PG' THEN
                    CASE
                        WHEN ISNULL(CP.VLR_LANCTO_PAGO, 0) > 0 THEN CAST(CP.VLR_LANCTO_PAGO AS FLOAT)
                        ELSE CAST(ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) AS FLOAT)
                    END
                ELSE CAST(ISNULL(CP.VLR_LANCTO_PAGO, 0) AS FLOAT)
            END AS valor_pago
        FROM LANCTOS_CPAGAR_GERAL CP WITH (NOLOCK)
        INNER JOIN SelectedBranches B ON B.cod_empresa = CP.COD_EMPRESA AND B.cod_filial = CP.COD_FILIAL{cp_extra_joins}
        WHERE ISNULL(CP.STA_LANCTO_CPAGAR, '') NOT IN ('C', 'CA', 'CAN')
          AND (
              (CP.STA_LANCTO_CPAGAR = 'PG' AND CP.DAT_PAGTO_CPAGAR IS NOT NULL
               AND CP.DAT_PAGTO_CPAGAR >= CONVERT(DATETIME, %s, 120)
               AND CP.DAT_PAGTO_CPAGAR <= CONVERT(DATETIME, %s, 120))
              OR
              ((CP.STA_LANCTO_CPAGAR <> 'PG' OR CP.DAT_PAGTO_CPAGAR IS NULL)
               AND CP.DAT_VENC_CPAGAR >= CONVERT(DATETIME, %s, 120)
               AND CP.DAT_VENC_CPAGAR <= CONVERT(DATETIME, %s, 120))
          )
    """

    union_parts: List[str] = []
    pre_params: List[Any] = []
    tables_used: List[str] = []
    if include_entradas:
        union_parts.append(entradas_sql)
        pre_params.extend([dt_from, dt_to, dt_from, dt_to])
        tables_used.extend(["LANCTOS_CRECEBER (NOLOCK)", "LANCTOS_CRECEBERA (NOLOCK)", "FORMA_PAGTO (NOLOCK)", "CLIENTES (NOLOCK)"])
    if include_saidas:
        union_parts.append(saidas_sql)
        pre_params.extend([dt_from, dt_to, dt_from, dt_to])
        tables_used.extend(["LANCTOS_CPAGAR_GERAL (NOLOCK)", "FORNECEDORES_GERAL (NOLOCK)", "DESPESAGRP_GERAL (NOLOCK)", "DESPESAS_GERAL (NOLOCK)"])

    base_filter_fields = {"direcao", "origem_lancamento", "status_titulo", "parceiro_nome", "classificacao", "nro_documento"}
    base_col_map = {k: f"U.{k}" for k in base_filter_fields}
    post_filter_fields = {
        "valor_a_receber", "valor_recebido", "valor_a_pagar", "valor_pago",
        "total_entradas", "total_saidas", "saldo_previsto", "saldo_realizado", "saldo_liquido",
    }
    post_col_map = {k: f"F.{k}" for k in post_filter_fields}

    base_where_parts, base_where_params = ["1 = 1"], []
    post_parts, post_params = ["1 = 1"], []
    for f in clean_spec.filters:
        if f.field in base_col_map:
            c, p = _compile_filter_clause(f, base_col_map, ds_fields)
            if c:
                base_where_parts.append(c)
                base_where_params.extend(p)
        elif f.field in post_col_map:
            c, p = _compile_filter_clause(f, post_col_map, ds_fields)
            if c:
                post_parts.append(c)
                post_params.extend(p)

    cte_base = f"""
    RawCashflow AS (
        {"UNION ALL".join(union_parts)}
    ),
    BaseRows AS (
        SELECT U.*
        FROM RawCashflow U
        WHERE {' AND '.join(base_where_parts)}
    )"""

    if clean_spec.group_by == "DIARIO":
        cte_final = """
    FinalSet AS (
        SELECT
            data_referencia,
            MAX(competencia) AS competencia,
            N'Todas' AS filial_nome,
            N'' AS direcao, N'' AS origem_lancamento, N'' AS status_titulo,
            N'' AS parceiro_nome, N'' AS classificacao, N'' AS nro_documento,
            COUNT(*) AS qtd_titulos,
            ROUND(SUM(valor_a_receber), 2) AS valor_a_receber,
            ROUND(SUM(valor_recebido), 2) AS valor_recebido,
            ROUND(SUM(valor_a_pagar), 2) AS valor_a_pagar,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(valor_a_receber + valor_recebido), 2) AS total_entradas,
            ROUND(SUM(valor_a_pagar + valor_pago), 2) AS total_saidas,
            ROUND(SUM(valor_a_receber - valor_a_pagar), 2) AS saldo_previsto,
            ROUND(SUM(valor_recebido - valor_pago), 2) AS saldo_realizado,
            ROUND(SUM((valor_a_receber + valor_recebido) - (valor_a_pagar + valor_pago)), 2) AS saldo_liquido
        FROM BaseRows
        GROUP BY data_referencia
    )"""
        tie = "F.data_referencia ASC"
    elif clean_spec.group_by == "MENSAL":
        cte_final = """
    FinalSet AS (
        SELECT
            NULL AS data_referencia,
            competencia,
            N'Todas' AS filial_nome,
            N'' AS direcao, N'' AS origem_lancamento, N'' AS status_titulo,
            N'' AS parceiro_nome, N'' AS classificacao, N'' AS nro_documento,
            COUNT(*) AS qtd_titulos,
            ROUND(SUM(valor_a_receber), 2) AS valor_a_receber,
            ROUND(SUM(valor_recebido), 2) AS valor_recebido,
            ROUND(SUM(valor_a_pagar), 2) AS valor_a_pagar,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(valor_a_receber + valor_recebido), 2) AS total_entradas,
            ROUND(SUM(valor_a_pagar + valor_pago), 2) AS total_saidas,
            ROUND(SUM(valor_a_receber - valor_a_pagar), 2) AS saldo_previsto,
            ROUND(SUM(valor_recebido - valor_pago), 2) AS saldo_realizado,
            ROUND(SUM((valor_a_receber + valor_recebido) - (valor_a_pagar + valor_pago)), 2) AS saldo_liquido
        FROM BaseRows
        GROUP BY competencia
    )"""
        tie = "F.competencia ASC"
    elif clean_spec.group_by == "ORIGEM":
        cte_final = """
    FinalSet AS (
        SELECT
            NULL AS data_referencia,
            N'' AS competencia,
            N'Todas' AS filial_nome,
            N'' AS direcao, origem_lancamento, N'' AS status_titulo,
            N'' AS parceiro_nome, N'' AS classificacao, N'' AS nro_documento,
            COUNT(*) AS qtd_titulos,
            ROUND(SUM(valor_a_receber), 2) AS valor_a_receber,
            ROUND(SUM(valor_recebido), 2) AS valor_recebido,
            ROUND(SUM(valor_a_pagar), 2) AS valor_a_pagar,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(valor_a_receber + valor_recebido), 2) AS total_entradas,
            ROUND(SUM(valor_a_pagar + valor_pago), 2) AS total_saidas,
            ROUND(SUM(valor_a_receber - valor_a_pagar), 2) AS saldo_previsto,
            ROUND(SUM(valor_recebido - valor_pago), 2) AS saldo_realizado,
            ROUND(SUM((valor_a_receber + valor_recebido) - (valor_a_pagar + valor_pago)), 2) AS saldo_liquido
        FROM BaseRows
        GROUP BY origem_lancamento
    )"""
        tie = "F.origem_lancamento ASC"
    elif clean_spec.group_by == "FILIAL":
        cte_final = """
    FinalSet AS (
        SELECT
            NULL AS data_referencia,
            N'' AS competencia,
            filial_nome,
            N'' AS direcao, N'' AS origem_lancamento, N'' AS status_titulo,
            N'' AS parceiro_nome, N'' AS classificacao, N'' AS nro_documento,
            COUNT(*) AS qtd_titulos,
            ROUND(SUM(valor_a_receber), 2) AS valor_a_receber,
            ROUND(SUM(valor_recebido), 2) AS valor_recebido,
            ROUND(SUM(valor_a_pagar), 2) AS valor_a_pagar,
            ROUND(SUM(valor_pago), 2) AS valor_pago,
            ROUND(SUM(valor_a_receber + valor_recebido), 2) AS total_entradas,
            ROUND(SUM(valor_a_pagar + valor_pago), 2) AS total_saidas,
            ROUND(SUM(valor_a_receber - valor_a_pagar), 2) AS saldo_previsto,
            ROUND(SUM(valor_recebido - valor_pago), 2) AS saldo_realizado,
            ROUND(SUM((valor_a_receber + valor_recebido) - (valor_a_pagar + valor_pago)), 2) AS saldo_liquido
        FROM BaseRows
        GROUP BY branch_id, filial_nome
    )"""
        tie = "F.filial_nome ASC"
    else:  # NONE
        cte_final = """
    FinalSet AS (
        SELECT
            data_referencia, competencia, filial_nome, direcao, origem_lancamento, status_titulo,
            parceiro_nome, classificacao, nro_documento,
            1 AS qtd_titulos,
            ROUND(valor_a_receber, 2) AS valor_a_receber,
            ROUND(valor_recebido, 2) AS valor_recebido,
            ROUND(valor_a_pagar, 2) AS valor_a_pagar,
            ROUND(valor_pago, 2) AS valor_pago,
            ROUND(valor_a_receber + valor_recebido, 2) AS total_entradas,
            ROUND(valor_a_pagar + valor_pago, 2) AS total_saidas,
            ROUND(valor_a_receber - valor_a_pagar, 2) AS saldo_previsto,
            ROUND(valor_recebido - valor_pago, 2) AS saldo_realizado,
            ROUND((valor_a_receber + valor_recebido) - (valor_a_pagar + valor_pago), 2) AS saldo_liquido
        FROM BaseRows
    )"""
        tie = "F.data_referencia ASC"

    cte_header = f";WITH {cte_branches},{cte_base},{cte_final}"
    post_where_sql = " AND ".join(post_parts)
    summary_sql = f"""{cte_header}
    SELECT
        COUNT(*) AS total_rows,
        SUM(ISNULL(F.qtd_titulos, 0)) AS total_skus,
        ROUND(SUM(ISNULL(F.valor_a_receber, 0)), 2) AS metric_1,
        ROUND(SUM(ISNULL(F.valor_recebido, 0)), 2) AS metric_2,
        ROUND(SUM(ISNULL(F.valor_a_pagar, 0)), 2) AS metric_3,
        ROUND(SUM(ISNULL(F.valor_pago, 0)), 2) AS metric_4,
        ROUND(SUM(ISNULL(F.saldo_previsto, 0)), 2) AS saldo_previsto,
        ROUND(SUM(ISNULL(F.saldo_realizado, 0)), 2) AS saldo_realizado,
        ROUND(SUM(ISNULL(F.saldo_liquido, 0)), 2) AS saldo_geral
    FROM FinalSet F WHERE {post_where_sql}
    """
    data_sql, pag_mode = _finalize_paginated_query(
        cte_header, clean_spec, post_where_sql, tie, legacy_pagination, page, page_size, for_export, export_limit
    )
    return {
        "spec": clean_spec,
        "summary_sql": summary_sql,
        "data_sql": data_sql,
        "params": tuple(pre_params + base_where_params + post_params),
        "tables_used": list(dict.fromkeys(tables_used)),
        "pagination_mode": pag_mode,
        "uses_local_stock": False,
    }


# ── Dispatcher Principal ─────────────────────────────────────────────────────
def compile_report_sql(
    spec: ReportSpec,
    target_branches: List[Dict[str, Any]],
    legacy_pagination: bool,
    page: int = 1,
    page_size: int = 100,
    for_export: bool = False,
    export_limit: Optional[int] = MAX_EXPORT_XLSX_ROWS,
    sales_cfops_raw: Optional[str] = None,
) -> Dict[str, Any]:
    clean_spec = spec.sanitize()
    ds_id = clean_spec.dataset_id
    if ds_id == "estoque_produtos":
        return _compile_estoque(clean_spec, target_branches, legacy_pagination, page, page_size, for_export, export_limit)
    if ds_id == "vendas_faturamento":
        return _compile_vendas(clean_spec, target_branches, sales_cfops_raw, legacy_pagination, page, page_size, for_export, export_limit)
    if ds_id == "notas_fiscais":
        return _compile_notas_fiscais(clean_spec, target_branches, legacy_pagination, page, page_size, for_export, export_limit)
    if ds_id == "fornecedores_cadastro":
        return _compile_fornecedores(clean_spec, target_branches, legacy_pagination, page, page_size, for_export, export_limit)
    if ds_id == "clientes_cnpj":
        return _compile_clientes_cnpj(clean_spec, target_branches, legacy_pagination, page, page_size, for_export, export_limit)
    if ds_id == "financeiro_receber":
        return _compile_financeiro_receber(clean_spec, target_branches, legacy_pagination, page, page_size, for_export, export_limit)
    if ds_id == "financeiro_pagar":
        return _compile_financeiro_pagar(clean_spec, target_branches, legacy_pagination, page, page_size, for_export, export_limit)
    if ds_id == "fluxo_caixa":
        return _compile_fluxo_caixa(clean_spec, target_branches, legacy_pagination, page, page_size, for_export, export_limit)
    raise ValueError(f"Domínio de relatório desconhecido: {ds_id}")


def serialize_report_row(raw: Dict[str, Any], dataset_id: str, columns: List[str]) -> Dict[str, Any]:
    ds_fields = get_dataset_meta(dataset_id)["fields"]
    out: Dict[str, Any] = {}
    for col in columns:
        val = raw.get(col)
        ctype = ds_fields[col]["type"]
        if ctype == "integer":
            out[col] = int(round(float(val or 0)))
        elif ctype in ("currency", "percent", "decimal"):
            out[col] = round(float(val or 0.0), 2)
        elif ctype == "date":
            if isinstance(val, (datetime, date)):
                out[col] = val.strftime("%d/%m/%Y")
            elif val:
                s = str(val).strip()[:10]
                if len(s) == 10 and s[4] == "-" and s[7] == "-":
                    out[col] = f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
                else:
                    out[col] = s
            else:
                out[col] = ""
        elif val is None:
            out[col] = ""
        else:
            out[col] = str(val).strip()
    # Metadados internos para drill-down (ex.: clique em Nota Fiscal -> abrir itens & financeiro)
    for meta_key in ("_cod_nf", "_cod_empresa", "_cod_filial", "_tipo_nota"):
        if meta_key in raw and raw.get(meta_key) is not None:
            out[meta_key] = int(raw[meta_key]) if meta_key != "_tipo_nota" else str(raw[meta_key]).strip()
    return out
