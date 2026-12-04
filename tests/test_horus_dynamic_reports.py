"""
Testes unitários do módulo Relatórios Dinâmicos Horus Direct (V2 Multi-Domínio):
- Compilação T-SQL READ-ONLY + WITH (NOLOCK) para os 6 domínios homologados
- Suporte a horus_legacy_pagination=True (ROW_NUMBER) e False (OFFSET/FETCH)
- Exportação streaming: XLSX até 300.000 linhas e CSV integral sem limite TOP
- Detecção automática de domínio no parser local (Vendas, Fornecedores, Clientes/CNPJs, A Receber, A Pagar, Estoque)
- Perguntas guiadas limpas para Seller (sem códigos técnicos de filial)
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(ROOT, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.horus_report_compilers import MAX_EXPORT_XLSX_ROWS, compile_report_sql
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


if __name__ == "__main__":
    test_all_six_datasets_compile_modern_legacy_and_exports()
    test_order_by_never_repeats_columns()
    test_local_intent_detection_all_domains()
    test_seller_guided_question_hides_technical_branch_codes()
    print("ALL HORUS DYNAMIC REPORTS V2 TESTS PASSED OK!")
