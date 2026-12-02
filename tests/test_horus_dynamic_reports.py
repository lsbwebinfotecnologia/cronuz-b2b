"""
Testes unitários do módulo Relatórios Dinâmicos Horus Direct:
- Compilação T-SQL (READ-ONLY + WITH (NOLOCK) + parâmetros %s)
- Suporte a horus_legacy_pagination=True (ROW_NUMBER) e False (OFFSET/FETCH)
- Suporte multi-filial com e sem COD_LOCAL
- Motor de Perguntas Guiadas (0 tokens) e Fallback Semântico Local
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(ROOT, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.horus_semantic_catalog import (
    ReportFilter,
    ReportSpec,
    _parse_local_report_intent,
    apply_quick_answer,
    build_next_guided_question,
)
from app.api.horus_dynamic_reports import _compile_estoque_report_sql


SAMPLE_BRANCHES = [
    {"id": 1, "nome": "Matriz SP", "cod_empresa": 1, "cod_filial": 1, "locais": [1], "label": "Matriz SP (Emp 1 • Fil 1 • Local 1)"},
    {"id": 2, "nome": "Filial 02 RJ", "cod_empresa": 1, "cod_filial": 2, "locais": [], "label": "Filial 02 RJ (Emp 1 • Fil 2)"},
]


def test_compile_modern_and_legacy_pagination():
    spec = ReportSpec(
        group_by="NONE",
        branch_ids=[1, 2],
        columns=["isbn", "titulo", "editora", "filial_nome", "saldo_disponivel", "preco_capa", "custo_medio"],
        filters=[
            ReportFilter(field="editora", operator="contains", value="RECORD"),
            ReportFilter(field="saldo_disponivel", operator="gt", value=0),
            ReportFilter(field="preco_capa", operator="gte", value=39.9),
        ],
        sort_by="saldo_disponivel",
        sort_dir="DESC",
    )

    modern = _compile_estoque_report_sql(spec, SAMPLE_BRANCHES, legacy_pagination=False, page=2, page_size=50)
    assert "WITH (NOLOCK)" in modern["data_sql"]
    assert "OFFSET 50 ROWS" in modern["data_sql"]
    assert "FETCH NEXT 50 ROWS ONLY" in modern["data_sql"]
    assert "TABELA_SALDO_ITENS TSI WITH (NOLOCK)" in modern["data_sql"]
    assert modern["params"] == ("%RECORD%", 0.0, 39.9)
    # Somente leitura estrito
    upper_sql = modern["data_sql"].upper()
    for forbidden in ("DELETE ", "UPDATE ", "INSERT ", "DROP ", "ALTER ", "EXEC "):
        assert forbidden not in upper_sql

    legacy = _compile_estoque_report_sql(spec, SAMPLE_BRANCHES, legacy_pagination=True, page=2, page_size=50)
    assert "ROW_NUMBER() OVER" in legacy["data_sql"]
    assert "WHERE _rn > 50 AND _rn <= 100" in legacy["data_sql"]
    assert "OFFSET " not in legacy["data_sql"]


def test_compile_groupings():
    for mode in ("ITEM", "EDITORA", "FILIAL"):
        spec = ReportSpec(group_by=mode)
        compiled = _compile_estoque_report_sql(spec, SAMPLE_BRANCHES, legacy_pagination=False, page=1, page_size=100)
        assert "GROUP BY" in compiled["data_sql"]
        assert "WITH (NOLOCK)" in compiled["summary_sql"]


def test_guided_wizard_and_local_parser():
    spec, steps, summary = _parse_local_report_intent(
        "quero relatorio de estoque da filial 2 com isbn, preco de capa e custo",
        ReportSpec(),
        SAMPLE_BRANCHES,
        [],
    )
    assert spec.branch_ids == [2]
    assert "branches" in steps
    assert "isbn" in spec.columns
    assert "preco_capa" in spec.columns
    assert "custo_medio" in spec.columns

    # Próxima pergunta deve ser stock_scope (pois branches já foi detectado)
    q, ready = build_next_guided_question(spec, SAMPLE_BRANCHES, steps)
    assert not ready and q is not None and q["step"] == "stock_scope"

    spec2, steps2, _ = apply_quick_answer(spec, steps, "stock_scope", "POSITIVE")
    assert any(f.field == "saldo_disponivel" and f.operator == "gt" and f.value == 0 for f in spec2.filters)
    q2, _ = build_next_guided_question(spec2, SAMPLE_BRANCHES, steps2)
    assert q2 is not None and q2["step"] == "grouping"

    spec3, steps3, _ = apply_quick_answer(spec2, steps2, "grouping", "NONE")
    spec4, steps4, _ = apply_quick_answer(spec3, steps3, "publisher_scope", "ALL")
    q4, ready4 = build_next_guided_question(spec4, SAMPLE_BRANCHES, steps4)
    assert q4 is None and ready4 is True


if __name__ == "__main__":
    test_compile_modern_and_legacy_pagination()
    test_compile_groupings()
    test_guided_wizard_and_local_parser()
    print("ALL HORUS DYNAMIC REPORTS TESTS PASSED OK!")
