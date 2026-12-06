"""
Testes unitários determinísticos das regras de cálculo SPA e travas de segurança
do módulo Horus Direct -> Acertos de Consignação com Fornecedores.
"""
import os
import sys
from datetime import datetime

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT_DIR, "backend"))

from app.api.horus_supplier_consignment import (  # noqa: E402
    SettlementItemInput,
    StockScopeFilter,
    _evaluate_settlement_item,
    _friendly_horus_error,
    _run_spa_engine,
    _safe_horus_username,
)


class _FakeHorusSQL:
    """Mock determinístico do SQL Server para testar todos os cenários críticos do cálculo SPA."""

    def __init__(self, contract_rows, saldo_tipo_rows, stock_rows, last_nf_rows=None, sales_rows=None):
        self.contract_rows = contract_rows
        self.saldo_tipo_rows = saldo_tipo_rows
        self.stock_rows = stock_rows
        self.last_nf_rows = last_nf_rows or []
        self.sales_rows = sales_rows or []
        self.executed_sqls = []

    def query(self, sql, params=None, max_rows=5000):
        self.executed_sqls.append(sql)
        s = sql.upper()
        if "FROM CONTRATO C" in s and "LEFT JOIN FORNECEDORES_GERAL" in s:
            return self.contract_rows
        if "GROUP BY I.COD_ITEM, C.STA_TIPO_CONTRATO" in s:
            return self.saldo_tipo_rows
        if "FROM TABELA_SALDO_ITENS T" in s:
            return self.stock_rows
        if "FROM NF_ENTRADA N" in s:
            return self.last_nf_rows
        if "FROM PEDIDOS_COMPRA P" in s:
            return []
        if "FROM NF_ITENS NI" in s:
            return self.sales_rows
        return []


def test_spa_print_example_and_never_negative():
    # Cenário exato do print do Horus: SGC=15, SCC=0, SDE=15, SCF=15 => SPAG=0, SPA=0
    fake = _FakeHorusSQL(
        contract_rows=[{
            "COD_EMPRESA": 1, "COD_FILIAL": 8, "COD_CTR": 100, "STA_CTR": "B",
            "DAT_CTR": datetime(2026, 1, 10), "COD_FORNECEDOR": 49, "COD_GRP_FORNECEDOR": 1,
            "NOM_FORNECEDOR": "EO EDITORA", "CNPJ_FORNECEDOR": "10401967000210",
            "COD_ITEM": 262611, "ISBN": "9786588280000", "NOM_ITEM": "Sobre a censura",
            "NOM_EDITORA": "Editora Olhares", "QTD_ATENDIDA": 15, "QTD_VENDIDA": 0,
            "QTD_FATURADA": 0, "QTD_DEVOLVIDA": 0, "QTD_DEV_FAT": 0, "QTD_GRAV_VENDA": 0,
            "STA_CONFERENCIA": "N", "VLR_PRECO": 100.0, "VLR_DESCONTO": 50.0, "VLR_LIQUIDO": 50.0,
            "SALDO_CTR": 15,
        }],
        saldo_tipo_rows=[{"COD_ITEM": 262611, "STA_TIPO_CONTRATO": "C", "SALDO_TIPO": 15}],
        stock_rows=[{"COD_ITEM": 262611, "SALDO_TOTAL": 15}],
    )
    res = _run_spa_engine(fake, [(1, 8)], [StockScopeFilter(cod_empresa=1, cod_filial=8, cod_locais=[162])])
    it = res["items"][0]
    assert it["sgc"] == 15
    assert it["scc_total"] == 0
    assert it["sde"] == 15
    assert it["spag"] == 0
    assert it["scf"] == 15
    assert it["spa"] == 0
    assert it["sep"] == 0


