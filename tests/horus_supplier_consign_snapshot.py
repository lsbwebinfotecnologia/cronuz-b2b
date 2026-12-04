"""
Ferramenta Forense SOMENTE LEITURA (Snapshot ANTES vs DEPOIS) para estudar
exatamente o que o Horus ERP grava no SQL Server ao conferir/gerar acerto
de 1 item em um Contrato de Consignação com Fornecedor (STA_TIPO_CONTRATO = 'C').

Exemplo de uso (Paisagem Pompeia — Emp 1, Filial 8, Fornecedor 49 - EO Editora):
  1) Antes de conferir no Horus:
     ./backend/venv/bin/python tests/horus_supplier_consign_snapshot.py before \\
       --company-id 1 --empresa 1 --filial 8 --fornecedor 49 --item 262611

  2) Faça a conferência/acerto desse 1 item no Horus ERP.

  3) Depois de conferir no Horus:
     ./backend/venv/bin/python tests/horus_supplier_consign_snapshot.py after \\
       --company-id 1 --empresa 1 --filial 8 --fornecedor 49 --item 262611

  Também suporta conexão direta via flags (--host --port --database --user --password)
  caso as credenciais SQL não estejam preenchidas no PostgreSQL local.

SEGURANÇA: Executa EXCLUSIVAMENTE comandos SELECT WITH (NOLOCK).
"""
import argparse
import importlib
import json
import os
import pkgutil
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT_DIR, "backend"))

from dotenv import load_dotenv  # noqa: E402
load_dotenv(os.path.join(ROOT_DIR, "backend", ".env"))


def _connect_horus(args: argparse.Namespace):
    if args.host:
        import pytds
        conn = pytds.connect(
            server=args.host,
            port=int(args.port or 1433),
            user=args.user,
            password=args.password,
            database=args.database,
            login_timeout=15,
            timeout=60,
            autocommit=True,
            as_dict=True,
        )

        def _q(sql: str, params=None):
            with conn.cursor() as cur:
                cur.execute(sql, params or ())
                return list(cur.fetchall() or [])

        return _q, lambda: conn.close()

    import app.models as _models_pkg
    for _m in pkgutil.iter_modules(_models_pkg.__path__):
        importlib.import_module(f"app.models.{_m.name}")
    from app.db.session import SessionLocal
    from app.integrators.horus_sql_client import HorusSQLClient

    db = SessionLocal()
    client = HorusSQLClient(db, int(args.company_id))
    return (lambda sql, params=None: client.query(sql, params, max_rows=500)), lambda: db.close()


def _normalize_row(row: Dict[str, Any]) -> Dict[str, Any]:
    out = {}
    for k, v in row.items():
        if v is None:
            out[k] = None
        elif isinstance(v, (int, float, bool)):
            out[k] = v
        else:
            out[k] = str(v)
    return out


