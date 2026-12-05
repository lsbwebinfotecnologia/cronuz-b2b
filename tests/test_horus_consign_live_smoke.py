"""Smoke test SOMENTE LEITURA: valida carregamento das 10 rotas e execução real da query SQL no Horus."""
import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT_DIR, "backend"))

from dotenv import load_dotenv  # noqa: E402
load_dotenv(os.path.join(ROOT_DIR, "backend", ".env"))

from main import app  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.integrators.horus_sql_client import HorusSQLClient  # noqa: E402
from app.api.horus_supplier_consignment import _run_spa_engine, StockScopeFilter  # noqa: E402

routes = sorted({r.path for r in app.routes if "/horus-supplier-consignment" in getattr(r, "path", "")})
print("LOADED ROUTES:", len(routes))
for p in routes:
    print(" ", p)
assert len(routes) == 10, f"Esperado 10 rotas, encontrado {len(routes)}"

db = SessionLocal()
try:
    client = HorusSQLClient(db, 4)
    res = _run_spa_engine(
        client,
        [(1, 2)],
        [StockScopeFilter(cod_empresa=1, cod_filial=2)],
        status_filter="AB",
        omit_completed_items=False,
    )
    print("LIVE HORUS SQL SMOKE TEST OK! summary =", res["summary"])
finally:
    db.close()