def test_events_protection_and_own_stock_sep():
    # SGC=10, SCC Clientes=2, SCE Eventos=3, SDE=6 => SDE+SCC+SCE = 11 => SPAG_raw = -1 => SPAG=0, SPA=0, SEP=1
    fake = _FakeHorusSQL(
        contract_rows=[{
            "COD_EMPRESA": 1, "COD_FILIAL": 8, "COD_CTR": 101, "STA_CTR": "B",
            "DAT_CTR": datetime(2026, 2, 1), "COD_FORNECEDOR": 49, "COD_GRP_FORNECEDOR": 1,
            "NOM_FORNECEDOR": "EO EDITORA", "CNPJ_FORNECEDOR": "",
            "COD_ITEM": 500, "ISBN": "9780000000500", "NOM_ITEM": "Livro Evento",
            "NOM_EDITORA": "Olhares", "QTD_ATENDIDA": 10, "QTD_VENDIDA": 0,
            "QTD_FATURADA": 0, "QTD_DEVOLVIDA": 0, "QTD_DEV_FAT": 0, "QTD_GRAV_VENDA": 0,
            "STA_CONFERENCIA": "N", "VLR_PRECO": 80.0, "VLR_DESCONTO": 50.0, "VLR_LIQUIDO": 40.0,
            "SALDO_CTR": 10,
        }],
        saldo_tipo_rows=[
            {"COD_ITEM": 500, "STA_TIPO_CONTRATO": "C", "SALDO_TIPO": 10},
            {"COD_ITEM": 500, "STA_TIPO_CONTRATO": "V", "SALDO_TIPO": 2},
            {"COD_ITEM": 500, "STA_TIPO_CONTRATO": "E", "SALDO_TIPO": 3},
        ],
        stock_rows=[{"COD_ITEM": 500, "SALDO_TOTAL": 6}],
    )
    res_protected = _run_spa_engine(fake, [(1, 8)], [StockScopeFilter(cod_empresa=1, cod_filial=8)], include_events_in_scc=True)
    it = res_protected["items"][0]
    assert it["scc_clientes"] == 2
    assert it["sce_eventos"] == 3
    assert it["scc_total"] == 5
    assert it["spag_raw"] == -1
    assert it["spag"] == 0
    assert it["spa"] == 0
    assert it["sep"] == 1

    # Sem proteção de eventos: SPAG = 10 - 2 - 6 = 2
    res_unprotected = _run_spa_engine(fake, [(1, 8)], [StockScopeFilter(cod_empresa=1, cod_filial=8)], include_events_in_scc=False)
    assert res_unprotected["items"][0]["spa"] == 2


def test_multi_supplier_fifo_no_double_settlement():
    # Mesmo ISBN em 2 fornecedores: Forn A (SCF=10, contrato mais antigo) e Forn B (SCF=5) => SGC=15
    # SDE=3, SCC=0 => SPAG=12.
    # Sem FIFO: Forn A = min(12,10)=10 e Forn B = min(12,5)=5 => soma 15 (ERRADO, > 12!).
    # Com FIFO: Forn A = 10 e Forn B = 2 => soma 12 (EXATO!).
    fake = _FakeHorusSQL(
        contract_rows=[
            {
                "COD_EMPRESA": 1, "COD_FILIAL": 8, "COD_CTR": 10, "STA_CTR": "B",
                "DAT_CTR": datetime(2025, 1, 1), "COD_FORNECEDOR": 1, "COD_GRP_FORNECEDOR": 1,
                "NOM_FORNECEDOR": "FORNECEDOR A", "CNPJ_FORNECEDOR": "",
                "COD_ITEM": 999, "ISBN": "9780000000999", "NOM_ITEM": "Livro Compartilhado",
                "NOM_EDITORA": "Ed", "QTD_ATENDIDA": 10, "QTD_VENDIDA": 0, "QTD_FATURADA": 0,
                "QTD_DEVOLVIDA": 0, "QTD_DEV_FAT": 0, "QTD_GRAV_VENDA": 0,
                "STA_CONFERENCIA": "N", "VLR_PRECO": 100.0, "VLR_DESCONTO": 50.0, "VLR_LIQUIDO": 50.0,
                "SALDO_CTR": 10,
            },
            {
                "COD_EMPRESA": 1, "COD_FILIAL": 8, "COD_CTR": 20, "STA_CTR": "B",
                "DAT_CTR": datetime(2026, 1, 1), "COD_FORNECEDOR": 2, "COD_GRP_FORNECEDOR": 1,
                "NOM_FORNECEDOR": "FORNECEDOR B", "CNPJ_FORNECEDOR": "",
                "COD_ITEM": 999, "ISBN": "9780000000999", "NOM_ITEM": "Livro Compartilhado",
                "NOM_EDITORA": "Ed", "QTD_ATENDIDA": 5, "QTD_VENDIDA": 0, "QTD_FATURADA": 0,
                "QTD_DEVOLVIDA": 0, "QTD_DEV_FAT": 0, "QTD_GRAV_VENDA": 0,
                "STA_CONFERENCIA": "N", "VLR_PRECO": 100.0, "VLR_DESCONTO": 50.0, "VLR_LIQUIDO": 50.0,
                "SALDO_CTR": 5,
            },
        ],
        saldo_tipo_rows=[{"COD_ITEM": 999, "STA_TIPO_CONTRATO": "C", "SALDO_TIPO": 15}],
        stock_rows=[{"COD_ITEM": 999, "SALDO_TOTAL": 3}],
    )
    res = _run_spa_engine(
        fake,
        [(1, 8)],
        [StockScopeFilter(cod_empresa=1, cod_filial=8)],
        multi_supplier_strategy="FIFO_OLDEST_CONTRACT",
    )
    assert res["items"][0]["spa"] == 10
    assert res["items"][1]["spa"] == 2
    assert res["items"][0]["spa"] + res["items"][1]["spa"] == 12
    assert res["items"][0]["is_multi_supplier"] is True
    assert res["items"][1]["is_multi_supplier"] is True


