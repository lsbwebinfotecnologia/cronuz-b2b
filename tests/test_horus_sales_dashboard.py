"""
Testes unitários do módulo Dashboard de Vendas Horus Direct (`horus_sales_dashboard.py`).
Valida cálculos de meta/ritmo (pacing), comparativos de período, margem estimada e geração T-SQL READ-ONLY.
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from app.api.horus_sales_dashboard import (  # noqa: E402
    _build_consignment_sql_pack,
    _build_sales_base_cte,
    _classify_fin_status,
    _compute_comparison_range,
    _compute_goal_metrics,
    _compute_margin_metrics,
    _sanitize_whatsapp,
)


def test_goal_metrics_mtd_pacing():
    # Dia 12 de 31 (~38.7% do mês). Realizado 50.000 de 100.000 (50%) -> ON_TRACK
    m_ok = _compute_goal_metrics(
        realized=50000.0,
        goal_monthly=100000.0,
        d_from=date(2026, 12, 1),
        d_to=date(2026, 12, 12),
        today=date(2026, 12, 12),
    )
    assert m_ok["is_mtd_or_full_month"] is True
    assert m_ok["attainment_pct"] == 50.0
    assert m_ok["status"] == "ON_TRACK"
    assert m_ok["projected_month_end"] > 120000.0
    assert m_ok["required_daily_avg"] > 0

    # Realizado 15.000 de 100.000 no dia 12 (15% vs 38.7% ideal -> -23.7pp) -> CRITICAL
    m_crit = _compute_goal_metrics(
        realized=15000.0,
        goal_monthly=100000.0,
        d_from=date(2026, 12, 1),
        d_to=date(2026, 12, 12),
        today=date(2026, 12, 12),
    )
    assert m_crit["status"] == "CRITICAL"

    # Janela curta: Hoje (1 dia) vs meta pro-rata de 100.000 / 31 (~3.225,81)
    m_day = _compute_goal_metrics(
        realized=3500.0,
        goal_monthly=100000.0,
        d_from=date(2026, 12, 12),
        d_to=date(2026, 12, 12),
        today=date(2026, 12, 12),
    )
    assert m_day["is_mtd_or_full_month"] is False
    assert m_day["status"] == "ON_TRACK"
    assert m_day["period_attainment_pct"] > 100.0

    # Sem meta
    m_none = _compute_goal_metrics(
        realized=10000.0,
        goal_monthly=0.0,
        d_from=date(2026, 12, 1),
        d_to=date(2026, 12, 12),
        today=date(2026, 12, 12),
    )
    assert m_none["status"] == "NO_GOAL"


def test_comparison_ranges():
    # MTD 01/12 a 12/12 -> 01/11 a 12/11
    pf, pt, lbl = _compute_comparison_range(date(2026, 12, 1), date(2026, 12, 12), "prev_period")
    assert pf == date(2026, 11, 1)
    assert pt == date(2026, 11, 12)
    assert "Mês Anterior" in lbl

    # Ano anterior
    yf, yt, ylbl = _compute_comparison_range(date(2026, 12, 1), date(2026, 12, 12), "prev_year")
    assert yf == date(2025, 12, 1)
    assert yt == date(2025, 12, 12)
    assert "Ano Anterior" in ylbl

    assert _compute_comparison_range(date(2026, 12, 1), date(2026, 12, 12), "none") is None


def test_margin_and_whatsapp():
    mv, mp = _compute_margin_metrics(1000.0, 620.0)
    assert mv == 380.0
    assert mp == 38.0
    assert _compute_margin_metrics(0.0, 0.0) == (0.0, None)
    assert _sanitize_whatsapp("(11) 99999-8888") == "5511999998888"


def test_sales_cte_read_only_and_filters():
    branches = [{"id": 1, "nome": "Loja Centro", "cod_empresa": 1, "cod_filial": 1, "locais": [1, 2]}]
    cte, params = _build_sales_base_cte(
        target_branches=branches,
        sales_cfops_raw="5102,6102",
        dt_from_iso="2026-12-01",
        dt_to_iso="2026-12-12",
        include_returns=True,
        local_keys=[(1, 1, 2)],
        editora_filter="COMPANHIA",
        item_query="9788535909555",
        include_cost=True,
        genero_filter="INFANTIL",
    )
    assert "WITH (NOLOCK)" in cte
    assert "TABELA_SALDO_ITENS_GERAL" in cte
    assert "TABELA_GENERO GN WITH (NOLOCK)" in cte
    assert "UPPER(U.genero) LIKE UPPER(%s)" in cte
    assert "EDEVSIM" in cte
    assert "U.cod_local = 2" in cte
    assert "OFFSET" not in cte.upper()
    assert len(params) == 6 + 5  # 3 pares de datas (6) + editora (1) + genero (1) + item_query numérico (3)


def test_consignment_sql_packs_and_finance_status():
    branches = [{"id": 1, "nome": "Loja 1", "cod_empresa": 1, "cod_filial": 1, "locais": [1]}]

    # Fornecedores (Compra 'C') ordenado por quantidade + filtro gênero
    pack_c = _build_consignment_sql_pack(
        contract_type="C",
        target_branches=branches,
        dt_from_iso="2026-09-01",
        dt_to_iso="2026-12-12",
        partner_cod=42,
        partner_query=None,
        editora_filter="COMPANHIA",
        item_query=None,
        top_limit=50,
        sort_by="quantity",
        genero_filter="FICCAO",
    )
    assert "NF_ENTRADA NE WITH (NOLOCK)" in pack_c["sql_settlements"]
    assert "STA_TIPO_CONTRATO)) = 'C'" in pack_c["sql_settlements"]
    assert "LANCTOS_CPAGAR_GERAL" in pack_c["sql_settlements"]
    assert "TABELA_GENERO" in pack_c["sql_items"]
    assert "ORDER BY SUM(CAST(ISNULL(INF.QTD_ITENS, 0) AS FLOAT)) DESC" in pack_c["sql_items"]
    assert pack_c["is_receivable"] is False
    assert "OFFSET" not in pack_c["sql_items"].upper()

    # Clientes (Venda 'V')
    pack_v = _build_consignment_sql_pack(
        contract_type="V",
        target_branches=branches,
        dt_from_iso="2026-09-01",
        dt_to_iso="2026-12-12",
        partner_cod=None,
        partner_query="LIVRARIA",
        editora_filter=None,
        item_query="9788535909555",
        top_limit=50,
    )
    assert "NF_MESTRE NF WITH (NOLOCK)" in pack_v["sql_settlements"]
    assert "STA_TIPO_CONTRATO)) = 'V'" in pack_v["sql_settlements"]
    assert "LANCTOS_CRECEBER" in pack_v["sql_settlements"]
    assert pack_v["is_receivable"] is True

    # Exposição (Feiras & Eventos 'E')
    pack_e = _build_consignment_sql_pack(
        contract_type="E",
        target_branches=branches,
        dt_from_iso="2026-09-01",
        dt_to_iso="2026-12-12",
        partner_cod=None,
        partner_query=None,
        editora_filter=None,
        item_query=None,
        top_limit=50,
    )
    assert "STA_TIPO_CONTRATO, ''))) = 'E'" in pack_e["sql_settlements"]
    assert pack_e["ctr_params"] == ["E"]

    # Classificação financeira
    assert _classify_fin_status(2, 2, 0, 500.0, 0.0, 0.0, is_receivable=False) == ("PAGO", "Pago")
    assert _classify_fin_status(2, 2, 0, 500.0, 0.0, 0.0, is_receivable=True) == ("RECEBIDO", "Recebido")
    assert _classify_fin_status(2, 0, 1, 0.0, 300.0, 150.0, is_receivable=False) == ("VENCIDO", "Vencido")
    assert _classify_fin_status(2, 1, 0, 200.0, 100.0, 0.0, is_receivable=True) == ("PARCIAL", "Parcial")


if __name__ == "__main__":
    test_goal_metrics_mtd_pacing()
    test_comparison_ranges()
    test_margin_and_whatsapp()
    test_sales_cte_read_only_and_filters()
    test_consignment_sql_packs_and_finance_status()
    print("OK: todos os testes unitários de horus_sales_dashboard passaram!")
