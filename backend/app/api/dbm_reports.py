"""
backend/app/api/dbm_reports.py
------------------------------
Módulo dedicado de Relatórios Gerenciais do DBM (EO Editora / Olhares):
- Análise de Vendas Acumulado (/dbm/reports/sales)
- Totalmente isolado das rotinas padronizadas do Cronuz B2B.
- REGRA MANDATÓRIA (Seção 16 AGENTS.md):
  No banco SQL Server do Horus ERP executa EXCLUSIVAMENTE consultas SELECT WITH (NOLOCK).
  Toda persistência e congelamento de snapshots ocorre exclusivamente no PostgreSQL do Cronuz.

Regras de Negócio:
1. Vendas Faturadas: NF_MESTRE + NF_ITENS (excluindo notas canceladas SIT_NF IN ('C', 'CAN')),
   considerando CFOPs de venda direta, acerto de consignação (5113/5114/6113/6114) e exportação (7101/7102).
2. Menos Devoluções de Venda: CFOPs 1201, 1202, 2201, 2202, 3201, 3202
   (abatendo tanto devoluções em NF_MESTRE quanto em NF_ENTRADA por COD_CLI).
3. Alta Performance com Congelamento (dbm_sales_monthly_snapshot):
   - Meses fechados (anteriores ao mês passado) ficam congelados (is_frozen = True) no PostgreSQL.
   - Atualização rápida (mode='RECENT') consulta no Horus SQL apenas os meses abertos (mês atual + mês anterior).
   - Recálculo de um ano específico (mode='YEAR') ou histórico completo (mode='FULL', desde 2021) sob demanda.
4. Conciliação Dinâmica com Cadastro DBM (crm_customer):
   - Grupos (group_name / default_group), Empresas (name) e SicCode/Segmento (segment)
     são resolvidos em tempo real pelo horus_cod_cli (com fallback por CNPJ limpo).
"""

import io
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError
from app.models.company_settings import CompanySettings
from app.models.customer import Customer
from app.models.dbm_sales_snapshot import DbmSalesMonthlySnapshot
from app.models.user import User

router = APIRouter(prefix="/dbm/reports", tags=["dbm-reports"])
log = logging.getLogger(__name__)

# ── CFOPs Oficiais (EO Editora / DBM) ────────────────────────────────────────
CFOP_VENDAS_DBM = (
    "5101", "5102", "5108", "5113", "5114", "5115", "5403", "5405",
    "6101", "6102", "6108", "6113", "6114", "6115", "6403", "6405",
    "7101", "7102",
)

CFOP_DEVOLUCAO_VENDA_DBM = (
    "1201", "1202", "2201", "2202", "3201", "3202",
)


def _build_sargable_cfop_in(cfop_codes: Tuple[str, ...]) -> str:
    variants: set[str] = set()
    for raw in cfop_codes:
        c = str(raw or "").strip().replace(".", "").replace(",", "").replace(" ", "")
        if len(c) == 4 and c.isdigit():
            variants.add(c)
            variants.add(f"{c[0]}.{c[1:]}")
            variants.add(f"{c[0]},{c[1:]}")
            variants.add(f"{c[0]}.{c[1:]}.")
            variants.add(f"{c} ")
            variants.add(f"{c}      ")
    return ", ".join(f"'{v}'" for v in sorted(variants))


SARGABLE_CFOP_VENDAS = _build_sargable_cfop_in(CFOP_VENDAS_DBM)
SARGABLE_CFOP_DEVOLUCOES = _build_sargable_cfop_in(CFOP_DEVOLUCAO_VENDA_DBM)


def _resolve_seller_id(current_user: Any, company_id: Optional[int] = None) -> int:
    is_master = False
    if hasattr(current_user, "type"):
        u_type = current_user.type
        t_str = u_type.value if hasattr(u_type, "value") else str(u_type or "")
        is_master = t_str.upper() == "MASTER"
    elif isinstance(current_user, dict):
        is_master = str(current_user.get("type") or "").upper() == "MASTER"

    user_cid = (
        getattr(current_user, "company_id", None)
        if not isinstance(current_user, dict)
        else current_user.get("company_id")
    )
    if is_master and company_id and company_id > 0:
        return int(company_id)
    if user_cid:
        return int(user_cid)
    if company_id and company_id > 0:
        return int(company_id)
    raise HTTPException(status_code=400, detail="Empresa (Seller) não identificada.")


def _resolve_horus_empresa_filial(
    settings: Optional[CompanySettings] = None,
    sql_client: Optional[HorusSQLClient] = None,
) -> Tuple[int, int]:
    emp_str = ""
    fil_str = ""
    if settings:
        emp_str = str(getattr(settings, "horus_sql_cod_empresa", None) or getattr(settings, "horus_company", None) or "").strip()
        fil_str = str(getattr(settings, "horus_sql_cod_filial", None) or getattr(settings, "horus_branch", None) or "").strip()
    if not emp_str and sql_client:
        emp_str = str(getattr(sql_client, "cod_empresa", None) or "").strip()
    if not fil_str and sql_client:
        fil_str = str(getattr(sql_client, "cod_filial", None) or "").strip()

    cod_emp = int(emp_str) if (emp_str and emp_str.isdigit()) else 1
    cod_fil = int(fil_str) if (fil_str and fil_str.isdigit()) else 2
    return cod_emp, cod_fil


def _clean_doc(raw: Any) -> str:
    return re.sub(r"\D", "", str(raw or ""))


def _freeze_cutoff_ym() -> str:
    """
    Meses estritamente anteriores ao mês passado ficam congelados (is_frozen = True).
    Ex: em 2026-12 -> mês passado é 2026-11 -> tudo < '2026-11' (2026-10 e anteriores) é congelado.
    """
    now = datetime.now()
    y = now.year
    m = now.month - 1
    if m <= 0:
        y -= 1
        m = 12
    return f"{y:04d}-{m:02d}"