def test_friendly_errors():
    assert "bloqueado" in _friendly_horus_error(Exception("CONTRATO BLOQUEADO")).lower()
    assert "demorou" in _friendly_horus_error(Exception("ReadTimeout: timed out")).lower()


def test_settlement_safety_guards():
    item = SettlementItemInput(
        cod_empresa=1, cod_filial=8, cod_ctr=500, cod_fornecedor=49, nom_fornecedor="EO EDITORA",
        cod_item=262611, isbn="9786588280000", nom_item="Sobre a censura", qtd_acertar=10, vlr_liquido=50.0,
    )
    active_ctr = {"sta_tipo": "C", "sta_ctr": "B", "cod_fornecedor": 49}

    # 1. Contrato encerrado -> BLOCKED
    r_closed = _evaluate_settlement_item(item, {"sta_tipo": "C", "sta_ctr": "E", "cod_fornecedor": 49}, None, True)
    assert r_closed["status"] == "BLOCKED" and "encerrado" in r_closed["mensagem"].lower()

    # 2. Contrato de cliente (V) -> BLOCKED
    r_cli = _evaluate_settlement_item(item, {"sta_tipo": "V", "sta_ctr": "B", "cod_fornecedor": 0}, None, True)
    assert r_cli["status"] == "BLOCKED"

    # 3. Conferência pendente -> BLOCKED (evita duplicidade!)
    st_pending = {"saldo_real": 10, "has_pending": True, "pending_qty": 3, "vlr_liquido": 50.0}
    r_pend = _evaluate_settlement_item(item, active_ctr, st_pending, True)
    assert r_pend["status"] == "BLOCKED" and "duplicidade" in r_pend["mensagem"].lower()

    # 4. Saldo zerado -> BLOCKED (anti-negativação)
    st_zero = {"saldo_real": 0, "has_pending": False, "pending_qty": 0, "vlr_liquido": 50.0}
    r_zero = _evaluate_settlement_item(item, active_ctr, st_zero, True)
    assert r_zero["status"] == "BLOCKED" and r_zero["qtd_confirmada"] == 0

    # 5. Solicitado (10) > saldo real (6) com auto_cap=True -> ajusta para 6 (nunca negativa!)
    st_less = {"saldo_real": 6, "has_pending": False, "pending_qty": 0, "vlr_liquido": 50.0}
    r_cap = _evaluate_settlement_item(item, active_ctr, st_less, True)
    assert r_cap["status"] == "ADJUSTED_TO_MAX" and r_cap["qtd_confirmada"] == 6

    # 6. Solicitado (10) > saldo real (6) com auto_cap=False -> BLOCKED
    r_nocap = _evaluate_settlement_item(item, active_ctr, st_less, False)
    assert r_nocap["status"] == "BLOCKED" and r_nocap["qtd_confirmada"] == 0

    # 7. Solicitado (10) <= saldo real (15) -> VALIDATED
    st_ok = {"saldo_real": 15, "has_pending": False, "pending_qty": 0, "vlr_liquido": 50.0}
    r_ok = _evaluate_settlement_item(item, active_ctr, st_ok, True)
    assert r_ok["status"] == "VALIDATED" and r_ok["qtd_confirmada"] == 10

    # 8. Username seguro <= 20 chars (limite VARCHAR(20) do Horus)
    u = _safe_horus_username("Licivando Silva Administrador Muito Longo")
    assert len(u) <= 20 and u.startswith("CRZ:")


