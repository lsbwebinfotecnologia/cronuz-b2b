"""
Testes unitários da resiliência do Storefront B2B com Horus ERP:
  1. Deduplicação de ISBN duplicado no Horus sempre escolhendo o item de MAIOR SALDO.
  2. Detecção de erros de COD_PEDIDO_ORIGEM duplicado, ISBN duplicado e item já inserido.
  3. Higienização de mensagens de erro para o comprador final (Regra 12 AGENTS.md).
  4. Validação de dia/horário para distinguir tentativa recente de pedido antigo.
  5. Extração de NOTA_FISCAL.ITENS e cálculo estrito de itens complementares (sem duplicar).
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.api.storefront import (
    BRT_TZ,
    _compute_complementary_split,
    _dedupe_horus_products_by_isbn,
    _extract_existing_horus_item_quantities,
    _extract_horus_response_message,
    _format_clean_checkout_error,
    _is_horus_duplicate_isbn_error,
    _is_horus_duplicate_origin_error,
    _is_horus_item_already_in_order_error,
    _is_horus_order_same_recent_attempt,
    _parse_horus_datetime_brt,
    _pick_best_horus_items_by_isbn,
)


def test_pick_best_horus_item_prefers_highest_stock():
    raw = [
        {"COD_ITEM": 1001, "COD_BARRA_ITEM": "9788532907677", "SALDO_DISPONIVEL": 25, "SITUACAO_ITEM": "IN", "VLR_CAPA": "42,00"},
        {"COD_ITEM": 9999, "COD_BARRA_ITEM": "9788532907677", "SALDO_DISPONIVEL": 0, "SITUACAO_ITEM": "IN", "VLR_CAPA": "42,00"},
        {"COD_ITEM": 2001, "COD_BARRA_ITEM": "9786588582015", "SALDO_DISPONIVEL": 3, "SITUACAO_ITEM": "IN", "VLR_CAPA": "40,80"},
        {"COD_ITEM": 2002, "COD_BARRA_ITEM": "9786588582015", "SALDO_DISPONIVEL": 18, "SITUACAO_ITEM": "IN", "VLR_CAPA": "40,80"},
    ]
    best = _pick_best_horus_items_by_isbn(raw)
    assert best["9788532907677"]["cod_item"] == "1001"
    assert best["9788532907677"]["saldo"] == 25.0
    assert best["9788532907677"]["duplicate_count"] == 2
    assert best["9786588582015"]["cod_item"] == "2002"
    assert best["9786588582015"]["saldo"] == 18.0
    assert best["9786588582015"]["duplicate_count"] == 2


def test_pick_best_horus_item_tiebreakers():
    raw = [
        {"COD_ITEM": 10, "BARRAS_ISBN": "9780000000001", "SALDO_DISPONIVEL": 0, "SITUACAO_ITEM": "ES", "VLR_CAPA": "30,00"},
        {"COD_ITEM": 11, "BARRAS_ISBN": "9780000000001", "SALDO_DISPONIVEL": 0, "SITUACAO_ITEM": "IN", "VLR_CAPA": "30,00"},
    ]
    best = _pick_best_horus_items_by_isbn(raw)
    assert best["9780000000001"]["cod_item"] == "11"

    raw2 = [
        {"COD_ITEM": 20, "BARRAS_ISBN": "9780000000002", "SALDO_DISPONIVEL": 10, "SITUACAO_ITEM": "IN", "VLR_CAPA": "30,00"},
        {"COD_ITEM": 21, "BARRAS_ISBN": "9780000000002", "SALDO_DISPONIVEL": 10, "SITUACAO_ITEM": "IN", "VLR_CAPA": "30,00"},
    ]
    best2 = _pick_best_horus_items_by_isbn(raw2, preferred_skus={"9780000000002": "21"})
    assert best2["9780000000002"]["cod_item"] == "21"


def test_dedupe_horus_products_keeps_highest_stock_and_order():
    items = [
        {"COD_ITEM": 1, "COD_BARRA_ITEM": "9781111111111", "SALDO_DISPONIVEL": 0, "SITUACAO_ITEM": "IN", "VLR_CAPA": "50,00"},
        {"COD_ITEM": 2, "COD_BARRA_ITEM": "9782222222222", "SALDO_DISPONIVEL": 7, "SITUACAO_ITEM": "IN", "VLR_CAPA": "35,00"},
        {"COD_ITEM": 3, "COD_BARRA_ITEM": "9781111111111", "SALDO_DISPONIVEL": 14, "SITUACAO_ITEM": "IN", "VLR_CAPA": "50,00"},
    ]
    deduped = _dedupe_horus_products_by_isbn(items)
    assert len(deduped) == 2
    assert deduped[0]["COD_ITEM"] == 3
    assert deduped[0]["SALDO_DISPONIVEL"] == 14
    assert deduped[1]["COD_ITEM"] == 2


def test_error_matchers_and_clean_messages():
    real_le_err = (
        'Hórus HTTP 500 em [http://grupole.opendata.center:8062/Horus/api/TServerB2B/InsPedidoVenda?COD_PEDIDO_ORIGEM=3512]: '
        '{"error":"[FireDAC][Phys][ODBC][Microsoft][SQL Server Native Client 11.0][SQL Server]'
        'COD_PEDIDO_ORIGEM - Não é permitido duplicar COD_PEDIDO_ORIGEM para o mesmo cliente"}'
    )
    assert _is_horus_duplicate_origin_error(real_le_err) is True
    cleaned = _format_clean_checkout_error(real_le_err)
    assert "http://" not in cleaned
    assert "FireDAC" not in cleaned
    assert "SQL Server" not in cleaned

    assert _is_horus_duplicate_isbn_error("Subquery returned more than 1 value") is True
    assert _is_horus_duplicate_isbn_error("Mais de um item encontrado para BARRAS_ISBN") is True
    assert _is_horus_item_already_in_order_error("Violation of PRIMARY KEY constraint PK_ITENS_PEDIDO") is True
    assert _is_horus_item_already_in_order_error("Item já cadastrado no pedido") is True

    ok, msg = _extract_horus_response_message([{"Mensagem": "REGISTRO ENVIADO COM SUCESSO!"}])
    assert ok is True
    ok2, msg2 = _extract_horus_response_message([{"Falha": True, "Mensagem": "Saldo insuficiente"}])
    assert ok2 is False and "Saldo insuficiente" in msg2


def test_recent_vs_old_horus_order_date_check():
    now_brt = datetime(2026, 12, 18, 8, 0, 0, tzinfo=BRT_TZ)
    cart_recent = SimpleNamespace(
        id=3512,
        created_at=datetime(2026, 12, 17, 8, 30, 0, tzinfo=BRT_TZ),
    )

    # 1. Mesmo pedido recente (criado 22 min depois do carrinho, ontem) -> True
    horus_same_day = {
        "COD_PED_VENDA": 29029,
        "DAT_PEDIDO": "2026-12-17T08:52:52.680Z",
        "OBS_PEDIDO": "B2B PEDIDO 3512",
    }
    is_recent, dt = _is_horus_order_same_recent_attempt(horus_same_day, cart_recent, now_brt=now_brt)
    assert is_recent is True
    assert dt == datetime(2026, 12, 17, 8, 52, 52, tzinfo=BRT_TZ)

    # 2. Pedido antigo (de 2 meses atrás com mesmo número de referência) -> False
    horus_old = {
        "COD_PED_VENDA": 19000,
        "DAT_PEDIDO": "2026-10-10T14:15:00.000Z",
        "OBS_PEDIDO": "B2B PEDIDO 3512",
    }
    is_recent_old, _ = _is_horus_order_same_recent_attempt(horus_old, cart_recent, now_brt=now_brt)
    assert is_recent_old is False

    # 3. Pedido feito 2 dias ANTES de o cliente sequer abrir o carrinho -> False
    horus_before_cart = {
        "COD_PED_VENDA": 28900,
        "DAT_PEDIDO": "2026-12-15T10:00:00.000Z",
        "OBS_PEDIDO": "OUTRO PEDIDO",
    }
    is_recent_before, _ = _is_horus_order_same_recent_attempt(horus_before_cart, cart_recent, now_brt=now_brt)
    assert is_recent_before is False

    # 4. Parser de data brasileira (DAT_EMISSAO_NF)
    dt_nf = _parse_horus_datetime_brt("17/12/2026 10:01:08")
    assert dt_nf == datetime(2026, 12, 17, 10, 1, 8, tzinfo=BRT_TZ)


def test_complementary_split_real_3512_case():
    # Espelha o caso real da NF 103706 / Pedido Horus 29029 (quando Busca_ItensPedidosVenda falha)
    horus_order = {
        "COD_PED_VENDA": 29029,
        "STATUS_PEDIDO_VENDA": "FAT",
        "NOTA_FISCAL": {
            "NRO_NOTA_FISCAL": "103706",
            "ITENS": [
                {"COD_ITEM": 4081, "QTD_ITENS": 13, "VLR_LIQUIDO_ITEM": "42,00"},
                {"COD_ITEM": 3941, "QTD_ITENS": 1, "VLR_LIQUIDO_ITEM": "40,80"},
                {"COD_ITEM": 3945, "QTD_ITENS": 2, "VLR_LIQUIDO_ITEM": "40,80"},
                {"COD_ITEM": 26011, "QTD_ITENS": 1, "VLR_LIQUIDO_ITEM": "27,60"},
            ],
        },
    }
    verified, by_cod, by_isbn = _extract_existing_horus_item_quantities(horus_order, horus_items=None)
    assert verified is True
    assert by_cod["4081"] == 13
    assert by_cod["3945"] == 2

    cart_items = [
        SimpleNamespace(product_id=4081, sku="4081", ean_isbn="9788532907677", name="OREOSVALDO", quantity=9, unit_price=42.0),
        SimpleNamespace(product_id=3941, sku="3941", ean_isbn="9788532907721", name="ELE... O QUE?", quantity=1, unit_price=40.8),
        SimpleNamespace(product_id=26011, sku="26011", ean_isbn="9786587299334", name="CODINOME DUDA", quantity=1, unit_price=27.6),
        SimpleNamespace(product_id=3945, sku="3945", ean_isbn="9786588582015", name="ENCHENTE", quantity=6, unit_price=40.8),
        SimpleNamespace(product_id=27321, sku="27321", ean_isbn="9786588584682", name="TATARANA", quantity=5, unit_price=41.4),
    ]
    already_sent, complementary = _compute_complementary_split(cart_items, by_cod, by_isbn)

    # 4 itens já apareceram no 1º pedido
    assert len(already_sent) == 4
    # Apenas 2 itens têm saldo complementar: ENCHENTE (6 - 2 = 4) e TATARANA (5 - 0 = 5)
    assert len(complementary) == 2
    comp_map = {c["sku"]: c["qty_complementary"] for c in complementary}
    assert comp_map == {"3945": 4, "27321": 5}


if __name__ == "__main__":
    test_pick_best_horus_item_prefers_highest_stock()
    test_pick_best_horus_item_tiebreakers()
    test_dedupe_horus_products_keeps_highest_stock_and_order()
    test_error_matchers_and_clean_messages()
    test_recent_vs_old_horus_order_date_check()
    test_complementary_split_real_3512_case()
    print("ALL STOREFRONT HORUS RESILIENCE + COMPLEMENTARY TESTS PASSED!")