def _open_window_start_date() -> str:
    """
    Início da janela aberta para atualização rápida (1º dia do mês anterior).
    """
    cutoff = _freeze_cutoff_ym()
    return f"{cutoff}-01 00:00:00"


def _sync_horus_sales_window(
    db: Session,
    seller_id: int,
    start_dt: str,
    end_dt: str,
    freeze_past_months: bool = True,
) -> Dict[str, Any]:
    """
    Executa EXCLUSIVAMENTE consultas SELECT WITH (NOLOCK) no SQL Server do Horus
    para a janela [start_dt, end_dt] e persiste/atualiza o snapshot mensal no PostgreSQL.
    """
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == seller_id).first()
    try:
        sql_client = HorusSQLClient(db, seller_id)
    except HorusSQLConfigError as e:
        raise HTTPException(status_code=400, detail=str(e))

    cod_empresa, cod_filial = _resolve_horus_empresa_filial(settings, sql_client)

    # Mapa de agregação: (year, month, cod_cli) -> métricas
    agg: Dict[Tuple[int, int, int], Dict[str, Any]] = {}

    def _ensure_bucket(yr: int, mo: int, cod_cli: int, cli_name: str = "", cli_doc: str = "") -> Dict[str, Any]:
        key = (yr, mo, cod_cli)
        if key not in agg:
            agg[key] = {
                "year": yr,
                "month": mo,
                "horus_cod_cli": cod_cli,
                "horus_client_name": cli_name or None,
                "horus_client_doc": cli_doc or None,
                "gross_sales_value": 0.0,
                "returns_value": 0.0,
                "gross_sales_qty": 0,
                "returns_qty": 0,
                "nf_count": 0,
            }
        else:
            if cli_name and not agg[key]["horus_client_name"]:
                agg[key]["horus_client_name"] = cli_name
            if cli_doc and not agg[key]["horus_client_doc"]:
                agg[key]["horus_client_doc"] = cli_doc
        return agg[key]

    # 1. SELECT de Vendas Faturadas (NF_MESTRE + NF_ITENS) — Somente Leitura
    sql_sales = f"""
        SELECT
            YEAR(NF.DAT_EMISSAO_NF) AS yr,
            MONTH(NF.DAT_EMISSAO_NF) AS mo,
            ISNULL(NF.COD_CLI, 0) AS cod_cli,
            MAX(CAST(RTRIM(LTRIM(ISNULL(C.NOM_CLI, ''))) AS NVARCHAR(255))) AS nom_cli,
            MAX(CAST(RTRIM(LTRIM(ISNULL(C.CNPJ, ISNULL(C.CPF, '')))) AS NVARCHAR(40))) AS doc_cli,
            SUM(ISNULL(NFI.VLR_LIQUIDO_ITEM, 0) * ISNULL(NFI.QTD_ITENS, 0)) AS vlr_venda,
            SUM(ISNULL(NFI.QTD_ITENS, 0)) AS qtd_venda,
            COUNT(DISTINCT NF.COD_NF) AS nf_count
        FROM NF_ITENS NFI WITH (NOLOCK)
        INNER JOIN NF_MESTRE NF WITH (NOLOCK)
            ON NF.COD_NF = NFI.COD_NF
            AND NF.COD_FILIAL = NFI.COD_FILIAL
            AND NF.COD_EMPRESA = NFI.COD_EMPRESA
        LEFT JOIN CLIENTES C WITH (NOLOCK)
            ON C.COD_CLI = NF.COD_CLI
        WHERE NF.COD_EMPRESA = %s
          AND NF.COD_FILIAL = %s
          AND NF.DAT_EMISSAO_NF >= CONVERT(DATETIME, %s, 120)
          AND NF.DAT_EMISSAO_NF <= CONVERT(DATETIME, %s, 120)
          AND ISNULL(NF.SIT_NF, '') NOT IN ('C', 'CAN')
          AND NFI.COD_NATUREZA IN ({SARGABLE_CFOP_VENDAS})
        GROUP BY YEAR(NF.DAT_EMISSAO_NF), MONTH(NF.DAT_EMISSAO_NF), ISNULL(NF.COD_CLI, 0)
    """
    sales_rows = sql_client.query(sql_sales, (cod_empresa, cod_filial, start_dt, end_dt), max_rows=50000)
    for r in (sales_rows or []):
        yr = int(r.get("yr") or 0)
        mo = int(r.get("mo") or 0)
        cod_cli = int(r.get("cod_cli") or 0)
        if yr <= 0 or mo <= 0:
            continue
        b = _ensure_bucket(
            yr,
            mo,
            cod_cli,
            str(r.get("nom_cli") or "").strip(),
            _clean_doc(r.get("doc_cli")),
        )
        b["gross_sales_value"] += float(r.get("vlr_venda") or 0.0)
        b["gross_sales_qty"] += int(float(r.get("qtd_venda") or 0))
        b["nf_count"] += int(r.get("nf_count") or 0)

    # 2. SELECT de Devoluções de Venda em NF_MESTRE (NF de entrada emitida pela editora) — Somente Leitura
    sql_dev_mestre = f"""
        SELECT
            YEAR(NF.DAT_EMISSAO_NF) AS yr,
            MONTH(NF.DAT_EMISSAO_NF) AS mo,
            ISNULL(NF.COD_CLI, 0) AS cod_cli,
            MAX(CAST(RTRIM(LTRIM(ISNULL(C.NOM_CLI, ''))) AS NVARCHAR(255))) AS nom_cli,
            MAX(CAST(RTRIM(LTRIM(ISNULL(C.CNPJ, ISNULL(C.CPF, '')))) AS NVARCHAR(40))) AS doc_cli,
            SUM(ISNULL(NFI.VLR_LIQUIDO_ITEM, 0) * ISNULL(NFI.QTD_ITENS, 0)) AS vlr_dev,
            SUM(ISNULL(NFI.QTD_ITENS, 0)) AS qtd_dev
        FROM NF_ITENS NFI WITH (NOLOCK)
        INNER JOIN NF_MESTRE NF WITH (NOLOCK)
            ON NF.COD_NF = NFI.COD_NF
            AND NF.COD_FILIAL = NFI.COD_FILIAL
            AND NF.COD_EMPRESA = NFI.COD_EMPRESA
        LEFT JOIN CLIENTES C WITH (NOLOCK)
            ON C.COD_CLI = NF.COD_CLI
        WHERE NF.COD_EMPRESA = %s
          AND NF.COD_FILIAL = %s
          AND NF.DAT_EMISSAO_NF >= CONVERT(DATETIME, %s, 120)
          AND NF.DAT_EMISSAO_NF <= CONVERT(DATETIME, %s, 120)
          AND ISNULL(NF.SIT_NF, '') NOT IN ('C', 'CAN')
          AND NFI.COD_NATUREZA IN ({SARGABLE_CFOP_DEVOLUCOES})
        GROUP BY YEAR(NF.DAT_EMISSAO_NF), MONTH(NF.DAT_EMISSAO_NF), ISNULL(NF.COD_CLI, 0)
    """
    try:
        dev_m_rows = sql_client.query(sql_dev_mestre, (cod_empresa, cod_filial, start_dt, end_dt), max_rows=30000)
        for r in (dev_m_rows or []):
            yr = int(r.get("yr") or 0)
            mo = int(r.get("mo") or 0)
            cod_cli = int(r.get("cod_cli") or 0)
            if yr <= 0 or mo <= 0:
                continue
            b = _ensure_bucket(
                yr,
                mo,
                cod_cli,
                str(r.get("nom_cli") or "").strip(),
                _clean_doc(r.get("doc_cli")),
            )
            b["returns_value"] += float(r.get("vlr_dev") or 0.0)
            b["returns_qty"] += int(float(r.get("qtd_dev") or 0))
    except Exception as e:
        log.warning(f"[DbmReports] Aviso ao consultar devoluções em NF_MESTRE (company={seller_id}): {e}")

    # 3. SELECT de Devoluções de Venda em NF_ENTRADA (NF emitida pelo cliente) — Somente Leitura
    sql_dev_ent = f"""
        SELECT
            YEAR(ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF)) AS yr,
            MONTH(ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF)) AS mo,
            ISNULL(NE.COD_CLI, 0) AS cod_cli,
            MAX(CAST(RTRIM(LTRIM(ISNULL(C.NOM_CLI, ''))) AS NVARCHAR(255))) AS nom_cli,
            MAX(CAST(RTRIM(LTRIM(ISNULL(C.CNPJ, ISNULL(C.CPF, '')))) AS NVARCHAR(40))) AS doc_cli,
            SUM(ISNULL(INF.VLR_LIQUIDO_ITEM, 0) * ISNULL(INF.QTD_ITENS, 0)) AS vlr_dev,
            SUM(ISNULL(INF.QTD_ITENS, 0)) AS qtd_dev
        FROM ITENS_NOTAS_FISCAIS INF WITH (NOLOCK)
        INNER JOIN NF_ENTRADA NE WITH (NOLOCK)
            ON NE.COD_NF_ENTRADA = INF.COD_NF_ENTRADA
            AND NE.COD_FILIAL = INF.COD_FILIAL
            AND NE.COD_EMPRESA = INF.COD_EMPRESA
        LEFT JOIN CLIENTES C WITH (NOLOCK)
            ON C.COD_CLI = NE.COD_CLI
        WHERE NE.COD_EMPRESA = %s
          AND NE.COD_FILIAL = %s
          AND ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) >= CONVERT(DATETIME, %s, 120)
          AND ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) <= CONVERT(DATETIME, %s, 120)
          AND ISNULL(NE.SIT_NF, '') NOT IN ('C', 'CAN')
          AND ISNULL(NE.COD_CLI, 0) > 0
          AND INF.COD_NATUREZA IN ({SARGABLE_CFOP_DEVOLUCOES})
        GROUP BY YEAR(ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF)), MONTH(ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF)), ISNULL(NE.COD_CLI, 0)
    """
    try:
        dev_e_rows = sql_client.query(sql_dev_ent, (cod_empresa, cod_filial, start_dt, end_dt), max_rows=30000)
        for r in (dev_e_rows or []):
            yr = int(r.get("yr") or 0)
            mo = int(r.get("mo") or 0)
            cod_cli = int(r.get("cod_cli") or 0)
            if yr <= 0 or mo <= 0:
                continue
            b = _ensure_bucket(
                yr,
                mo,
                cod_cli,
                str(r.get("nom_cli") or "").strip(),
                _clean_doc(r.get("doc_cli")),
            )
            b["returns_value"] += float(r.get("vlr_dev") or 0.0)
            b["returns_qty"] += int(float(r.get("qtd_dev") or 0))
    except Exception as e:
        log.warning(f"[DbmReports] Aviso ao consultar devoluções em NF_ENTRADA (company={seller_id}): {e}")

    # Determina intervalo YYYY-MM abrangido para limpeza/substituição idempotente no PostgreSQL
    start_ym = start_dt[:7]
    end_ym = end_dt[:7]
    freeze_cutoff = _freeze_cutoff_ym()
    now_utc = datetime.utcnow()

    # Remove snapshots antigos apenas dentro da janela reprocessada (no PostgreSQL local)
    db.query(DbmSalesMonthlySnapshot).filter(
        DbmSalesMonthlySnapshot.company_id == seller_id,
        DbmSalesMonthlySnapshot.year_month >= start_ym,
        DbmSalesMonthlySnapshot.year_month <= end_ym,
    ).delete(synchronize_session=False)
    db.flush()

    new_objects: List[DbmSalesMonthlySnapshot] = []
    frozen_months_count = 0
    months_seen: set[str] = set()

    for (yr, mo, cod_cli), b in agg.items():
        ym = f"{yr:04d}-{mo:02d}"
        months_seen.add(ym)
        gross_v = round(float(b["gross_sales_value"]), 2)
        ret_v = round(float(b["returns_value"]), 2)
        net_v = round(gross_v - ret_v, 2)

        gross_q = int(b["gross_sales_qty"])
        ret_q = int(b["returns_qty"])
        net_q = gross_q - ret_q

        if abs(net_v) < 0.005 and gross_v == 0 and ret_v == 0 and net_q == 0:
            continue

        is_frozen = bool(freeze_past_months and ym < freeze_cutoff)
        if is_frozen:
            frozen_months_count += 1

        new_objects.append(
            DbmSalesMonthlySnapshot(
                company_id=seller_id,
                year_month=ym,
                year=yr,
                month=mo,
                quarter=((mo - 1) // 3) + 1,
                horus_cod_cli=cod_cli,
                horus_client_name=(b["horus_client_name"] or f"Cliente Horus #{cod_cli}")[:255],
                horus_client_doc=(b["horus_client_doc"] or None),
                gross_sales_value=gross_v,
                returns_value=ret_v,
                net_sales_value=net_v,
                gross_sales_qty=gross_q,
                returns_qty=ret_q,
                net_sales_qty=net_q,
                nf_count=int(b["nf_count"]),
                is_frozen=is_frozen,
                synced_at=now_utc,
                created_at=now_utc,
                updated_at=now_utc,
            )
        )

    if new_objects:
        db.bulk_save_objects(new_objects)
    db.commit()

    return {
        "rows_saved": len(new_objects),
        "months_synced": sorted(months_seen, reverse=True),
        "start_ym": start_ym,
        "end_ym": end_ym,
        "freeze_cutoff": freeze_cutoff,
        "synced_at": now_utc.isoformat(),
    }


def _load_enriched_snapshots(
    db: Session,
    seller_id: int,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Lê os snapshots congelados/atuais do PostgreSQL e concilia dinamicamente com crm_customer
    (Grupos, Empresas e SicCode/Segmento) pelo horus_cod_cli e fallback por CNPJ.
    """
    q = db.query(DbmSalesMonthlySnapshot).filter(DbmSalesMonthlySnapshot.company_id == seller_id)
    if start_year:
        q = q.filter(DbmSalesMonthlySnapshot.year >= int(start_year))
    if end_year:
        q = q.filter(DbmSalesMonthlySnapshot.year <= int(end_year))

    snaps = q.order_by(DbmSalesMonthlySnapshot.year.desc(), DbmSalesMonthlySnapshot.month.desc()).all()

    # Carrega mapa vivo de clientes do Cronuz (crm_customer)
    customers = (
        db.query(Customer)
        .options(joinedload(Customer.default_group))
        .filter(Customer.company_id == seller_id)
        .all()
    )
    by_cod_cli: Dict[int, Customer] = {}
    by_doc: Dict[str, Customer] = {}
    for c in customers:
        if c.horus_cod_cli is not None and int(c.horus_cod_cli) > 0:
            by_cod_cli[int(c.horus_cod_cli)] = c
        c_doc = _clean_doc(c.document)
        if c_doc and len(c_doc) >= 11 and c_doc not in by_doc:
            by_doc[c_doc] = c

    records: List[Dict[str, Any]] = []
    years_set: set[int] = set()
    months_set: set[str] = set()
    frozen_months: set[str] = set()
    open_months: set[str] = set()
    last_synced_at: Optional[datetime] = None

    for s in snaps:
        cust = by_cod_cli.get(int(s.horus_cod_cli))
        if not cust and s.horus_client_doc:
            cust = by_doc.get(_clean_doc(s.horus_client_doc))

        company_name = (
            (cust.name or "").strip()
            if cust and (cust.name or "").strip()
            else (s.horus_client_name or f"Cliente Horus #{s.horus_cod_cli}").strip()
        )
        raw_grp = ""
        if cust:
            raw_grp = (
                (cust.group_name or "").strip()
                or (cust.default_group.name.strip() if cust.default_group and cust.default_group.name else "")
            )
        # Se o cliente não pertence a um grupo multi-loja, usa o próprio nome da empresa como grupo (mesmo padrão do Access DBM!)
        group_name = raw_grp if raw_grp else company_name

        segment_name = (
            (cust.segment or "").strip()
            if cust and (cust.segment or "").strip()
            else "Sem SicCode"
        )

        years_set.add(int(s.year))
        months_set.add(s.year_month)
        if s.is_frozen:
            frozen_months.add(s.year_month)
        else:
            open_months.add(s.year_month)
        if s.synced_at and (not last_synced_at or s.synced_at > last_synced_at):
            last_synced_at = s.synced_at

        records.append({
            "ym": s.year_month,  # "2026-11"
            "year": int(s.year),
            "month": int(s.month),
            "quarter": int(s.quarter),
            "cod_cli": int(s.horus_cod_cli),
            "customer_id": cust.id if cust else None,
            "linked_cronuz": cust is not None,
            "company_name": company_name,
            "group_name": group_name,
            "has_explicit_group": bool(raw_grp),
            "segment": segment_name,
            "gross_value": round(float(s.gross_sales_value or 0.0), 2),
            "returns_value": round(float(s.returns_value or 0.0), 2),
            "net_value": round(float(s.net_sales_value or 0.0), 2),
            "gross_qty": int(s.gross_sales_qty or 0),
            "returns_qty": int(s.returns_qty or 0),
            "net_qty": int(s.net_sales_qty or 0),
            "nf_count": int(s.nf_count or 0),
            "is_frozen": bool(s.is_frozen),
        })

    return {
        "company_id": seller_id,
        "records": records,
        "available_years": sorted(years_set, reverse=True),
        "available_months": sorted(months_set, reverse=True),
        "frozen_months_count": len(frozen_months),
        "open_months": sorted(open_months, reverse=True),
        "freeze_cutoff": _freeze_cutoff_ym(),
        "last_synced_at": last_synced_at.isoformat() if last_synced_at else None,
    }


def _build_pivot_matrix(
    records: List[Dict[str, Any]],
    group_by: str = "group",       # 'group' | 'company' | 'segment'
    period: str = "yearly",        # 'monthly' | 'quarterly' | 'yearly'
    metric: str = "value",         # 'value' | 'qty'
    search: Optional[str] = None,
    year_filter: Optional[str] = "ALL",
    months_window: Optional[int] = None,
) -> Tuple[List[str], List[Dict[str, Any]], Dict[str, float]]:
    """
    Gera a matriz pivot (colunas ordenadas da mais recente para a mais antiga + linhas ordenadas
    pela coluna mais recente / total) exatamente como o Access DBM, usada na exportação Excel.
    """
    filtered = records
    if year_filter and str(year_filter).upper() != "ALL" and str(year_filter).isdigit():
        yf = int(year_filter)
        filtered = [r for r in filtered if r["year"] == yf]

    if search and search.strip():
        q_low = search.strip().lower()
        filtered = [
            r for r in filtered
            if q_low in r["group_name"].lower()
            or q_low in r["company_name"].lower()
            or q_low in r["segment"].lower()
            or q_low in str(r["cod_cli"])
        ]

    # Determina chaves de coluna
    def _col_key(r: Dict[str, Any]) -> str:
        if period == "monthly":
            return r["ym"].replace("-", "_")  # Ex: 2026_11 (mesmo formato do Access)
        if period == "quarterly":
            return f"{r['year']}_T{r['quarter']}"
        return str(r["year"])

    def _row_key(r: Dict[str, Any]) -> str:
        if group_by == "company":
            return r["company_name"]
        if group_by == "segment":
            return r["segment"]
        return r["group_name"]

    cols_set = sorted({_col_key(r) for r in filtered}, reverse=True)
    if period == "monthly" and months_window and months_window > 0:
        cols_set = cols_set[:months_window]
    cols_allowed = set(cols_set)

    rows_map: Dict[str, Dict[str, Any]] = {}
    totals_by_col: Dict[str, float] = {c: 0.0 for c in cols_set}
    grand_total = 0.0

    for r in filtered:
        ck = _col_key(r)
        if ck not in cols_allowed:
            continue
        rk = _row_key(r)
        val = float(r["net_value"] if metric == "value" else r["net_qty"])
        if rk not in rows_map:
            rows_map[rk] = {
                "label": rk,
                "cod_cli": r["cod_cli"] if group_by == "company" else None,
                "group_name": r["group_name"] if group_by == "company" else None,
                "segment": r["segment"] if group_by == "company" else None,
                "values": {c: 0.0 for c in cols_set},
                "total": 0.0,
            }
        rows_map[rk]["values"][ck] = round(rows_map[rk]["values"][ck] + val, 2)
        rows_map[rk]["total"] = round(rows_map[rk]["total"] + val, 2)
        totals_by_col[ck] = round(totals_by_col[ck] + val, 2)
        grand_total = round(grand_total + val, 2)

    first_col = cols_set[0] if cols_set else None
    rows_list = list(rows_map.values())
    rows_list.sort(
        key=lambda x: (
            x["values"].get(first_col, 0.0) if first_col else 0.0,
            x["total"],
        ),
        reverse=True,
    )

    for row in rows_list:
        row["share_pct"] = round((row["total"] / grand_total) * 100.0, 2) if grand_total else 0.0
        if len(cols_set) >= 2:
            v_cur = row["values"].get(cols_set[0], 0.0)
            v_prev = row["values"].get(cols_set[1], 0.0)
            if v_prev > 0:
                row["var_pct"] = round(((v_cur - v_prev) / v_prev) * 100.0, 1)
            else:
                row["var_pct"] = None
        else:
            row["var_pct"] = None

    totals_by_col["__TOTAL__"] = grand_total
    return cols_set, rows_list, totals_by_col


# ── Endpoints REST ───────────────────────────────────────────────────────────

@router.get("/sales/data")
def get_dbm_sales_report_data(
    company_id: Optional[int] = Query(None),
    start_year: Optional[int] = Query(None),
    end_year: Optional[int] = Query(None),
    auto_bootstrap: bool = Query(True, description="Se não houver nenhum snapshot ainda, carrega automaticamente desde 2021"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Retorna os dados consolidados por mês/cliente do PostgreSQL (dbm_sales_monthly_snapshot)
    conciliados com Grupos, Empresas e SicCode de crm_customer.
    Super rápido (<30ms) pois não bate no Horus SQL durante a navegação entre visões.
    """
    seller_id = _resolve_seller_id(current_user, company_id)

    has_any = (
        db.query(DbmSalesMonthlySnapshot.id)
        .filter(DbmSalesMonthlySnapshot.company_id == seller_id)
        .first()
        is not None
    )
    bootstrapped = False
    if not has_any and auto_bootstrap:
        try:
            now = datetime.now()
            _sync_horus_sales_window(
                db=db,
                seller_id=seller_id,
                start_dt="2021-01-01 00:00:00",
                end_dt=f"{now.year:04d}-12-31 23:59:59",
                freeze_past_months=True,
            )
            bootstrapped = True
        except Exception as e:
            log.warning(f"[DbmReports] Bootstrap automático não pôde conectar ao Horus SQL (company={seller_id}): {e}")

    data = _load_enriched_snapshots(db, seller_id, start_year=start_year, end_year=end_year)
    data["bootstrapped"] = bootstrapped
    return data


class DbmSalesSyncPayload(BaseModel):
    company_id: Optional[int] = None
    mode: str = "RECENT"  # 'RECENT' (meses abertos ~1s) | 'YEAR' (ano específico) | 'FULL' (desde start_year)
    target_year: Optional[int] = None
    start_year: int = 2021


@router.post("/sales/sync")
def sync_dbm_sales_report(
    payload: DbmSalesSyncPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Sincroniza vendas faturadas menos devoluções do Horus SQL (apenas SELECT WITH (NOLOCK))
    para o snapshot mensal no PostgreSQL:
      - mode='RECENT': atualiza apenas o mês atual + mês anterior (congelando meses fechados).
      - mode='YEAR': recalcula todos os meses de target_year.
      - mode='FULL': recalcula todo o histórico de start_year (padrão 2021) até hoje.
    """
    seller_id = _resolve_seller_id(current_user, payload.company_id)
    now = datetime.now()
    mode_up = str(payload.mode or "RECENT").strip().upper()

    has_any = (
        db.query(DbmSalesMonthlySnapshot.id)
        .filter(DbmSalesMonthlySnapshot.company_id == seller_id)
        .first()
        is not None
    )

    if mode_up == "YEAR" and payload.target_year:
        y = int(payload.target_year)
        start_dt = f"{y:04d}-01-01 00:00:00"
        end_dt = f"{y:04d}-12-31 23:59:59"
        label_msg = f"Ano {y} recalculado e congelado (meses fechados) com sucesso!"
    elif mode_up == "FULL" or not has_any:
        sy = max(2015, int(payload.start_year or 2021))
        start_dt = f"{sy:04d}-01-01 00:00:00"
        end_dt = f"{now.year:04d}-12-31 23:59:59"
        label_msg = f"Histórico completo ({sy} até {now.year}) sincronizado e meses fechados congelados!"
    else:
        start_dt = _open_window_start_date()
        end_dt = f"{now.year:04d}-12-31 23:59:59"
        label_msg = "Vendas recentes (meses abertos) atualizadas em segundos mantendo o histórico congelado!"

    res = _sync_horus_sales_window(
        db=db,
        seller_id=seller_id,
        start_dt=start_dt,
        end_dt=end_dt,
        freeze_past_months=True,
    )
    res["ok"] = True
    res["mode"] = mode_up
    res["message"] = label_msg
    return res


def _write_pivot_sheet(
    ws: Any,
    title_banner: str,
    first_col_label: str,
    cols: List[str],
    rows: List[Dict[str, Any]],
    totals_by_col: Dict[str, float],
    metric: str,
    include_extras: bool = True,
) -> None:
    is_money = metric == "value"
    num_fmt = 'R$ #,##0.00' if is_money else '#,##0'

    title_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    total_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    thin_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    headers = [first_col_label] + cols
    if include_extras:
        headers.extend(["Total Acumulado", "% Part."])
        if len(cols) >= 2:
            headers.append(f"Var. % ({cols[0]} vs {cols[1]})")

    total_col_count = len(headers)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(1, total_col_count))
    t_cell = ws.cell(row=1, column=1, value=title_banner)
    t_cell.fill = title_fill
    t_cell.font = Font(color="FFFFFF", bold=True, size=12)
    t_cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 26

    for idx, h_text in enumerate(headers, start=1):
        c = ws.cell(row=2, column=idx, value=h_text)
        c.fill = header_fill
        c.font = Font(color="FFFFFF", bold=True, size=10)
        c.alignment = Alignment(horizontal="left" if idx == 1 else "right", vertical="center")
        c.border = cell_border
    ws.row_dimensions[2].height = 22

    for r_idx, row in enumerate(rows, start=3):
        vals = [row["label"]] + [row["values"].get(ck, 0.0) for ck in cols]
        if include_extras:
            vals.append(row["total"])
            vals.append(round((row["share_pct"] or 0.0) / 100.0, 4))
            if len(cols) >= 2:
                vals.append(round(row["var_pct"] / 100.0, 4) if row["var_pct"] is not None else None)

        for c_idx, val in enumerate(vals, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.border = cell_border
            if r_idx % 2 == 0:
                cell.fill = zebra_fill
            if c_idx == 1:
                cell.font = Font(bold=True, size=10, color="0F172A")
                cell.alignment = Alignment(horizontal="left", vertical="center")
            elif c_idx <= 1 + len(cols) + (1 if include_extras else 0):
                cell.number_format = num_fmt
                cell.font = Font(bold=(c_idx == 2 + len(cols)), size=10)
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.number_format = "0.0%"
                cell.font = Font(size=10)
                cell.alignment = Alignment(horizontal="right", vertical="center")

    # Linha de Totais
    tot_row_idx = len(rows) + 3
    tot_vals: List[Any] = ["TOTAL GERAL"] + [totals_by_col.get(ck, 0.0) for ck in cols]
    if include_extras:
        tot_vals.append(totals_by_col.get("__TOTAL__", 0.0))
        tot_vals.append(1.0)
        if len(cols) >= 2:
            v0 = totals_by_col.get(cols[0], 0.0)
            v1 = totals_by_col.get(cols[1], 0.0)
            tot_vals.append(round((v0 - v1) / v1, 4) if v1 > 0 else None)

    for c_idx, val in enumerate(tot_vals, start=1):
        cell = ws.cell(row=tot_row_idx, column=c_idx, value=val)
        cell.fill = total_fill
        cell.border = cell_border
        cell.font = Font(bold=True, size=10, color="0F172A")
        if c_idx == 1:
            cell.alignment = Alignment(horizontal="left", vertical="center")
        elif c_idx <= 1 + len(cols) + (1 if include_extras else 0):
            cell.number_format = num_fmt
            cell.alignment = Alignment(horizontal="right", vertical="center")
        else:
            cell.number_format = "0.0%"
            cell.alignment = Alignment(horizontal="right", vertical="center")

    ws.freeze_panes = "B3"
    ws.column_dimensions["A"].width = 36
    for c_idx in range(2, total_col_count + 1):
        ws.column_dimensions[get_column_letter(c_idx)].width = 16


@router.get("/sales/export-excel")
def export_dbm_sales_excel(
    company_id: Optional[int] = Query(None),
    export_mode: str = Query("CURRENT", description="'CURRENT' (visão atual do grid) ou 'FULL_PACK' (pacote com todas as visões)"),
    group_by: str = Query("group"),
    period: str = Query("yearly"),
    metric: str = Query("value"),
    search: Optional[str] = Query(None),
    year_filter: Optional[str] = Query("ALL"),
    months_window: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    seller_id = _resolve_seller_id(current_user, company_id)
    data = _load_enriched_snapshots(db, seller_id)
    records = data["records"]

    wb = openpyxl.Workbook()
    today_str = datetime.now().strftime("%Y-%m-%d")

    if str(export_mode or "CURRENT").upper() == "FULL_PACK":
        specs = [
            ("Grupos_Anual_R$", "Análise de Vendas Acumulado — Grupos (Anual - R$)", "Grupos", "group", "yearly", "value", None),
            ("Empresas_Anual_R$", "Análise de Vendas Acumulado — Empresas (Anual - R$)", "Empresas", "company", "yearly", "value", None),
            ("SicCode_Anual_R$", "Análise de Vendas Acumulado — SicCode/Segmento (Anual - R$)", "SicCode / Segmento", "segment", "yearly", "value", None),
            ("Grupos_Mensal_R$", "Análise de Vendas Acumulado — Grupos (Últimos 24 Meses - R$)", "Grupos", "group", "monthly", "value", 24),
            ("Empresas_Mensal_R$", "Análise de Vendas Acumulado — Empresas (Últimos 24 Meses - R$)", "Empresas", "company", "monthly", "value", 24),
            ("Grupos_Anual_Qtde", "Análise de Vendas Acumulado — Grupos (Anual - Quantidade)", "Grupos", "group", "yearly", "qty", None),
        ]
        for idx, (sheet_name, banner, col_lbl, gb, per, met, mw) in enumerate(specs):
            ws = wb.active if idx == 0 else wb.create_sheet(title=sheet_name)
            ws.title = sheet_name
            cols, rows, totals = _build_pivot_matrix(
                records=records,
                group_by=gb,
                period=per,
                metric=met,
                search=search,
                year_filter="ALL",
                months_window=mw,
            )
            _write_pivot_sheet(ws, banner, col_lbl, cols, rows, totals, met, include_extras=True)
        fname = f"DBM_Analise_Vendas_Pacote_Gerencial_{today_str}.xlsx"
    else:
        ws = wb.active
        lbl_map = {"group": "Grupos", "company": "Empresas", "segment": "SicCode / Segmento"}
        per_map = {"monthly": "Mensal", "quarterly": "Trimestral", "yearly": "Anual"}
        met_map = {"value": "Valor Líquido (R$)", "qty": "Quantidade (Un.)"}
        first_lbl = lbl_map.get(group_by, "Grupos")
        per_lbl = per_map.get(period, "Anual")
        met_lbl = met_map.get(metric, "Valor Líquido (R$)")
        ws.title = f"{first_lbl[:12]}_{per_lbl}"[:31]
        cols, rows, totals = _build_pivot_matrix(
            records=records,
            group_by=group_by,
            period=period,
            metric=metric,
            search=search,
            year_filter=year_filter,
            months_window=months_window,
        )
        banner = f"DBM Análise de Vendas Acumulado — {first_lbl} • {per_lbl} • {met_lbl}"
        _write_pivot_sheet(ws, banner, first_lbl, cols, rows, totals, metric, include_extras=True)
        fname = f"DBM_Vendas_{group_by}_{period}_{metric}_{today_str}.xlsx"

    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


_PT_MONTH_ABBR = [
    "", "Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
    "Jul", "Ago", "Set", "Out", "Nov", "Dez",
]


def _write_annual_matrix_sheet(
    ws: Any,
    title_banner: str,
    first_col_label: str,
    month_headers: List[str],
    rows: List[Dict[str, Any]],
    metric: str,
) -> None:
    is_money = metric == "value"
    num_fmt = 'R$ #,##0.00' if is_money else '#,##0'

    title_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    total_col_fill = PatternFill(start_color="EEF2FF", end_color="EEF2FF", fill_type="solid")
    footer_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    thin_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    headers = [first_col_label, "TOTAL"] + month_headers + ["Média Mensal"]
    total_cols = len(headers)

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=total_cols)
    t_cell = ws.cell(row=1, column=1, value=title_banner)
    t_cell.fill = title_fill
    t_cell.font = Font(color="FFFFFF", bold=True, size=12)
    t_cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 26

    for c_idx, h_text in enumerate(headers, start=1):
        c = ws.cell(row=2, column=c_idx, value=h_text)
        c.fill = header_fill
        c.font = Font(color="FFFFFF", bold=True, size=10)
        c.alignment = Alignment(horizontal="left" if c_idx == 1 else "right", vertical="center")
        c.border = cell_border
    ws.row_dimensions[2].height = 22

    slot_totals = [0.0] * 12
    grand_total = 0.0

    for r_idx, row in enumerate(rows, start=3):
        slots = row["slots"]  # list of 12 floats (or None)
        row_total = round(sum(v for v in slots if v is not None), 2)
        filled_months = sum(1 for v in slots if v is not None and abs(v) > 0.005)
        avg_val = round(row_total / filled_months, 2) if filled_months > 0 else 0.0
        grand_total = round(grand_total + row_total, 2)

        vals: List[Any] = [row["label"], row_total]
        for s_i, sv in enumerate(slots):
            if sv is not None and abs(sv) > 0.005:
                vals.append(round(sv, 2))
                slot_totals[s_i] = round(slot_totals[s_i] + sv, 2)
            else:
                vals.append(None)
        vals.append(avg_val)

        for c_idx, val in enumerate(vals, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.border = cell_border
            if c_idx == 2:
                cell.fill = total_col_fill
            elif r_idx % 2 == 0:
                cell.fill = zebra_fill

            if c_idx == 1:
                cell.font = Font(bold=True, size=10, color="0F172A")
                cell.alignment = Alignment(horizontal="left", vertical="center")
            else:
                cell.number_format = num_fmt
                cell.font = Font(bold=(c_idx == 2), size=10)
                cell.alignment = Alignment(horizontal="right", vertical="center")

    # Linha de Total Geral
    tot_r = len(rows) + 3
    tot_vals: List[Any] = ["TOTAL GERAL", grand_total] + [round(v, 2) for v in slot_totals] + [
        round(grand_total / max(1, len(rows)), 2) if rows else 0.0
    ]
    for c_idx, val in enumerate(tot_vals, start=1):
        cell = ws.cell(row=tot_r, column=c_idx, value=val)
        cell.fill = footer_fill
        cell.border = cell_border
        cell.font = Font(bold=True, size=10, color="0F172A")
        if c_idx == 1:
            cell.alignment = Alignment(horizontal="left", vertical="center")
        else:
            cell.number_format = num_fmt
            cell.alignment = Alignment(horizontal="right", vertical="center")

    ws.freeze_panes = "C3"
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 18
    for c_idx in range(3, total_cols + 1):
        ws.column_dimensions[get_column_letter(c_idx)].width = 15


@router.get("/annual/export-excel")
def export_dbm_annual_cycles_excel(
    company_id: Optional[int] = Query(None),
    cycle_start_month: int = Query(7, ge=1, le=12, description="Mês inicial do ciclo de 12 meses (padrão 7 = Julho)"),
    group_filter: Optional[str] = Query(None),
    segment_filter: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Exporta planilha gerencial Excel de Vendas Anuais com 4 abas:
    - Ciclos (12 meses sequenciais a partir de cycle_start_month, padrão Julho) — R$ e Qtde
    - Ano Civil (Jan a Dez) — R$ e Qtde
    """
    seller_id = _resolve_seller_id(current_user, company_id)
    data = _load_enriched_snapshots(db, seller_id)
    records = data["records"]

    if group_filter and group_filter.strip() and group_filter.strip().upper() != "ALL":
        gf = group_filter.strip().lower()
        records = [r for r in records if r["group_name"].lower() == gf]
    if segment_filter and segment_filter.strip() and segment_filter.strip().upper() != "ALL":
        sf = segment_filter.strip().lower()
        records = [r for r in records if r["segment"].lower() == sf]

    # Agrega por (year, month)
    ym_agg: Dict[Tuple[int, int], Dict[str, float]] = {}
    for r in records:
        k = (int(r["year"]), int(r["month"]))
        if k not in ym_agg:
            ym_agg[k] = {"value": 0.0, "qty": 0.0}
        ym_agg[k]["value"] += float(r["net_value"] or 0.0)
        ym_agg[k]["qty"] += float(r["net_qty"] or 0.0)

    m_start = max(1, min(12, int(cycle_start_month)))
    cycle_month_nums = [((m_start - 1 + i) % 12) + 1 for i in range(12)]
    cycle_headers = [f"{i + 1:02d}_{_PT_MONTH_ABBR[m]}" for i, m in enumerate(cycle_month_nums)]
    cal_headers = [f"{m:02d}_{_PT_MONTH_ABBR[m]}" for m in range(1, 13)]

    def _build_rows(mode: str, metric: str) -> List[Dict[str, Any]]:
        buckets: Dict[int, List[Optional[float]]] = {}
        for (yr, mo), vals in ym_agg.items():
            v = vals[metric]
            if mode == "cycle":
                if m_start == 1:
                    c_yr = yr
                    slot = mo - 1
                elif mo >= m_start:
                    c_yr = yr
                    slot = mo - m_start
                else:
                    c_yr = yr - 1
                    slot = (12 - m_start) + mo
            else:
                c_yr = yr
                slot = mo - 1

            if c_yr not in buckets:
                buckets[c_yr] = [None] * 12
            buckets[c_yr][slot] = round((buckets[c_yr][slot] or 0.0) + v, 2)

        out: List[Dict[str, Any]] = []
        for yr in sorted(buckets.keys(), reverse=True):
            slots = buckets[yr]
            if not any(x is not None and abs(x) > 0.005 for x in slots):
                continue
            lbl = (
                f"{yr}/{str(yr + 1)[-2:]}"
                if (mode == "cycle" and m_start > 1)
                else str(yr)
            )
            out.append({"year": yr, "label": lbl, "slots": slots})
        return out

    scope_suffix = ""
    if group_filter and group_filter.strip().upper() != "ALL":
        scope_suffix += f" • Grupo: {group_filter.strip()}"
    if segment_filter and segment_filter.strip().upper() != "ALL":
        scope_suffix += f" • SicCode: {segment_filter.strip()}"

    start_abbr = _PT_MONTH_ABBR[m_start]
    end_abbr = _PT_MONTH_ABBR[cycle_month_nums[-1]]

    wb = openpyxl.Workbook()
    sheets_spec = [
        (
            "Ciclos_Vendas_R$",
            f"Vendas Anuais por Ciclo ({start_abbr} a {end_abbr}) — Valor Líquido (R$){scope_suffix}",
            "Ciclo",
            cycle_headers,
            _build_rows("cycle", "value"),
            "value",
        ),
        (
            "Ano_Civil_Vendas_R$",
            f"Vendas Anuais (Ano Civil Jan–Dez) — Valor Líquido (R$){scope_suffix}",
            "Ano",
            cal_headers,
            _build_rows("calendar", "value"),
            "value",
        ),
        (
            "Ciclos_Livros_Qtde",
            f"Vendas Anuais por Ciclo ({start_abbr} a {end_abbr}) — Livros (Qtde){scope_suffix}",
            "Ciclo",
            cycle_headers,
            _build_rows("cycle", "qty"),
            "qty",
        ),
        (
            "Ano_Civil_Livros_Qtde",
            f"Vendas Anuais (Ano Civil Jan–Dez) — Livros (Qtde){scope_suffix}",
            "Ano",
            cal_headers,
            _build_rows("calendar", "qty"),
            "qty",
        ),
    ]

    for idx, (s_name, banner, col_lbl, hdrs, rws, met) in enumerate(sheets_spec):
        ws = wb.active if idx == 0 else wb.create_sheet(title=s_name)
        ws.title = s_name
        _write_annual_matrix_sheet(ws, banner, col_lbl, hdrs, rws, met)

    today_str = datetime.now().strftime("%Y-%m-%d")
    fname = f"DBM_Vendas_Anuais_Ciclos_{start_abbr}_{end_abbr}_{today_str}.xlsx"

    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