def test_chunked_massive_batch_and_skip_qv():
    # Valida fatiamento por lista de fornecedores (cod_fornecedores_filter) e modo turbo sem QV (include_qv=False)
    fake = _FakeHorusSQL(
        contract_rows=[{
            "COD_EMPRESA": 1, "COD_FILIAL": 8, "COD_CTR": 500, "STA_CTR": "B",
            "DAT_CTR": datetime(2026, 2, 1), "COD_FORNECEDOR": 49, "COD_GRP_FORNECEDOR": 1,
            "NOM_FORNECEDOR": "EO EDITORA", "CNPJ_FORNECEDOR": "10401967000210",
            "COD_ITEM": 777, "ISBN": "9786588280777", "NOM_ITEM": "Livro Massivo",
            "NOM_EDITORA": "Olhares", "QTD_ATENDIDA": 10, "QTD_VENDIDA": 0,
            "QTD_FATURADA": 0, "QTD_DEVOLVIDA": 0, "QTD_DEV_FAT": 0, "QTD_GRAV_VENDA": 0,
            "STA_CONFERENCIA": "N", "VLR_PRECO": 80.0, "VLR_DESCONTO": 40.0, "VLR_LIQUIDO": 40.0,
            "SALDO_CTR": 10,
        }],
        saldo_tipo_rows=[{"COD_ITEM": 777, "STA_TIPO_CONTRATO": "C", "SALDO_TIPO": 10}],
        stock_rows=[{"COD_ITEM": 777, "SALDO_TOTAL": 6}],
        sales_rows=[{"COD_ITEM": 777, "DT_VENDA": datetime(2026, 11, 10), "QTD_DIA": 99}],
    )
    res = _run_spa_engine(
        fake,
        [(1, 8)],
        [StockScopeFilter(cod_empresa=1, cod_filial=8, cod_locais=[162])],
        cod_fornecedores_filter=[49, 50, 49],
        status_filter="B",
        include_qv=False,
    )
    assert len(res["items"]) == 1
    it = res["items"][0]
    # SPA continua exato mesmo sem QV: 10 - 0 - 6 = 4
    assert it["spa"] == 4
    assert it["qv"] == 0
    # Confirma que SQL filtrou IN (49, 50) e pulou 100% a consulta NF_ITENS
    assert any("C.COD_FORNECEDOR IN (49, 50)" in sql for sql in fake.executed_sqls)
    assert any("= 'B'" in sql for sql in fake.executed_sqls)
    assert not any("FROM NF_ITENS" in sql.upper() for sql in fake.executed_sqls)


if __name__ == "__main__":
    test_spa_print_example_and_never_negative()
    test_events_protection_and_own_stock_sep()
    test_multi_supplier_fifo_no_double_settlement()
    test_friendly_errors()
    test_settlement_safety_guards()
    test_chunked_massive_batch_and_skip_qv()
    print("OK: Todos os testes do motor SPA e travas de segurança passaram 100%!")
