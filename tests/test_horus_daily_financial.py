"""
Unit tests for Horus Direct — Financeiro do Dia (Receber × Pagar) SQL builders,
adaptive BBANCOS schema resolution, granular permissions, and aggregations.
"""
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from app.api.horus_daily_financial import (
    _build_receivables_query,
    _build_payables_query,
    _build_overdue_summary_query,
    _compute_breakdowns,
    _extract_user_profile,
)


def test_sql_parameter_alignment():
    branches = [
        {"id": 1, "nome": "Matriz SP", "cod_empresa": 1, "cod_filial": 1},
        {"id": 2, "nome": "Filial RJ", "cod_empresa": 1, "cod_filial": 2},
    ]

    for bank_col in ("DESC_BANCO", "NOM_BANCO", None):
        for legacy in (False, True):
            for basis in ("VENCIMENTO", "CAIXA", "PAGAMENTO"):
                for status in ("TODOS", "ABERTO", "PAGO"):
                    for inc_ov in (False, True):
                        for search in (None, "editora"):
                            sql_r, params_r, mode_r = _build_receivables_query(
                                target_branches=branches,
                                date_from="2026-12-07",
                                date_to="2026-12-07",
                                today_iso="2026-12-07",
                                date_basis=basis,
                                status=status,
                                include_overdue=inc_ov,
                                search=search,
                                limit_rows=500,
                                legacy_pagination=legacy,
                                bank_name_col=bank_col,
                            )
                            assert sql_r.count("%s") == len(params_r), (
                                f"Receber mismatch ({bank_col}, {legacy}, {basis}, {status}, {inc_ov}, {search}): "
                                f"{sql_r.count('%s')} != {len(params_r)}"
                            )
                            assert "WITH (NOLOCK)" in sql_r
                            if bank_col == "DESC_BANCO":
                                assert "BB.DESC_BANCO" in sql_r
                                assert "BB.NOM_BANCO" not in sql_r
                            elif bank_col is None:
                                assert "BB.NOM_BANCO" not in sql_r and "BB.DESC_BANCO" not in sql_r

                            if legacy:
                                assert "ROW_NUMBER()" in sql_r and "OFFSET" not in sql_r
                                assert "ROW_NUMBER" in mode_r
                            else:
                                assert "OFFSET 0 ROWS" in sql_r and "FETCH NEXT 501 ROWS ONLY" in sql_r

                            for inc_proj in (False, True):
                                sql_p, params_p, mode_p = _build_payables_query(
                                    target_branches=branches,
                                    date_from="2026-12-07",
                                    date_to="2026-12-07",
                                    today_iso="2026-12-07",
                                    date_basis=basis,
                                    status=status,
                                    include_projections=inc_proj,
                                    include_overdue=inc_ov,
                                    search=search,
                                    limit_rows=500,
                                    legacy_pagination=legacy,
                                    bank_name_col=bank_col,
                                )
                                assert sql_p.count("%s") == len(params_p), (
                                    f"Pagar mismatch ({bank_col}, {legacy}, {basis}, {status}, {inc_proj}, {inc_ov}, {search}): "
                                    f"{sql_p.count('%s')} != {len(params_p)}"
                                )
                                assert "WITH (NOLOCK)" in sql_p
                                if not inc_proj:
                                    assert "ISNULL(CP.NRO_LANCTO_PROJ, 0) = 0" in sql_p

    sql_ov, params_ov = _build_overdue_summary_query(branches, "2026-12-07", include_projections=False)
    assert sql_ov.count("%s") == len(params_ov) == 2


def test_granular_permissions():
    master = _extract_user_profile({"id": 1, "type": "MASTER", "name": "Admin", "email": "a@b.com"})
    assert master["permissions"] == {"can_view": True, "can_settle": True, "can_edit": True}

    seller_admin = _extract_user_profile({"id": 2, "type": "SELLER", "company_id": 10, "allowed_modules": []})
    assert seller_admin["permissions"] == {"can_view": True, "can_settle": True, "can_edit": True}

    view_only = _extract_user_profile({"id": 3, "type": "SELLER", "company_id": 10, "allowed_modules": ["horus_financeiro_dia"]})
    assert view_only["permissions"] == {"can_view": True, "can_settle": False, "can_edit": False}

    settle_only = _extract_user_profile({"id": 4, "type": "SELLER", "company_id": 10, "allowed_modules": ["horus_financeiro_dia_baixar"]})
    assert settle_only["permissions"] == {"can_view": True, "can_settle": True, "can_edit": False}

    edit_only = _extract_user_profile({"id": 5, "type": "SELLER", "company_id": 10, "allowed_modules": ["horus_financeiro_dia_editar"]})
    assert edit_only["permissions"] == {"can_view": True, "can_settle": False, "can_edit": True}

    no_access = _extract_user_profile({"id": 6, "type": "SELLER", "company_id": 10, "allowed_modules": ["products", "orders"]})
    assert no_access["permissions"] == {"can_view": False, "can_settle": False, "can_edit": False}


def test_breakdowns_math():
    recs = [
        {"filial_nome": "Matriz", "forma_pagto": "BOLETO", "status": "ABERTO", "valor_liquido": 1000.50, "saldo_aberto": 1000.50, "valor_pago": 0.0},
        {"filial_nome": "Matriz", "forma_pagto": "PIX", "status": "PAGO", "valor_liquido": 500.00, "saldo_aberto": 0.0, "valor_pago": 500.00},
    ]
    pags = [
        {"filial_nome": "Matriz", "forma_pagto": "BOLETO", "grupo_despesa": "FORNECEDORES", "status": "ABERTO", "is_projection": False, "valor_liquido": 800.00, "saldo_aberto": 800.00, "valor_pago": 0.0},
        {"filial_nome": "Filial RJ", "forma_pagto": "PIX", "grupo_despesa": "PROJEÇÃO FIXA", "status": "ABERTO", "is_projection": True, "valor_liquido": 200.00, "saldo_aberto": 200.00, "valor_pago": 0.0},
    ]
    ov = [
        {"tipo": "RECEBER", "qtd": 3, "valor_aberto": 450.25},
        {"tipo": "PAGAR", "qtd": 1, "valor_aberto": 120.00},
    ]
    res = _compute_breakdowns(recs, pags, ov)
    assert res["summary"]["receber"]["total_previsto"] == 1500.50
    assert res["summary"]["pagar"]["total_projecoes"] == 200.00
    assert res["summary"]["saldo"]["previsto_total"] == 500.50
    assert res["summary"]["atrasados_anteriores"]["receber_qtd"] == 3


if __name__ == "__main__":
    test_sql_parameter_alignment()
    test_granular_permissions()
    test_breakdowns_math()
    print("ALL_DAILY_FINANCIAL_V2_TESTS_PASSED")