def capture_snapshot(query_fn, empresa: int, filial: int, fornecedor: int, cod_item: Optional[int], cod_ctr: Optional[int]) -> Dict[str, Any]:
    snap: Dict[str, Any] = {
        "captured_at": datetime.now().isoformat(),
        "params": {
            "empresa": empresa,
            "filial": filial,
            "fornecedor": fornecedor,
            "cod_item": cod_item,
            "cod_ctr": cod_ctr,
        },
        "tables": {},
    }

    ctr_where = "COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_FORNECEDOR = %s AND STA_TIPO_CONTRATO = 'C'"
    ctr_params: List[Any] = [empresa, filial, fornecedor]
    if cod_ctr:
        ctr_where += " AND COD_CTR = %s"
        ctr_params.append(cod_ctr)

    contratos = [_normalize_row(r) for r in query_fn(
        f"SELECT * FROM CONTRATO WITH (NOLOCK) WHERE {ctr_where} ORDER BY COD_CTR DESC",
        tuple(ctr_params),
    )]
    snap["tables"]["CONTRATO"] = contratos
    ctr_ids = [int(r["COD_CTR"]) for r in contratos if r.get("COD_CTR") is not None]

    if not ctr_ids:
        print(f"AVISO: Nenhum contrato encontrado para Emp={empresa}, Fil={filial}, Fornecedor={fornecedor}.")
        return snap

    ctr_in = ", ".join(str(x) for x in ctr_ids)
    item_filter = f" AND COD_ITEM = {int(cod_item)}" if cod_item else ""

    snap["tables"]["ITENS_CONTRATO"] = [_normalize_row(r) for r in query_fn(
        f"""
        SELECT TOP 200 * FROM ITENS_CONTRATO WITH (NOLOCK)
        WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_CTR IN ({ctr_in}) {item_filter}
        ORDER BY COD_CTR, COD_ITEM
        """,
        (empresa, filial),
    )]

    snap["tables"]["ITENS_CONTRATO_GERACAO"] = [_normalize_row(r) for r in query_fn(
        f"""
        SELECT TOP 200 * FROM ITENS_CONTRATO_GERACAO WITH (NOLOCK)
        WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_CTR IN ({ctr_in}) {item_filter}
        ORDER BY DAT_INCLUSAO DESC
        """,
        (empresa, filial),
    )]

    snap["tables"]["ITENS_CONTRATO_HISTORICO"] = [_normalize_row(r) for r in query_fn(
        f"""
        SELECT TOP 50 * FROM ITENS_CONTRATO_HISTORICO WITH (NOLOCK)
        WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_CTR IN ({ctr_in}) {item_filter}
        ORDER BY DATA_HISTORICO DESC
        """,
        (empresa, filial),
    )]

    snap["tables"]["CONTRATOPED"] = [_normalize_row(r) for r in query_fn(
        f"""
        SELECT TOP 50 * FROM CONTRATOPED WITH (NOLOCK)
        WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_CTR IN ({ctr_in})
        ORDER BY DAT_ULT_ATL DESC
        """,
        (empresa, filial),
    )]

    snap["tables"]["PEDIDOS_COMPRA"] = [_normalize_row(r) for r in query_fn(
        f"""
        SELECT TOP 30 COD_EMPRESA, COD_FILIAL, COD_PEDIDO, COD_FORNECEDOR, COD_CTR,
               STATUS_PEDIDO_COMPRA, COMPRA_CONSIG, DAT_PEDIDO, DAT_ULT_ATL, NOM_USU
        FROM PEDIDOS_COMPRA WITH (NOLOCK)
        WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_CTR IN ({ctr_in})
        ORDER BY COD_PEDIDO DESC
        """,
        (empresa, filial),
    )]

    snap["tables"]["AGUARDA_FATURAMENTO"] = [_normalize_row(r) for r in query_fn(
        f"""
        SELECT TOP 50 * FROM AGUARDA_FATURAMENTO WITH (NOLOCK)
        WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_CTR IN ({ctr_in}) {item_filter}
        """,
        (empresa, filial),
    )]

    if cod_item:
        snap["tables"]["TABELA_SALDO_ITENS_GERAL"] = [_normalize_row(r) for r in query_fn(
            """
            SELECT * FROM TABELA_SALDO_ITENS_GERAL WITH (NOLOCK)
            WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_ITEM = %s
            """,
            (empresa, filial, int(cod_item)),
        )]
        snap["tables"]["TABELA_SALDO_ITENS"] = [_normalize_row(r) for r in query_fn(
            """
            SELECT * FROM TABELA_SALDO_ITENS WITH (NOLOCK)
            WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_ITEM = %s
            ORDER BY COD_LOCAL
            """,
            (empresa, filial, int(cod_item)),
        )]

    return snap


