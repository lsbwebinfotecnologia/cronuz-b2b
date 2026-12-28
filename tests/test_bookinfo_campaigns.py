import ast
import io
import sys
from pathlib import Path

import openpyxl
from fastapi import HTTPException

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.api.bookinfo_campaigns import (
    MAX_SPREADSHEET_BYTES,
    _clean_numeric_code,
    parse_campaign_spreadsheet,
)


def test_python_ast_valid():
    for rel in (
        "backend/app/models/bookinfo_campaign.py",
        "backend/app/api/bookinfo_campaigns.py",
        "backend/main.py",
    ):
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        ast.parse(src, filename=rel)


def test_clean_numeric_code_handles_excel_quirks():
    assert _clean_numeric_code(9788535914849.0) == "9788535914849"
    assert _clean_numeric_code("9.788535914849E+12") == "9788535914849"
    assert _clean_numeric_code("12.345.678/0001-90", pad_cnpj=True) == "12345678000190"
    # CNPJ numérico que perdeu zero à esquerda no Excel
    assert _clean_numeric_code(1234567800019, pad_cnpj=True) == "01234567800019"


def test_parse_xlsx_consolidates_duplicate_cnpj_isbn_and_banner_row():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Relatório Consolidado Campanha Q1"])  # banner antes do cabeçalho
    ws.append(["CNPJ", "Cliente", "ISBN", "Título", "Quantidade"])
    ws.append(["12.345.678/0001-90", "Livraria Alfa", 9788535914849.0, "Livro A", 3])
    ws.append(["12345678000190", "Livraria Alfa", "978-85-35914-84-9", "Livro A", 7])
    ws.append(["98.765.432/0001-10", "Livraria Beta", "9786555601234", "Livro B", 4])
    ws.append(["", "", "", "", ""])  # linha vazia ignorada
    ws.append(["123", "Inválido", "9786555601234", "Ignorado", 0])  # linha inválida ignorada

    buf = io.BytesIO()
    wb.save(buf)
    parsed = parse_campaign_spreadsheet(buf.getvalue(), "campanha_teste.xlsx")

    assert parsed["total_rows"] == 3
    assert parsed["skipped_rows"] == 1
    assert parsed["total_cnpjs"] == 2
    assert parsed["total_items"] == 2
    assert parsed["total_units"] == 14

    by_key = {(it["cnpj"], it["isbn13"]): it for it in parsed["items"]}
    alfa_a = by_key[("12345678000190", "9788535914849")]
    assert alfa_a["expected_qty"] == 10
    assert alfa_a["source_rows"] == 2
    assert alfa_a["title"] == "Livro A"
    assert alfa_a["customer_name"] == "Livraria Alfa"

    beta_b = by_key[("98765432000110", "9786555601234")]
    assert beta_b["expected_qty"] == 4


def test_parse_csv_semicolon_utf8_bom():
    csv_data = (
        "\ufeffCNPJ;ISBN;QTD;NOME_ITEM\n"
        "12.345.678/0001-90;9788535914849;5;Livro CSV 1\n"
        "12.345.678/0001-90;9788535914849;2;Livro CSV 1\n"
    ).encode("utf-8")
    parsed = parse_campaign_spreadsheet(csv_data, "lote.csv")
    assert parsed["total_cnpjs"] == 1
    assert parsed["total_items"] == 1
    assert parsed["total_units"] == 7
    assert parsed["items"][0]["title"] == "Livro CSV 1"


def test_parse_rejects_missing_required_headers():
    csv_data = b"CLIENTE;TITULO;VALOR\nLivraria X;Livro Y;50,00\n"
    try:
        parse_campaign_spreadsheet(csv_data, "errado.csv")
        assert False, "Deveria lançar HTTPException 400"
    except HTTPException as exc:
        assert exc.status_code == 400


def test_max_file_limit_is_10mb():
    assert MAX_SPREADSHEET_BYTES == 10 * 1024 * 1024


if __name__ == "__main__":
    test_python_ast_valid()
    test_clean_numeric_code_handles_excel_quirks()
    test_parse_xlsx_consolidates_duplicate_cnpj_isbn_and_banner_row()
    test_parse_csv_semicolon_utf8_bom()
    test_parse_rejects_missing_required_headers()
    test_max_file_limit_is_10mb()
    print("ALL BOOKINFO CAMPAIGN TESTS PASSED!")
