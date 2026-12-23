"""
Testes unitários do módulo Relatórios Dinâmicos Horus Direct (V4 Multi-Domínio):
- Compilação T-SQL READ-ONLY + WITH (NOLOCK) para os 8 domínios homologados
- Suporte a horus_legacy_pagination=True (ROW_NUMBER) e False (OFFSET/FETCH)
- Exportação streaming: XLSX até 300.000 linhas e CSV integral sem limite TOP
- Detecção automática de domínio no parser local (Estoque, Vendas, Notas Fiscais, Fornecedores, Clientes/CNPJs, A Receber, A Pagar c/ 4 classificações e Fluxo de Caixa)
- Perguntas guiadas limpas para Seller (sem códigos técnicos de filial)
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(ROOT, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.horus_report_compilers import (
    MAX_EXPORT_XLSX_ROWS,
    compile_report_sql,
    serialize_report_row,
)
from app.core.horus_semantic_catalog import (
    DATASETS,
    ReportFilter,
    ReportSpec,
    _parse_local_report_intent,
    apply_quick_answer,
    build_next_guided_question,
    make_default_spec_for_dataset,
)

SAMPLE_BRANCHES = [
    {"id": 1, "nome": "Matriz SP", "cnpj": "11222333000144", "cod_empresa": 1, "cod_filial": 1, "locais": [1], "label": "Matriz SP"},
    {"id": 2, "nome": "Filial 02 RJ", "cnpj": "11222333000225", "cod_empresa": 1, "cod_filial": 2, "locais": [], "label": "Filial 02 RJ"},
]


def _assert_read_only_sql(sql: str):
    upper_sql = sql.upper()
    assert "WITH (NOLOCK)" in upper_sql
    for forbidden in ("DELETE ", "UPDATE ", "INSERT ", "DROP ", "ALTER ", "EXEC ", "TRUNCATE "):
        assert forbidden not in upper_sql, f"SQL proibida detectada: {forbidden}"


def test_all_six_datasets_compile_modern_legacy_and_exports():
    for ds_id, ds_meta in DATASETS.items():
        for mode_obj in ds_meta["group_modes"]:
            mode = mode_obj["id"]
            spec = make_default_spec_for_dataset(ds_id)
            spec.group_by = mode
            spec.columns = list(ds_meta["default_columns_by_group"][mode])
            spec = spec.sanitize()

            modern = compile_report_sql(spec, SAMPLE_BRANCHES, legacy_pagination=False, page=2, page_size=50)
            _assert_read_only_sql(modern["data_sql"])
            _assert_read_only_sql(modern["summary_sql"])
            assert "OFFSET 50 ROWS" in modern["data_sql"]
            # Simula formatação pytds (%s) para garantir zero '%' solto na SQL compilada
            if modern["params"]:
                _ = modern["data_sql"] % tuple(["'x'"] * len(modern["params"]))
                _ = modern["summary_sql"] % tuple(["'x'"] * len(modern["params"]))

            legacy = compile_report_sql(spec, SAMPLE_BRANCHES, legacy_pagination=True, page=2, page_size=50)
            _assert_read_only_sql(legacy["data_sql"])
            assert "ROW_NUMBER() OVER" in legacy["data_sql"]
            assert "OFFSET " not in legacy["data_sql"]

            exp_xlsx = compile_report_sql(
                spec, SAMPLE_BRANCHES, legacy_pagination=False, for_export=True, export_limit=MAX_EXPORT_XLSX_ROWS
            )
            assert f"SELECT TOP ({MAX_EXPORT_XLSX_ROWS})" in exp_xlsx["data_sql"]

            exp_csv = compile_report_sql(
                spec, SAMPLE_BRANCHES, legacy_pagination=False, for_export=True, export_limit=None
            )
            assert "SELECT TOP (" not in exp_csv["data_sql"]
            assert "OFFSET " not in exp_csv["data_sql"]


def test_local_intent_detection_all_domains():
    base = make_default_spec_for_dataset("estoque_produtos")

    # 1. Vendas
    s_v, _, _ = _parse_local_report_intent("quero um relatorio de vendas dos ultimos 30 dias por editora da filial 2", base, SAMPLE_BRANCHES, [])
    assert s_v.dataset_id == "vendas_faturamento"
    assert s_v.group_by == "EDITORA"
    assert s_v.branch_ids == [2]
    assert s_v.date_from and s_v.date_to

    # 2. Fornecedores
    s_f, _, _ = _parse_local_report_intent("quero um relatorio de fornecedores da filial 2", base, SAMPLE_BRANCHES, [])
    assert s_f.dataset_id == "fornecedores_cadastro"
    assert s_f.branch_ids == [2]

    # 3. CNPJs das filiais
    s_c1, _, _ = _parse_local_report_intent("quais sao os cnpj cadastrados na filial?", base, SAMPLE_BRANCHES, [])
    assert s_c1.dataset_id == "clientes_cnpj"
    assert s_c1.group_by == "FILIAIS_EMPRESA"

    # 4. Clientes com CNPJ
    s_c2, _, _ = _parse_local_report_intent("lista de clientes cadastrados com cnpj", base, SAMPLE_BRANCHES, [])
    assert s_c2.dataset_id == "clientes_cnpj"
    assert any(f.field == "tipo_pessoa" and f.value == "PJ" for f in s_c2.filters)

    # 5. Contas a Receber
    s_r, _, _ = _parse_local_report_intent("o que o cliente Livraria Cultura esta devendo?", base, SAMPLE_BRANCHES, [])
    assert s_r.dataset_id == "financeiro_receber"
    assert any(f.field == "cliente_nome" and "LIVRARIA CULTURA" in str(f.value) for f in s_r.filters)

    # 6. Contas a Pagar
    s_p, _, _ = _parse_local_report_intent("o que precisamos pagar ao fornecedor Companhia das Letras?", base, SAMPLE_BRANCHES, [])
    assert s_p.dataset_id == "financeiro_pagar"
    assert any(f.field == "fornecedor_nome" and "COMPANHIA DAS LETRAS" in str(f.value) for f in s_p.filters)

    # 7. Consignação por contrato (aviso transparente)
    _, _, msg_consig = _parse_local_report_intent("quero saldo de consignacao do contrato do cliente X", base, SAMPLE_BRANCHES, [])
    assert "Contrato de Consignação" in msg_consig


def test_seller_guided_question_hides_technical_branch_codes():
    base = make_default_spec_for_dataset("vendas_faturamento")
    q_seller, _ = build_next_guided_question(base, SAMPLE_BRANCHES, [], is_master=False)
    assert q_seller is not None and q_seller["step"] == "branches"
    for opt in q_seller["options"]:
        assert "Emp " not in str(opt.get("badge") or "")
        assert "Fil " not in str(opt.get("badge") or "")


def test_order_by_never_repeats_columns():
    import re
    for ds_id, ds_meta in DATASETS.items():
        for mode_obj in ds_meta["group_modes"]:
            mode = mode_obj["id"]
            for col_key, col_meta in ds_meta["fields"].items():
                if mode not in col_meta["modes"] or not col_meta["sortable"]:
                    continue
                spec = make_default_spec_for_dataset(ds_id)
                spec.group_by = mode
                spec.columns = list(ds_meta["default_columns_by_group"][mode])
                spec.sort_by = col_key
                spec = spec.sanitize()
                compiled = compile_report_sql(spec, SAMPLE_BRANCHES, legacy_pagination=False)
                # Verifica a última cláusula ORDER BY (a da query principal)
                matches = re.findall(r"ORDER BY\s+([^\n\r)]+)", compiled["data_sql"], flags=re.IGNORECASE)
                assert matches, f"Sem ORDER BY em {ds_id}/{mode}/{col_key}"
                cols_in_order = [
                    part.strip().split()[0].replace("F.", "").lower()
                    for part in matches[-1].split(",")
                ]
                assert len(cols_in_order) == len(set(cols_in_order)), (
                    f"ORDER BY duplicado em {ds_id}/{mode}/{col_key}: {matches[-1]}"
                )


def test_natural_language_date_ranges_and_custom_period():
    base_v = make_default_spec_for_dataset("vendas_faturamento")

    # Caso exato reportado pelo usuário
    s1, st1, msg1 = _parse_local_report_intent("precisa ser do mes de novembro de 2026", base_v, SAMPLE_BRANCHES, [])
    assert s1.dataset_id == "vendas_faturamento"
    assert s1.date_from == "2026-11-01" and s1.date_to == "2026-11-30", f"Esperado nov/2026, obtido {s1.date_from}..{s1.date_to}"
    assert "date_range" in st1
    assert "Novembro/2026" in msg1

    # Intervalo explícito BR + filtro de editora
    s2, st2, _ = _parse_local_report_intent("vendas de 01/10/2026 a 15/10/2026 da editora Record por cliente", base_v, SAMPLE_BRANCHES, [])
    assert s2.date_from == "2026-10-01" and s2.date_to == "2026-10-15"
    assert s2.group_by == "CLIENTE"
    assert any(f.field == "editora" and f.value == "RECORD" for f in s2.filters)

    # Mês bissexto (MM/YYYY)
    s3, _, _ = _parse_local_report_intent("vendas de 02/2024", base_v, SAMPLE_BRANCHES, [])
    assert s3.date_from == "2024-02-01" and s3.date_to == "2024-02-29"

    # Mês passado via quick answer e período customizado via date picker
    s4, _, ack4 = apply_quick_answer(base_v, [], "date_range", "LAST_MONTH")
    assert s4.date_from and s4.date_to and "Mês Passado" in ack4

    s5, _, ack5 = apply_quick_answer(base_v, [], "date_range", {"date_from": "2026-11-01", "date_to": "2026-11-30"})
    assert s5.date_from == "2026-11-01" and s5.date_to == "2026-11-30"
    assert "01/11/2026 até 30/11/2026" in ack5

    # Pergunta guiada de vendas deve oferecer seletor de período customizado
    q, _ = build_next_guided_question(base_v, [SAMPLE_BRANCHES[0]], [], is_master=False)
    assert q is not None and q["step"] == "date_range" and q.get("allow_date_range_input") is True


def test_parametros_fiscais_vendas_and_notas_fiscais():
    # 1. Vendas default deve exigir SVENDA + gerou_financeiro = SIM
    base_v = make_default_spec_for_dataset("vendas_faturamento")
    assert any(f.field == "identificador_fiscal" and f.value == "SVENDA" for f in base_v.filters)
    assert any(f.field == "gerou_financeiro" and f.value == "SIM" for f in base_v.filters)

    comp_v = compile_report_sql(base_v, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "PARAMETROS_FISCAIS" in comp_v["data_sql"]
    assert "LANCTOS_CRECEBER" in comp_v["data_sql"]
    assert comp_v["data_sql"].count("%s") == len(comp_v["params"])
    assert comp_v["summary_sql"].count("%s") == len(comp_v["params"])

    # Quick answer fiscal_scope: Remessa de Consignação (SCONSIG) não exige financeiro nem CFOP de venda
    s_consig, _, ack_c = apply_quick_answer(base_v, ["branches", "date_range"], "fiscal_scope", "SCONSIG")
    assert any(f.field == "identificador_fiscal" and f.value == "SCONSIG" for f in s_consig.filters)
    assert not any(f.field == "gerou_financeiro" for f in s_consig.filters)
    assert "SCONSIG" in ack_c
    comp_consig = compile_report_sql(s_consig, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "NFI.COD_NATUREZA IN (" not in comp_consig["data_sql"]
    assert comp_consig["data_sql"].count("%s") == len(comp_consig["params"])

    # Quick answer fiscal_scope: Somente Acerto de Consignação (Venda c/ Financeiro)
    s_ac, _, _ = apply_quick_answer(base_v, ["branches", "date_range"], "fiscal_scope", "ACERTO_CONSIG_FIN")
    assert any(f.field == "operacao_fiscal" and f.value == "ACERTO CONSIGNAÇÃO (VENDA)" for f in s_ac.filters)
    assert any(f.field == "gerou_financeiro" and f.value == "SIM" for f in s_ac.filters)

    # 2. Notas Fiscais — Poda inteligente de braços (Emitidas vs Recebidas vs Ambas)
    nf_ambas = make_default_spec_for_dataset("notas_fiscais")
    comp_ambas = compile_report_sql(nf_ambas, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "NF_MESTRE" in comp_ambas["data_sql"]
    assert "NF_ENTRADA" in comp_ambas["data_sql"]
    assert "UNION ALL" in comp_ambas["data_sql"]
    assert "F._cod_nf" in comp_ambas["data_sql"]
    assert comp_ambas["data_sql"].count("%s") == len(comp_ambas["params"])
    assert comp_ambas["summary_sql"].count("%s") == len(comp_ambas["params"])

    # Exportação NÃO deve incluir colunas internas _cod_nf
    comp_exp = compile_report_sql(nf_ambas, SAMPLE_BRANCHES, legacy_pagination=False, for_export=True, export_limit=1000)
    assert "F._cod_nf" not in comp_exp["data_sql"].split("FROM FinalSet F")[-2]

    # Somente EMITIDA -> não consulta NF_ENTRADA
    nf_emit, _, _ = apply_quick_answer(nf_ambas, [], "invoice_direction", "EMITIDA")
    comp_emit = compile_report_sql(nf_emit, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "NF_MESTRE" in comp_emit["data_sql"]
    assert "NF_ENTRADA" not in comp_emit["data_sql"]
    assert comp_emit["data_sql"].count("%s") == len(comp_emit["params"])

    # Somente RECEBIDA (Compras c/ Financeiro ECOMPRA) -> não consulta NF_MESTRE
    nf_comp, _, _ = apply_quick_answer(nf_ambas, ["invoice_direction", "date_range"], "invoice_operation", "COMPRA_FIN")
    comp_comp = compile_report_sql(nf_comp, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "NF_ENTRADA" in comp_comp["data_sql"]
    assert "NF_MESTRE" not in comp_comp["data_sql"]
    assert "LANCTOS_CPAGAR_GERAL" in comp_comp["data_sql"]
    assert comp_comp["data_sql"].count("%s") == len(comp_comp["params"])

    # Serialização preserva metadados de drill-down e formata decimal
    ser = serialize_report_row(
        {
            "tipo_nota": "EMITIDA",
            "nro_nf": "12345",
            "peso_bruto": 12.345,
            "volume_nf": 3,
            "_cod_nf": 999,
            "_cod_empresa": 1,
            "_cod_filial": 1,
            "_tipo_nota": "EMITIDA",
        },
        "notas_fiscais",
        ["tipo_nota", "nro_nf", "peso_bruto", "volume_nf"],
    )
    assert ser["peso_bruto"] == 12.35
    assert ser["_cod_nf"] == 999
    assert ser["_tipo_nota"] == "EMITIDA"

    # 3. Parser local detecta notas fiscais, nº da nota, compras, doações, cliente e fornecedor
    base = make_default_spec_for_dataset("estoque_produtos")
    p1, _, _ = _parse_local_report_intent("notas fiscais emitidas e recebidas do cliente Saraiva em novembro de 2026", base, SAMPLE_BRANCHES, [])
    assert p1.dataset_id == "notas_fiscais"
    assert p1.date_from == "2026-11-01" and p1.date_to == "2026-11-30"
    assert any(f.field == "tipo_parceiro" and f.value == "CLIENTE" for f in p1.filters)
    assert any(f.field == "parceiro_nome" and f.value == "SARAIVA" for f in p1.filters)

    p2, _, _ = _parse_local_report_intent("consultar nota fiscal 45890", base, SAMPLE_BRANCHES, [])
    assert p2.dataset_id == "notas_fiscais"
    assert any(f.field == "nro_nf" and f.value == "45890" for f in p2.filters)

    p3, _, _ = _parse_local_report_intent("relatorio de compras do mes passado que gerou financeiro", base, SAMPLE_BRANCHES, [])
    assert p3.dataset_id == "notas_fiscais"
    assert any(f.field == "identificador_fiscal" and f.value == "ECOMPRA" for f in p3.filters)
    assert any(f.field == "gerou_financeiro" and f.value == "SIM" for f in p3.filters)

    p4, _, _ = _parse_local_report_intent("notas de sdoacao de novembro de 2026", base, SAMPLE_BRANCHES, [])
    assert p4.dataset_id == "notas_fiscais"
    assert any(f.field == "identificador_fiscal" and f.value == "SDOACAO" for f in p4.filters)

    # 4. Vendas por Local de Estoque (PEDIDOS_VENDA.COD_LOCAL + LOCAL_ESTOQUE)
    v_loc, _, _ = _parse_local_report_intent("vendas por local de estoque em novembro de 2026", base, SAMPLE_BRANCHES, [])
    assert v_loc.dataset_id == "vendas_faturamento"
    assert v_loc.group_by == "LOCAL_ESTOQUE"
    assert v_loc.date_from == "2026-11-01" and v_loc.date_to == "2026-11-30"
    comp_vloc = compile_report_sql(v_loc, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "PEDIDOS_VENDA" in comp_vloc["data_sql"]
    assert "LOCAL_ESTOQUE" in comp_vloc["data_sql"]
    assert "COALESCE(PV.COD_LOCAL, PF.COD_LOCAL)" in comp_vloc["data_sql"]
    assert comp_vloc["data_sql"].count("%s") == len(comp_vloc["params"])
    _ = comp_vloc["data_sql"] % tuple(["'x'"] * len(comp_vloc["params"]))

    # Filtro de vendas por local específico (nome e código)
    v_loc_f, _, _ = _parse_local_report_intent("vendas do local de estoque Mula Preta por produto", base, SAMPLE_BRANCHES, [])
    assert v_loc_f.dataset_id == "vendas_faturamento"
    assert v_loc_f.group_by == "ITEM"
    assert any(f.field == "local_estoque" and f.value == "MULA PRETA" for f in v_loc_f.filters)

    v_loc_c, _, _ = _parse_local_report_intent("vendas do local 12 por cliente", base, SAMPLE_BRANCHES, [])
    assert v_loc_c.dataset_id == "vendas_faturamento"
    assert v_loc_c.group_by == "CLIENTE"
    assert any(f.field == "cod_local" and str(f.value) == "12" for f in v_loc_c.filters)


def test_financeiro_classifications_and_fluxo_caixa():
    from app.api.horus_dynamic_reports import _build_kpi_cards

    assert len(DATASETS) == 8
    assert "fluxo_caixa" in DATASETS

    base = make_default_spec_for_dataset("estoque_produtos")

    # 1. Contas a Pagar — 4 vínculos de classificação de despesas + origem
    cp_spec = make_default_spec_for_dataset("financeiro_pagar")
    for mode, expected_tbl in (
        ("DEPARTAMENTO", "DEPARTAMENTOS_GERAL"),
        ("CENTRO_CUSTO", "CENTRO_CUSTOS_GERAL"),
        ("GRUPO_DESPESA", "DESPESAGRP_GERAL"),
        ("DESPESA", "DESPESAS_GERAL"),
        ("ORIGEM", "NRO_LANCTO_PROJ"),
    ):
        cp_spec.group_by = mode
        cp_spec.columns = list(DATASETS["financeiro_pagar"]["default_columns_by_group"][mode])
        comp = compile_report_sql(cp_spec.sanitize(), SAMPLE_BRANCHES, legacy_pagination=False)
        assert expected_tbl in comp["data_sql"], f"{expected_tbl} ausente em CP/{mode}"
        assert comp["data_sql"].count("%s") == len(comp["params"])
        _ = comp["data_sql"] % tuple(["'x'"] * len(comp["params"]))

    # Parser local detecta agrupamento por centro de custo, grupo de despesa e projeção
    cp_cc, _, _ = _parse_local_report_intent("contas a pagar agrupado por centro de custo", base, SAMPLE_BRANCHES, [])
    assert cp_cc.dataset_id == "financeiro_pagar"
    assert cp_cc.group_by == "CENTRO_CUSTO"

    cp_grp, _, _ = _parse_local_report_intent("contas a pagar por grupo de despesa somente projecao", base, SAMPLE_BRANCHES, [])
    assert cp_grp.dataset_id == "financeiro_pagar"
    assert cp_grp.group_by == "GRUPO_DESPESA"
    assert any(f.field == "origem_lancamento" and f.value == "PROJEÇÃO" for f in cp_grp.filters)

    # 2. Contas a Receber — classificação única (Forma de Recebimento) + Origem
    cr_spec = make_default_spec_for_dataset("financeiro_receber")
    cr_spec.group_by = "FORMA_PAGTO"
    cr_spec.columns = list(DATASETS["financeiro_receber"]["default_columns_by_group"]["FORMA_PAGTO"])
    comp_cr = compile_report_sql(cr_spec.sanitize(), SAMPLE_BRANCHES, legacy_pagination=False)
    assert "LANCTOS_CRECEBERA" in comp_cr["data_sql"]
    assert "FORMA_PAGTO" in comp_cr["data_sql"]
    assert comp_cr["data_sql"].count("%s") == len(comp_cr["params"])
    _ = comp_cr["data_sql"] % tuple(["'x'"] * len(comp_cr["params"]))

    cr_intent, _, _ = _parse_local_report_intent("contas a receber agrupado por forma de recebimento", base, SAMPLE_BRANCHES, [])
    assert cr_intent.dataset_id == "financeiro_receber"
    assert cr_intent.group_by == "FORMA_PAGTO"

    # 3. Fluxo de Caixa — compilação completa, poda de braços e poda de joins
    fc_diario = make_default_spec_for_dataset("fluxo_caixa")
    assert fc_diario.group_by == "DIARIO"
    comp_fc = compile_report_sql(fc_diario, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "LANCTOS_CRECEBER" in comp_fc["data_sql"]
    assert "LANCTOS_CPAGAR_GERAL" in comp_fc["data_sql"]
    assert "UNION ALL" in comp_fc["data_sql"]
    # No agrupado DIARIO sem filtro de parceiro/classificação, poda joins extras para alta performance
    assert "LEFT JOIN CLIENTES" not in comp_fc["data_sql"]
    assert "LEFT JOIN FORNECEDORES_GERAL" not in comp_fc["data_sql"]
    assert comp_fc["data_sql"].count("%s") == len(comp_fc["params"])
    assert comp_fc["summary_sql"].count("%s") == len(comp_fc["params"])
    _ = comp_fc["data_sql"] % tuple(["'x'"] * len(comp_fc["params"]))

    # Analítico NONE inclui joins de parceiro e classificação
    fc_none = make_default_spec_for_dataset("fluxo_caixa")
    fc_none.group_by = "NONE"
    fc_none.columns = list(DATASETS["fluxo_caixa"]["default_columns_by_group"]["NONE"])
    comp_fc_none = compile_report_sql(fc_none.sanitize(), SAMPLE_BRANCHES, legacy_pagination=False)
    assert "LEFT JOIN CLIENTES" in comp_fc_none["data_sql"]
    assert "LEFT JOIN FORNECEDORES_GERAL" in comp_fc_none["data_sql"]

    # Poda inteligente: somente PROJEÇÃO consulta apenas LANCTOS_CPAGAR_GERAL
    fc_proj, _, ack_p = apply_quick_answer(fc_diario, ["branches", "date_range"], "cashflow_origin", "ONLY_PROJ")
    assert "Projeção" in ack_p
    comp_fc_proj = compile_report_sql(fc_proj, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "LANCTOS_CPAGAR_GERAL" in comp_fc_proj["data_sql"]
    assert "LANCTOS_CRECEBER" not in comp_fc_proj["data_sql"]
    assert comp_fc_proj["data_sql"].count("%s") == len(comp_fc_proj["params"])

    # Poda inteligente: somente VENDA (NF) consulta apenas LANCTOS_CRECEBER
    fc_venda = fc_diario.model_copy(deep=True)
    fc_venda.filters = [ReportFilter(field="origem_lancamento", operator="eq", value="VENDA (NF)")]
    comp_fc_venda = compile_report_sql(fc_venda, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "LANCTOS_CRECEBER" in comp_fc_venda["data_sql"]
    assert "LANCTOS_CPAGAR_GERAL" not in comp_fc_venda["data_sql"]

    # Parser local detecta fluxo de caixa mensal + mês explícito
    fc_intent, _, _ = _parse_local_report_intent("fluxo de caixa mensal de novembro de 2026", base, SAMPLE_BRANCHES, [])
    assert fc_intent.dataset_id == "fluxo_caixa"
    assert fc_intent.group_by == "MENSAL"
    assert fc_intent.date_from == "2026-11-01" and fc_intent.date_to == "2026-11-30"

    # KPI cards do fluxo de caixa (todos monetários, incluindo sub_type currency)
    kpis = _build_kpi_cards(
        "fluxo_caixa",
        {
            "total_rows": 15,
            "total_skus": 200,
            "metric_1": 50000.5,
            "metric_2": 30000.25,
            "metric_3": 40000.0,
            "metric_4": 25000.75,
            "saldo_previsto": 10000.5,
            "saldo_realizado": 4999.5,
            "saldo_geral": 15000.0,
        },
    )
    assert len(kpis) == 4
    assert kpis[0]["value"] == 50000.5 and kpis[0]["sub_value"] == 30000.25 and kpis[0]["sub_type"] == "currency"
    assert kpis[1]["value"] == 40000.0 and kpis[1]["sub_value"] == 25000.75 and kpis[1]["sub_type"] == "currency"
    assert kpis[2]["value"] == 10000.5 and kpis[2]["type"] == "currency"
    assert kpis[3]["value"] == 4999.5 and kpis[3]["sub_value"] == 15000.0 and kpis[3]["sub_type"] == "currency"


def test_vendas_devolucoes_nf_mestre_e_nf_entrada():
    from app.api.horus_dynamic_reports import _build_kpi_cards

    # 1. Vendas padrão (SVENDA + financeiro SIM) DEVE incluir devoluções de NF_MESTRE (Emitidas) e NF_ENTRADA (Recebidas)
    v_spec = make_default_spec_for_dataset("vendas_faturamento")
    assert "qtd_devolvida" in v_spec.columns
    assert "valor_devolvido" in v_spec.columns
    assert "venda_liquida_real" in v_spec.columns

    comp_v = compile_report_sql(v_spec, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "NF_MESTRE" in comp_v["data_sql"]
    assert "NF_ENTRADA" in comp_v["data_sql"]
    assert "ITENS_NOTAS_FISCAIS" in comp_v["data_sql"]
    assert "DEVOLUÇÃO DE VENDA (EMITIDA)" in comp_v["data_sql"]
    assert "DEVOLUÇÃO DE VENDA (RECEBIDA)" in comp_v["data_sql"]
    assert "valor_devolvido" in comp_v["summary_sql"]
    assert "venda_liquida_real" in comp_v["summary_sql"]
    assert comp_v["data_sql"].count("%s") == len(comp_v["params"])
    assert comp_v["summary_sql"].count("%s") == len(comp_v["params"])
    _ = comp_v["data_sql"] % tuple(["'x'"] * len(comp_v["params"]))

    # 2. Remessa de Consignação (SCONSIG) NÃO deve misturar devoluções de venda (NF_ENTRADA)
    v_consig, _, _ = apply_quick_answer(v_spec, ["branches", "date_range"], "fiscal_scope", "SCONSIG")
    comp_consig = compile_report_sql(v_consig, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "NF_ENTRADA" not in comp_consig["data_sql"]
    assert "DEVOLUÇÃO DE VENDA (RECEBIDA)" not in comp_consig["data_sql"]

    # 3. Notas Fiscais com filtro EDEVSIM mantém ambos os braços (NF_MESTRE + NF_ENTRADA)
    nf_dev = make_default_spec_for_dataset("notas_fiscais")
    nf_dev.filters.append(ReportFilter(field="identificador_fiscal", operator="eq", value="EDEVSIM"))
    comp_nf_dev = compile_report_sql(nf_dev.sanitize(), SAMPLE_BRANCHES, legacy_pagination=False)
    assert "NF_MESTRE" in comp_nf_dev["data_sql"]
    assert "NF_ENTRADA" in comp_nf_dev["data_sql"]

    # 4. KPI cards de Vendas expõem Qtd. Devolvida, Devoluções (currency) e Venda Líquida Real (currency)
    vkpis = _build_kpi_cards(
        "vendas_faturamento",
        {
            "total_rows": 40,
            "total_skus": 120,
            "metric_1": 1500,
            "metric_2": 32.5,
            "metric_3": 90000.0,
            "metric_4": 60750.0,
            "qtd_devolvida": 45,
            "valor_devolvido": 2750.0,
            "venda_liquida_real": 58000.0,
        },
    )
    assert vkpis[1]["sub_value"] == 45 and vkpis[1]["sub_type"] == "integer"
    assert vkpis[2]["value"] == 60750.0 and vkpis[2]["sub_value"] == 2750.0 and vkpis[2]["sub_type"] == "currency"
    assert vkpis[3]["value"] == 58000.0 and vkpis[3]["type"] == "currency" and vkpis[3]["sub_type"] == "percent"


def test_branches_cte_deduplicates_company_filial_and_helpers():
    from app.api.horus_logistics import _format_cnpj_br, _norm_horus_code
    from app.core.horus_report_compilers import _build_branches_cte

    assert _norm_horus_code("01") == "1"
    assert _norm_horus_code(" 09 ") == "9"
    assert _format_cnpj_br("41778264000310") == "41.778.264/0003-10"

    dup_branches = [
        {"id": 4, "nome": "Matarazzo", "cnpj": "41778264000662", "cod_empresa": 1, "cod_filial": 9, "locais": [165]},
        {"id": 14, "nome": "Country Duplicada", "cnpj": "41778264000310", "cod_empresa": 1, "cod_filial": 9, "locais": [9]},
        {"id": 3, "nome": "Pompeia", "cnpj": "41778264000581", "cod_empresa": 1, "cod_filial": 8, "locais": [162]},
    ]
    cte_no_loc, _, _ = _build_branches_cte(dup_branches, include_locals=False)
    assert cte_no_loc.count("1 AS cod_empresa, 9 AS cod_filial") == 1, "Par (1, 9) deve ser deduplicado quando include_locals=False"
    assert "1 AS cod_empresa, 8 AS cod_filial" in cte_no_loc


def test_genero_and_guided_sorting_vendas_estoque():
    base = make_default_spec_for_dataset("estoque_produtos")

    # 1. Estoque por Gênero + ordenação por valor
    e_gen, e_steps, _ = _parse_local_report_intent("estoque por genero ordenado por valor", base, SAMPLE_BRANCHES, [])
    assert e_gen.dataset_id == "estoque_produtos"
    assert e_gen.group_by == "GENERO"
    assert e_gen.sort_by == "valor_estoque_custo" and e_gen.sort_dir == "DESC"
    assert "sorting" in e_steps
    comp_eg = compile_report_sql(e_gen, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "TABELA_GENERO" in comp_eg["data_sql"]
    assert "F.valor_estoque_custo DESC" in comp_eg["data_sql"]
    assert comp_eg["data_sql"].count("%s") == len(comp_eg["params"])

    # 2. Vendas por Gênero + ordenação por quantidade + filtro de gênero
    v_gen, v_steps, _ = _parse_local_report_intent("vendas do genero infantil por genero ordenado por quantidade em novembro de 2026", base, SAMPLE_BRANCHES, [])
    assert v_gen.dataset_id == "vendas_faturamento"
    assert v_gen.group_by == "GENERO"
    assert v_gen.sort_by == "qtd_vendida" and v_gen.sort_dir == "DESC"
    assert any(f.field == "assunto" and f.value == "INFANTIL" for f in v_gen.filters)
    assert "genre_scope" in v_steps and "sorting" in v_steps
    comp_vg = compile_report_sql(v_gen, SAMPLE_BRANCHES, legacy_pagination=False)
    assert "TABELA_GENERO" in comp_vg["data_sql"]
    assert "F.qtd_vendida DESC" in comp_vg["data_sql"]
    assert comp_vg["data_sql"].count("%s") == len(comp_vg["params"])
    _ = comp_vg["data_sql"] % tuple(["'x'"] * len(comp_vg["params"]))

    # 3. Fluxo guiado pergunta genre_scope e depois sorting antes de liberar Execução
    v_base = make_default_spec_for_dataset("vendas_faturamento")
    q_gen, r1 = build_next_guided_question(v_base, [SAMPLE_BRANCHES[0]], ["date_range", "fiscal_scope", "grouping"], is_master=False)
    assert not r1 and q_gen is not None and q_gen["step"] == "genre_scope"

    v_after_gen, st_after_gen, ack_g = apply_quick_answer(v_base, ["date_range", "fiscal_scope", "grouping"], "genre_scope", "ARTE")
    assert any(f.field == "assunto" and f.value == "ARTE" for f in v_after_gen.filters)
    assert "ARTE" in ack_g

    q_sort, r2 = build_next_guided_question(v_after_gen, [SAMPLE_BRANCHES[0]], st_after_gen, is_master=False)
    assert not r2 and q_sort is not None and q_sort["step"] == "sorting"
    assert any(opt["value"] == "qtd_vendida:DESC" for opt in q_sort["options"])
    assert any(opt["value"] == "venda_liquida_real:DESC" for opt in q_sort["options"])

    v_after_sort, st_after_sort, ack_s = apply_quick_answer(v_after_gen, st_after_gen, "sorting", "qtd_vendida:DESC")
    assert v_after_sort.sort_by == "qtd_vendida" and v_after_sort.sort_dir == "DESC"
    assert "Ordenação definida" in ack_s

    q_done, r3 = build_next_guided_question(v_after_sort, [SAMPLE_BRANCHES[0]], st_after_sort, is_master=False)
    assert r3 is True and q_done is None


def test_friendly_horus_error_and_export_job_state():
    import shutil
    import time
    from app.api.horus_dynamic_reports import (
        _build_friendly_horus_error,
        _export_job_dir,
        _format_friendly_error_text,
        _is_export_job_cancelled,
        _read_export_job_status,
        _write_export_job_status,
    )
    from app.integrators.horus_sql_client import HorusSQLConfigError

    # 1. Regra 19: Timeout traduzido para linguagem de usuário sem detalhe técnico para Seller
    g_timeout_seller = _build_friendly_horus_error(
        TimeoutError("SQL execution timed out after 120s"),
        context="exportacao_xlsx",
        is_master=False,
    )
    assert "Excel" in g_timeout_seller["title"]
    assert len(g_timeout_seller["possible_causes"]) >= 2
    assert len(g_timeout_seller["suggested_actions"]) >= 2
    assert "technical_detail" not in g_timeout_seller

    # Master recebe technical_detail para diagnóstico
    g_timeout_master = _build_friendly_horus_error(
        TimeoutError("SQL execution timed out after 120s"),
        context="exportacao_xlsx",
        is_master=True,
    )
    assert "timed out" in g_timeout_master.get("technical_detail", "")

    # 2. Erro de conexão
    g_conn = _build_friendly_horus_error(
        ConnectionRefusedError("ECONNREFUSED 192.168.0.10:1433"),
        context="consulta",
        is_master=False,
    )
    assert "Conexão" in g_conn["title"]
    assert "technical_detail" not in g_conn
    txt_conn = _format_friendly_error_text(g_conn)
    assert "Possíveis causas:" in txt_conn and "Como ajustar:" in txt_conn

    # 3. Erro de configuração Horus SQL Direct
    g_cfg = _build_friendly_horus_error(
        HorusSQLConfigError("Servidor não configurado"),
        context="consulta",
        is_master=False,
    )
    assert "Integração Horus Direct" in g_cfg["title"]

    # 4. Erro genérico nunca deixa usuário sem orientação
    g_gen = _build_friendly_horus_error(
        RuntimeError("unexpected internal error"),
        context="exportacao_csv",
        is_master=False,
    )
    assert "CSV" in g_gen["title"]
    assert len(g_gen["possible_causes"]) >= 1 and len(g_gen["suggested_actions"]) >= 1
    assert "technical_detail" not in g_gen

    # 5. Estado atômico de job de exportação (multi-worker safe em disco)
    test_job_id = f"testjob{int(time.time() * 1000)}"
    jdir = _export_job_dir(test_job_id)
    try:
        assert _read_export_job_status(test_job_id) is None
        assert _is_export_job_cancelled(test_job_id) is False

        _write_export_job_status(
            test_job_id,
            {
                "job_id": test_job_id,
                "status": "RUNNING",
                "stage": "WRITING_FILE",
                "percent": 52,
                "rows_written": 80000,
                "estimated_total_rows": 160011,
                "completed_safely": False,
                "started_at_ts": time.time() - 5.0,
            },
        )
        st = _read_export_job_status(test_job_id)
        assert st is not None
        assert st["status"] == "RUNNING"
        assert st["percent"] == 52
        assert st["rows_written"] == 80000
        assert st["completed_safely"] is False
        assert st["elapsed_seconds"] >= 4.0

        # Marca cancel.flag
        with open(os.path.join(jdir, "cancel.flag"), "w", encoding="utf-8") as fh:
            fh.write("1")
        assert _is_export_job_cancelled(test_job_id) is True
    finally:
        shutil.rmtree(jdir, ignore_errors=True)


if __name__ == "__main__":
    test_all_six_datasets_compile_modern_legacy_and_exports()
    test_order_by_never_repeats_columns()
    test_local_intent_detection_all_domains()
    test_natural_language_date_ranges_and_custom_period()
    test_parametros_fiscais_vendas_and_notas_fiscais()
    test_financeiro_classifications_and_fluxo_caixa()
    test_vendas_devolucoes_nf_mestre_e_nf_entrada()
    test_branches_cte_deduplicates_company_filial_and_helpers()
    test_genero_and_guided_sorting_vendas_estoque()
    test_seller_guided_question_hides_technical_branch_codes()
    test_friendly_horus_error_and_export_job_state()
    print("ALL HORUS DYNAMIC REPORTS V4 TESTS PASSED OK!")