def print_diff(before: Dict[str, Any], after: Dict[str, Any]) -> None:
    print("\n================ DIFF FORENSE (ANTES vs DEPOIS) ================")
    for tbl in after["tables"].keys():
        b_rows = before["tables"].get(tbl, [])
        a_rows = after["tables"].get(tbl, [])
        if b_rows == a_rows:
            print(f"  [SEM ALTERAÇÃO] {tbl} ({len(a_rows)} linhas)")
            continue
        print(f"\n  >>> [ALTERADO] {tbl}: antes={len(b_rows)} | depois={len(a_rows)}")
        max_len = max(len(b_rows), len(a_rows))
        for idx in range(min(max_len, 25)):
            br = b_rows[idx] if idx < len(b_rows) else None
            ar = a_rows[idx] if idx < len(a_rows) else None
            if br == ar:
                continue
            if br is None:
                print(f"    + NOVA LINHA [{idx}]: {json.dumps(ar, ensure_ascii=False)}")
            elif ar is None:
                print(f"    - LINHA REMOVIDA [{idx}]: {json.dumps(br, ensure_ascii=False)}")
            else:
                diffs = {k: {"antes": br.get(k), "depois": ar.get(k)} for k in set(br.keys()) | set(ar.keys()) if br.get(k) != ar.get(k)}
                ident = f"COD_CTR={ar.get('COD_CTR')} COD_ITEM={ar.get('COD_ITEM')} COD_PEDIDO={ar.get('COD_PEDIDO')}"
                print(f"    ~ MODIFICADO [{idx}] ({ident}):")
                for col, vals in sorted(diffs.items()):
                    print(f"        {col}: {vals['antes']!r}  -->  {vals['depois']!r}")


def main():
    parser = argparse.ArgumentParser(description="Snapshot Forense Antes/Depois de Consignação Fornecedor no Horus")
    parser.add_argument("stage", choices=["before", "after", "diff"], help="Etapa do snapshot")
    parser.add_argument("--company-id", type=int, default=1)
    parser.add_argument("--empresa", type=int, default=1)
    parser.add_argument("--filial", type=int, default=8)
    parser.add_argument("--fornecedor", type=int, default=49)
    parser.add_argument("--item", type=int, default=None, help="COD_ITEM específico para focar o estudo")
    parser.add_argument("--contrato", type=int, default=None, help="COD_CTR específico (opcional)")
    parser.add_argument("--host", type=str, default=None)
    parser.add_argument("--port", type=int, default=1433)
    parser.add_argument("--database", type=str, default=None)
    parser.add_argument("--user", type=str, default=None)
    parser.add_argument("--password", type=str, default=None)
    args = parser.parse_args()

    snap_dir = os.path.join(ROOT_DIR, "tests", "snapshots")
    os.makedirs(snap_dir, exist_ok=True)
    tag = f"emp{args.empresa}_fil{args.filial}_forn{args.fornecedor}_item{args.item or 'all'}"
    before_path = os.path.join(snap_dir, f"consign_{tag}_before.json")
    after_path = os.path.join(snap_dir, f"consign_{tag}_after.json")

    if args.stage == "diff":
        with open(before_path, encoding="utf-8") as fb, open(after_path, encoding="utf-8") as fa:
            print_diff(json.load(fb), json.load(fa))
        return

    query_fn, close_fn = _connect_horus(args)
    try:
        snap = capture_snapshot(query_fn, args.empresa, args.filial, args.fornecedor, args.item, args.contrato)
        out_path = before_path if args.stage == "before" else after_path
        with open(out_path, "w", encoding="utf-8") as fp:
            json.dump(snap, fp, indent=2, ensure_ascii=False)
        print(f"Snapshot '{args.stage}' salvo em: {out_path}")
        for tbl, rows in snap["tables"].items():
            print(f"  - {tbl}: {len(rows)} registro(s)")
        if args.stage == "after" and os.path.exists(before_path):
            with open(before_path, encoding="utf-8") as fb:
                print_diff(json.load(fb), snap)
    finally:
        close_fn()


if __name__ == "__main__":
    main()
