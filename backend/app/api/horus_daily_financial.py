"""
horus_daily_financial.py
------------------------
API do Módulo "Financeiro do Dia — Horus Direct (Contas a Receber × Contas a Pagar)".

Permite visualizar em um único painel de alta performance tudo o que há para
RECEBER e para PAGAR no dia (ou período escolhido) diretamente do SQL Server do Horus ERP:
  - Contas a Receber (`LANCTOS_CRECEBER` + `LANCTOS_CRECEBERA` + `CLIENTES` + `FORMA_PAGTO` + `NF_MESTRE` + `BBANCOS`)
  - Contas a Pagar (`LANCTOS_CPAGAR_GERAL` + `FORNECEDORES_GERAL` + `DEPARTAMENTOS_GERAL` + `CENTRO_CUSTOS_GERAL` + `DESPESAGRP_GERAL` + `DESPESAS_GERAL` + `FORMA_PAGTO` + `BBANCOS`)
  - Indicador rápido de títulos vencidos anteriores (Atrasados Acumulados) com opção de 1 clique para incluir na visão
  - Resumos instantâneos por Forma de Pagamento, Filial e Grupo de Despesa
  - Exportação Excel (.xlsx) multi-aba formatada (Resumo + A Receber + A Pagar)

Diretrizes Arquiteturais:
- 100% READ-ONLY (`SELECT` + `WITH (NOLOCK)` + parâmetros `%s`) — sem risco de lock no Horus ERP.
- Respeita `horus_legacy_pagination` (`ROW_NUMBER()` vs `OFFSET/FETCH`).
- Multi-filial via `/logistics/branches` (`SellerBranch`) com fallback para `horus_sql_cod_empresa`/`horus_sql_cod_filial`.
- Fuso horário oficial de Brasília (`America/Sao_Paulo` / `UTC-3`).
- Governança via `cmp_settings.horus_sql_feature_financeiro_dia` (habilitado no Master).
- Transparência total de erros (Regra 12): nunca silencia falhas de conexão/SQL retornando lista vazia.
"""

from __future__ import annotations

import io
import logging
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError
from app.models.company_settings import CompanySettings
from app.models.horus_daily_financial_audit import HorusDailyFinancialAudit
from app.models.seller_branch import SellerBranch

logger = logging.getLogger("cronuz.horus_daily_financial")

router = APIRouter(prefix="/horus-direct/daily-financial", tags=["horus-daily-financial"])

BRT_TZ = timezone(timedelta(hours=-3))

# Cache em memória das colunas reais de bancos por seller (evita divergências DESC_BANCO vs NOM_BANCO entre versões do Horus)
_BANK_SCHEMA_CACHE: Dict[int, Dict[str, Any]] = {}
_BANK_SCHEMA_TTL_SECONDS = 1800


def _resolve_bank_schema_cols(sql_client: HorusSQLClient, company_id: int) -> Dict[str, Optional[str]]:
    """
    Detecta automaticamente os nomes reais das colunas de `BBANCOS`, `BAGENCIAS` e `BCONTAC_GERAL`
    no SQL Server do seller (ex.: `DESC_BANCO` vs `NOM_BANCO`, `DESC_AGENCIA` vs `NOM_AGENCIA`,
    `NRO_CONTAC` vs `NUM_CONTAC`). Resultado fica em cache em memória por 30 minutos.
    """
    now = time.time()
    cached = _BANK_SCHEMA_CACHE.get(company_id)
    if cached and (now - cached["ts"]) < _BANK_SCHEMA_TTL_SECONDS:
        return cached["cols"]

    cols_by_table: Dict[str, set] = defaultdict(set)
    try:
        meta_rows = sql_client.query(
            """
            SELECT UPPER(TABLE_NAME) AS TBL, UPPER(COLUMN_NAME) AS COL
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE UPPER(TABLE_NAME) IN ('BBANCOS', 'BAGENCIAS', 'BCONTAC_GERAL')
            """,
            max_rows=500,
        )
        for r in meta_rows:
            tbl = str(r.get("TBL") or "").strip().upper()
            col = str(r.get("COL") or "").strip().upper()
            if tbl and col:
                cols_by_table[tbl].add(col)
    except Exception as exc:
        logger.warning("[DailyFinancial] Aviso ao inspecionar INFORMATION_SCHEMA para bancos company=%s: %s", company_id, exc)

    def _pick(table: str, candidates: Tuple[str, ...]) -> Optional[str]:
        avail = cols_by_table.get(table, set())
        for c in candidates:
            if c in avail:
                return c
        return None

    resolved = {
        "bank_name_col": _pick("BBANCOS", ("DESC_BANCO", "NOM_BANCO", "NOME_BANCO", "RAZAO_BANCO")),
        "agency_name_col": _pick("BAGENCIAS", ("DESC_AGENCIA", "NOM_AGENCIA", "NOME_AGENCIA")),
        "account_num_col": _pick("BCONTAC_GERAL", ("NRO_CONTAC", "NUM_CONTAC", "COD_CONTAC")),
        "account_desc_col": _pick("BCONTAC_GERAL", ("DESC_CONTAC", "NOM_CONTAC", "NOME_CONTAC")),
    }
    _BANK_SCHEMA_CACHE[company_id] = {"ts": now, "cols": resolved}
    return resolved


def _sql_bank_name_expr(bank_name_col: Optional[str], alias: str = "BB") -> str:
    if bank_name_col:
        return f"CAST(RTRIM(LTRIM(ISNULL(NULLIF({alias}.{bank_name_col}, ''), N''))) AS NVARCHAR(160))"
    return "CAST(N'' AS NVARCHAR(160))"


# ── Helpers de Contexto, Datas e Filiais ─────────────────────────────────────

def _today_brt_iso() -> str:
    return datetime.now(BRT_TZ).strftime("%Y-%m-%d")


def _validate_iso_date(raw: Optional[str], default_iso: str, field_name: str) -> str:
    val = (raw or "").strip() or default_iso
    try:
        datetime.strptime(val, "%Y-%m-%d")
        return val
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=f"Campo '{field_name}' inválido ('{val}'). Utilize o formato YYYY-MM-DD.",
        )


def _extract_user_info(current_user: Any) -> Tuple[Optional[int], bool, Optional[int]]:
    if isinstance(current_user, dict):
        is_master = str(current_user.get("type") or "").upper() == "MASTER"
        user_id = current_user.get("id")
        comp_id = current_user.get("company_id")
    else:
        u_type = getattr(current_user, "type", "")
        type_str = u_type.value if hasattr(u_type, "value") else str(u_type)
        is_master = str(type_str).upper() == "MASTER"
        user_id = getattr(current_user, "id", None)
        comp_id = getattr(current_user, "company_id", None)
    return (int(user_id) if user_id else None, is_master, int(comp_id) if comp_id else None)


def _extract_user_profile(current_user: Any) -> Dict[str, Any]:
    uid, is_master, cid = _extract_user_info(current_user)
    if isinstance(current_user, dict):
        name = str(current_user.get("name") or current_user.get("full_name") or "").strip()
        email = str(current_user.get("email") or "").strip()
        allowed = current_user.get("allowed_modules")
    else:
        name = str(getattr(current_user, "name", None) or getattr(current_user, "full_name", None) or "").strip()
        email = str(getattr(current_user, "email", None) or "").strip()
        allowed = getattr(current_user, "allowed_modules", None)

    allowed_set = set(str(x).strip() for x in allowed) if isinstance(allowed, list) else set()
    has_restricted = (not is_master) and isinstance(allowed, list) and len(allowed) > 0

    if is_master or not has_restricted:
        can_view = True
        can_settle = True
        can_edit = True
    else:
        can_settle = "horus_financeiro_dia_baixar" in allowed_set
        can_edit = "horus_financeiro_dia_editar" in allowed_set
        can_view = (
            "horus_financeiro_dia" in allowed_set
            or "horus_sql" in allowed_set
            or can_settle
            or can_edit
        )

    return {
        "user_id": uid,
        "user_name": name or email or "Operador",
        "user_email": email,
        "is_master": is_master,
        "company_id": cid,
        "permissions": {
            "can_view": can_view,
            "can_settle": can_settle,
            "can_edit": can_edit,
        },
    }


def _assert_permission(profile: Dict[str, Any], required: Literal["view", "settle", "edit"]) -> None:
    perms = profile.get("permissions") or {}
    if required == "view" and not perms.get("can_view"):
        raise HTTPException(
            status_code=403,
            detail="Seu usuário não possui privilégio para visualizar o Financeiro do Dia. Solicite ao administrador a permissão 'Financeiro do Dia — Visualizar'.",
        )
    if required == "settle" and not perms.get("can_settle"):
        raise HTTPException(
            status_code=403,
            detail="Seu usuário não possui privilégio para baixar títulos no Horus. Solicite ao administrador a permissão 'Financeiro do Dia — Baixar Títulos'.",
        )
    if required == "edit" and not perms.get("can_edit"):
        raise HTTPException(
            status_code=403,
            detail="Seu usuário não possui privilégio para alterar lançamentos no Horus. Solicite ao administrador a permissão 'Financeiro do Dia — Alterar Lançamentos'.",
        )


def _record_audit_log(
    db: Session,
    *,
    company_id: int,
    profile: Dict[str, Any],
    action: Literal["SETTLE", "EDIT"],
    tipo: Literal["PAGAR", "RECEBER"],
    cod_empresa: int,
    cod_filial: int,
    nro_lancamento: int,
    cod_parcela: int = 1,
    parceiro_nome: str = "",
    nro_documento: str = "",
    reason: Optional[str] = None,
    before_data: Optional[Dict[str, Any]] = None,
    after_data: Optional[Dict[str, Any]] = None,
    changes: Optional[List[Dict[str, Any]]] = None,
) -> HorusDailyFinancialAudit:
    entry = HorusDailyFinancialAudit(
        company_id=int(company_id),
        user_id=profile.get("user_id"),
        user_name=str(profile.get("user_name") or "")[:200],
        user_email=str(profile.get("user_email") or "")[:200],
        action=action,
        tipo=tipo,
        cod_empresa=int(cod_empresa),
        cod_filial=int(cod_filial),
        nro_lancamento=int(nro_lancamento),
        cod_parcela=int(cod_parcela or 1),
        parceiro_nome=str(parceiro_nome or "")[:255],
        nro_documento=str(nro_documento or "")[:80],
        reason=(reason or "").strip()[:500] or None,
        before_json=before_data,
        after_json=after_data,
        changes_json=changes or [],
        created_at=datetime.now(BRT_TZ),
    )
    db.add(entry)
    return entry


def _resolve_company_id(current_user: Any, company_id: Optional[int] = None) -> int:
    _, is_master, user_cid = _extract_user_info(current_user)
    if is_master and company_id:
        return int(company_id)
    if user_cid:
        return int(user_cid)
    if company_id:
        return int(company_id)
    raise HTTPException(
        status_code=400,
        detail="Empresa (Seller) não identificada para consultar o Financeiro do Dia.",
    )


def _assert_feature_access(db: Session, company_id: int, is_master: bool) -> CompanySettings:
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    if not settings:
        raise HTTPException(status_code=404, detail="Configurações da empresa não encontradas.")
    if not is_master and not getattr(settings, "horus_sql_feature_financeiro_dia", False):
        raise HTTPException(
            status_code=403,
            detail=(
                "O módulo 'Financeiro do Dia (Horus Direct)' não está habilitado para esta empresa. "
                "Solicite a ativação no Painel Master em Módulos > Horus SQL Direct."
            ),
        )
    return settings


def _parse_int(val: Any, default: int = 0) -> int:
    if val is None:
        return default
    s = str(val).strip()
    if s.lstrip("-").isdigit():
        return int(s)
    try:
        return int(float(s))
    except Exception:
        return default


def _sql_escape_nstr(text: str) -> str:
    return (text or "").replace("'", "''")


def _load_seller_branches(
    db: Session,
    company_id: int,
    settings: CompanySettings,
    is_master: bool = False,
    current_user: Any = None,
) -> List[Dict[str, Any]]:
    from app.core.user_scope import filter_branches_for_user
    rows = (
        db.query(SellerBranch)
        .filter(SellerBranch.company_id == company_id, SellerBranch.active == True)
        .order_by(SellerBranch.id.asc())
        .all()
    )
    had_company_rows = len(rows) > 0
    if current_user is not None:
        rows = filter_branches_for_user(rows, current_user)
    branches: List[Dict[str, Any]] = []
    for b in rows:
        emp = _parse_int(b.cod_empresa, 1)
        fil = _parse_int(b.cod_filial, 1)
        nome_clean = (b.nome or f"Filial {fil}").strip()
        tech_label = f"{nome_clean} (Emp {emp} • Fil {fil})"
        branches.append(
            {
                "id": int(b.id),
                "nome": nome_clean,
                "cnpj": b.cnpj or "",
                "cod_empresa": emp,
                "cod_filial": fil,
                "label": tech_label if is_master else nome_clean,
                "technical_label": tech_label,
            }
        )

    if not branches and not had_company_rows:
        emp = 1
        fil = 1
        for cand_e in (settings.horus_sql_cod_empresa, settings.horus_company):
            if cand_e and str(cand_e).strip().isdigit():
                emp = int(str(cand_e).strip())
                break
        for cand_f in (settings.horus_sql_cod_filial, settings.horus_branch):
            if cand_f and str(cand_f).strip().isdigit():
                fil = int(str(cand_f).strip())
                break
        nome_clean = "Filial Principal"
        tech_label = f"Filial Principal (Emp {emp} • Fil {fil})"
        branches.append(
            {
                "id": 0,
                "nome": nome_clean,
                "cnpj": "",
                "cod_empresa": emp,
                "cod_filial": fil,
                "label": tech_label if is_master else nome_clean,
                "technical_label": tech_label,
            }
        )
    return branches


def _select_target_branches(
    all_branches: List[Dict[str, Any]],
    branch_ids_raw: Optional[str],
) -> List[Dict[str, Any]]:
    if not branch_ids_raw or not branch_ids_raw.strip():
        return all_branches
    wanted = set()
    for part in branch_ids_raw.split(","):
        p = part.strip()
        if p.lstrip("-").isdigit():
            wanted.add(int(p))
    if not wanted:
        return all_branches
    selected = [b for b in all_branches if b["id"] in wanted]
    return selected if selected else all_branches


def _build_branches_cte(target_branches: List[Dict[str, Any]]) -> str:
    parts = []
    for b in target_branches:
        bid = int(b["id"])
        emp = int(b["cod_empresa"])
        fil = int(b["cod_filial"])
        bname = _sql_escape_nstr(str(b["nome"])[:120])
        parts.append(
            f"SELECT {bid} AS branch_id, N'{bname}' AS filial_nome, {emp} AS cod_empresa, {fil} AS cod_filial"
        )
    return "SelectedBranches AS (\n        " + "\n        UNION ALL\n        ".join(parts) + "\n    )"


def _format_iso_date_val(val: Any) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, date):
        return val.strftime("%Y-%m-%d")
    s = str(val).strip()
    if not s:
        return None
    return s[:10]


def _safe_float(val: Any) -> float:
    if val is None:
        return 0.0
    try:
        return round(float(val), 2)
    except Exception:
        return 0.0


def _wrap_paginated_query(
    cte_sql: str,
    select_cols: str,
    order_by_sql: str,
    limit_rows: int,
    legacy_pagination: bool,
) -> Tuple[str, str]:
    """
    Aplica limite seguro respeitando a configuração `horus_legacy_pagination` do seller.
    """
    fetch_n = limit_rows + 1  # +1 para detectar truncamento sem precisar de COUNT(*) extra
    if legacy_pagination:
        sql = f"""{cte_sql},
    Paged AS (
        SELECT
            {select_cols},
            ROW_NUMBER() OVER (ORDER BY {order_by_sql}) AS _rn
        FROM BaseRows B
    )
    SELECT *
    FROM Paged
    WHERE _rn <= {fetch_n}
    ORDER BY _rn ASC
    """
        return sql, "ROW_NUMBER() (horus_legacy_pagination=True)"
    else:
        sql = f"""{cte_sql}
    SELECT
        {select_cols}
    FROM BaseRows B
    ORDER BY {order_by_sql}
    OFFSET 0 ROWS
    FETCH NEXT {fetch_n} ROWS ONLY
    """
        return sql, "OFFSET/FETCH (SQL Server Moderno)"


# ── Builders de Queries T-SQL READ-ONLY ──────────────────────────────────────

def _build_receivables_query(
    target_branches: List[Dict[str, Any]],
    date_from: str,
    date_to: str,
    today_iso: str,
    date_basis: Literal["VENCIMENTO", "CAIXA", "PAGAMENTO"],
    status: Literal["TODOS", "ABERTO", "PAGO"],
    include_overdue: bool,
    search: Optional[str],
    limit_rows: int,
    legacy_pagination: bool,
    bank_name_col: Optional[str] = "DESC_BANCO",
) -> Tuple[str, Tuple[Any, ...], str]:
    cte_branches = _build_branches_cte(target_branches)
    bank_name_expr = _sql_bank_name_expr(bank_name_col, "BB")
    dt_from = f"{date_from} 00:00:00"
    dt_to = f"{date_to} 23:59:59"

    # Parâmetros do SELECT (today_iso usado 3x no SELECT para status/dias_atraso/is_overdue_carryover)
    select_params: List[Any] = [today_iso, today_iso, today_iso, date_from]
    where_parts: List[str] = ["ISNULL(LR.STA_LANCTO_CRECEBER, '') NOT IN ('C', 'CA', 'CAN')"]
    where_params: List[Any] = []

    if status == "ABERTO":
        where_parts.append("LR.STA_LANCTO_CRECEBER = 'AB'")
    elif status == "PAGO":
        where_parts.append("LR.STA_LANCTO_CRECEBER = 'PG'")

    # Critério de data
    if date_basis == "PAGAMENTO":
        where_parts.append("LR.STA_LANCTO_CRECEBER = 'PG'")
        where_parts.append("LR.DAT_PAGTO_CRECEBER >= CONVERT(DATETIME, %s, 120)")
        where_parts.append("LR.DAT_PAGTO_CRECEBER <= CONVERT(DATETIME, %s, 120)")
        where_params.extend([dt_from, dt_to])
    elif date_basis == "CAIXA":
        if include_overdue and status != "PAGO":
            where_parts.append(
                "("
                "(LR.STA_LANCTO_CRECEBER = 'PG' AND LR.DAT_PAGTO_CRECEBER IS NOT NULL "
                " AND LR.DAT_PAGTO_CRECEBER >= CONVERT(DATETIME, %s, 120) "
                " AND LR.DAT_PAGTO_CRECEBER <= CONVERT(DATETIME, %s, 120)) "
                "OR "
                "((LR.STA_LANCTO_CRECEBER <> 'PG' OR LR.DAT_PAGTO_CRECEBER IS NULL) "
                " AND LR.DAT_VENC_CRECEBER <= CONVERT(DATETIME, %s, 120))"
                ")"
            )
            where_params.extend([dt_from, dt_to, dt_to])
        else:
            where_parts.append(
                "("
                "(LR.STA_LANCTO_CRECEBER = 'PG' AND LR.DAT_PAGTO_CRECEBER IS NOT NULL "
                " AND LR.DAT_PAGTO_CRECEBER >= CONVERT(DATETIME, %s, 120) "
                " AND LR.DAT_PAGTO_CRECEBER <= CONVERT(DATETIME, %s, 120)) "
                "OR "
                "((LR.STA_LANCTO_CRECEBER <> 'PG' OR LR.DAT_PAGTO_CRECEBER IS NULL) "
                " AND LR.DAT_VENC_CRECEBER >= CONVERT(DATETIME, %s, 120) "
                " AND LR.DAT_VENC_CRECEBER <= CONVERT(DATETIME, %s, 120))"
                ")"
            )
            where_params.extend([dt_from, dt_to, dt_from, dt_to])
    else:
        # VENCIMENTO (padrão)
        if include_overdue and status != "PAGO":
            where_parts.append(
                "("
                "(LR.DAT_VENC_CRECEBER >= CONVERT(DATETIME, %s, 120) "
                " AND LR.DAT_VENC_CRECEBER <= CONVERT(DATETIME, %s, 120)) "
                "OR "
                "(LR.STA_LANCTO_CRECEBER = 'AB' AND LR.DAT_VENC_CRECEBER < CONVERT(DATETIME, %s, 120))"
                ")"
            )
            where_params.extend([dt_from, dt_to, dt_from])
        else:
            where_parts.append("LR.DAT_VENC_CRECEBER >= CONVERT(DATETIME, %s, 120)")
            where_parts.append("LR.DAT_VENC_CRECEBER <= CONVERT(DATETIME, %s, 120)")
            where_params.extend([dt_from, dt_to])

    search_clean = (search or "").strip()
    if search_clean:
        like_val = f"%{search_clean}%"
        where_parts.append(
            "("
            "ISNULL(C.NOM_CLI, '') LIKE %s "
            "OR ISNULL(C.CNPJ, '') LIKE %s "
            "OR ISNULL(C.CPF, '') LIKE %s "
            "OR CAST(LR.NRO_LANCTO_CRECEBER AS VARCHAR(30)) LIKE %s "
            "OR CAST(ISNULL(NF.NRO_NOTA_FISCAL, ISNULL(LR.COD_NF, 0)) AS VARCHAR(30)) LIKE %s "
            "OR ISNULL(LR.OBS_CRECEBER, '') LIKE %s "
            "OR ISNULL(FP.NOM_FORMA, '') LIKE %s"
            ")"
        )
        where_params.extend([like_val] * 7)

    cte_sql = f""";WITH {cte_branches},
    BaseRows AS (
        SELECT
            SB.branch_id,
            SB.filial_nome,
            LR.COD_EMPRESA AS cod_empresa,
            LR.COD_FILIAL AS cod_filial,
            LR.NRO_LANCTO_CRECEBER AS nro_lancamento,
            ISNULL(PA.COD_PARCELA, 1) AS cod_parcela,
            ISNULL(LR.COD_PED_VENDA, 0) AS cod_pedido,
            ISNULL(LR.COD_BORDERO, 0) AS cod_bordero,
            CAST(RTRIM(LTRIM(ISNULL(CAST(NF.NRO_NOTA_FISCAL AS VARCHAR(40)), ISNULL(CAST(LR.COD_NF AS VARCHAR(40)), '')))) AS NVARCHAR(40)) AS nro_nf,
            CAST(CASE
                WHEN ISNULL(LR.COD_NF, 0) > 0 OR ISNULL(LR.COD_PED_VENDA, 0) > 0 THEN N'VENDA (NF)'
                ELSE N'LANÇAMENTO MANUAL'
            END AS NVARCHAR(40)) AS origem,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(FP.NOM_FORMA, ''), N'(SEM FORMA)'))) AS NVARCHAR(160)) AS forma_pagto,
            ISNULL(PA.COD_FORMA, 0) AS cod_forma,
            ISNULL(PA.COD_BANCO, 0) AS cod_banco,
            ISNULL(PA.COD_AGENCIA, 0) AS cod_agencia,
            ISNULL(PA.COD_CONTAC, 0) AS cod_contac,
            CAST(RTRIM(LTRIM(ISNULL(PA.NRO_CARTEIRA, ''))) AS NVARCHAR(30)) AS nro_carteira,
            {bank_name_expr} AS banco_nome,
            ISNULL(LR.COD_CLI, 0) AS cod_cli,
            CAST(RTRIM(LTRIM(ISNULL(C.NOM_CLI, N'(CLIENTE NÃO IDENTIFICADO)'))) AS NVARCHAR(255)) AS parceiro_nome,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(C.CNPJ, ''), ISNULL(C.CPF, '')))) AS NVARCHAR(40)) AS parceiro_documento,
            CAST(RTRIM(LTRIM(ISNULL(LR.OBS_CRECEBER, ''))) AS NVARCHAR(400)) AS observacao,
            CASE
                WHEN LR.STA_LANCTO_CRECEBER = 'PG' THEN N'PAGO'
                WHEN LR.STA_LANCTO_CRECEBER = 'AB' AND CAST(LR.DAT_VENC_CRECEBER AS DATE) < CONVERT(DATE, %s, 120) THEN N'VENCIDO'
                WHEN LR.STA_LANCTO_CRECEBER = 'AB' THEN N'ABERTO'
                ELSE CAST(ISNULL(LR.STA_LANCTO_CRECEBER, '') AS NVARCHAR(20))
            END AS status,
            CAST(PA.DAT_EMISS_CRECEBER AS DATE) AS data_emissao,
            CAST(LR.DAT_VENC_CRECEBER AS DATE) AS data_vencimento,
            CAST(LR.DAT_PAGTO_CRECEBER AS DATE) AS data_pagamento,
            CASE
                WHEN LR.STA_LANCTO_CRECEBER = 'AB' AND CAST(LR.DAT_VENC_CRECEBER AS DATE) < CONVERT(DATE, %s, 120)
                    THEN DATEDIFF(day, CAST(LR.DAT_VENC_CRECEBER AS DATE), CONVERT(DATE, %s, 120))
                ELSE 0
            END AS dias_atraso,
            CASE
                WHEN LR.STA_LANCTO_CRECEBER = 'AB' AND CAST(LR.DAT_VENC_CRECEBER AS DATE) < CONVERT(DATE, %s, 120) THEN 1
                ELSE 0
            END AS is_overdue_carryover,
            CAST(ISNULL(LR.VLR_LANCTO_CRECEBER, 0) AS FLOAT) AS valor_original,
            CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) AS FLOAT) AS valor_liquido,
            CASE
                WHEN LR.STA_LANCTO_CRECEBER = 'PG' THEN
                    CASE
                        WHEN ISNULL(LR.VLR_LANCTO_PAGO, 0) > 0 THEN CAST(LR.VLR_LANCTO_PAGO AS FLOAT)
                        ELSE CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) AS FLOAT)
                    END
                ELSE CAST(ISNULL(LR.VLR_LANCTO_PAGO, 0) AS FLOAT)
            END AS valor_pago,
            CASE
                WHEN LR.STA_LANCTO_CRECEBER = 'AB' THEN
                    CASE
                        WHEN ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) - ISNULL(LR.VLR_LANCTO_PAGO, 0) > 0
                            THEN CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) - ISNULL(LR.VLR_LANCTO_PAGO, 0) AS FLOAT)
                        ELSE CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) AS FLOAT)
                    END
                ELSE 0.0
            END AS saldo_aberto
        FROM LANCTOS_CRECEBER LR WITH (NOLOCK)
        INNER JOIN SelectedBranches SB
            ON SB.cod_empresa = LR.COD_EMPRESA
           AND SB.cod_filial = LR.COD_FILIAL
        LEFT JOIN CLIENTES C WITH (NOLOCK) ON C.COD_CLI = LR.COD_CLI
        OUTER APPLY (
            SELECT TOP 1
                LRA.COD_PARCELA,
                LRA.COD_FORMA,
                LRA.COD_BANCO,
                LRA.COD_AGENCIA,
                LRA.COD_CONTAC,
                LRA.NRO_CARTEIRA,
                LRA.DAT_EMISS_CRECEBER
            FROM LANCTOS_CRECEBERA LRA WITH (NOLOCK)
            WHERE LRA.COD_EMPRESA = LR.COD_EMPRESA
              AND LRA.COD_FILIAL = LR.COD_FILIAL
              AND LRA.COD_CLI = LR.COD_CLI
              AND LRA.NRO_LANCTO_CRECEBER = LR.NRO_LANCTO_CRECEBER
            ORDER BY LRA.COD_PARCELA ASC
        ) PA
        LEFT JOIN FORMA_PAGTO FP WITH (NOLOCK) ON FP.COD_FORMA = PA.COD_FORMA
        LEFT JOIN BBANCOS BB WITH (NOLOCK) ON BB.COD_BANCO = PA.COD_BANCO
        LEFT JOIN NF_MESTRE NF WITH (NOLOCK)
            ON NF.COD_EMPRESA = LR.COD_EMPRESA
           AND NF.COD_FILIAL = LR.COD_FILIAL
           AND NF.COD_CLI = LR.COD_CLI
           AND NF.COD_NF = LR.COD_NF
        WHERE {' AND '.join(where_parts)}
    )"""

    select_cols = (
        "B.branch_id, B.filial_nome, B.cod_empresa, B.cod_filial, "
        "B.nro_lancamento, B.cod_parcela, B.cod_pedido, B.cod_bordero, B.nro_nf, "
        "B.origem, B.forma_pagto, B.cod_forma, B.cod_banco, B.cod_agencia, B.cod_contac, B.nro_carteira, "
        "B.banco_nome, B.cod_cli, B.parceiro_nome, "
        "B.parceiro_documento, B.observacao, B.status, B.data_emissao, "
        "B.data_vencimento, B.data_pagamento, B.dias_atraso, B.is_overdue_carryover, "
        "B.valor_original, B.valor_liquido, B.valor_pago, B.saldo_aberto"
    )
    order_by_sql = (
        "CASE WHEN B.status = N'ABERTO' THEN 0 WHEN B.status = N'VENCIDO' THEN 1 ELSE 2 END ASC, "
        "B.data_vencimento ASC, B.valor_liquido DESC, B.nro_lancamento DESC"
    )
    sql, pag_mode = _wrap_paginated_query(cte_sql, select_cols, order_by_sql, limit_rows, legacy_pagination)
    return sql, tuple(select_params + where_params), pag_mode


def _build_payables_query(
    target_branches: List[Dict[str, Any]],
    date_from: str,
    date_to: str,
    today_iso: str,
    date_basis: Literal["VENCIMENTO", "CAIXA", "PAGAMENTO"],
    status: Literal["TODOS", "ABERTO", "PAGO"],
    include_projections: bool,
    include_overdue: bool,
    search: Optional[str],
    limit_rows: int,
    legacy_pagination: bool,
    bank_name_col: Optional[str] = "DESC_BANCO",
) -> Tuple[str, Tuple[Any, ...], str]:
    cte_branches = _build_branches_cte(target_branches)
    bank_name_expr = _sql_bank_name_expr(bank_name_col, "BB")
    dt_from = f"{date_from} 00:00:00"
    dt_to = f"{date_to} 23:59:59"

    select_params: List[Any] = [today_iso, today_iso, today_iso, date_from]
    where_parts: List[str] = ["ISNULL(CP.STA_LANCTO_CPAGAR, '') NOT IN ('C', 'CA', 'CAN')"]
    where_params: List[Any] = []

    if not include_projections:
        where_parts.append("ISNULL(CP.NRO_LANCTO_PROJ, 0) = 0")

    if status == "ABERTO":
        where_parts.append("CP.STA_LANCTO_CPAGAR = 'AB'")
    elif status == "PAGO":
        where_parts.append("CP.STA_LANCTO_CPAGAR = 'PG'")

    if date_basis == "PAGAMENTO":
        where_parts.append("CP.STA_LANCTO_CPAGAR = 'PG'")
        where_parts.append("CP.DAT_PAGTO_CPAGAR >= CONVERT(DATETIME, %s, 120)")
        where_parts.append("CP.DAT_PAGTO_CPAGAR <= CONVERT(DATETIME, %s, 120)")
        where_params.extend([dt_from, dt_to])
    elif date_basis == "CAIXA":
        if include_overdue and status != "PAGO":
            where_parts.append(
                "("
                "(CP.STA_LANCTO_CPAGAR = 'PG' AND CP.DAT_PAGTO_CPAGAR IS NOT NULL "
                " AND CP.DAT_PAGTO_CPAGAR >= CONVERT(DATETIME, %s, 120) "
                " AND CP.DAT_PAGTO_CPAGAR <= CONVERT(DATETIME, %s, 120)) "
                "OR "
                "((CP.STA_LANCTO_CPAGAR <> 'PG' OR CP.DAT_PAGTO_CPAGAR IS NULL) "
                " AND CP.DAT_VENC_CPAGAR <= CONVERT(DATETIME, %s, 120))"
                ")"
            )
            where_params.extend([dt_from, dt_to, dt_to])
        else:
            where_parts.append(
                "("
                "(CP.STA_LANCTO_CPAGAR = 'PG' AND CP.DAT_PAGTO_CPAGAR IS NOT NULL "
                " AND CP.DAT_PAGTO_CPAGAR >= CONVERT(DATETIME, %s, 120) "
                " AND CP.DAT_PAGTO_CPAGAR <= CONVERT(DATETIME, %s, 120)) "
                "OR "
                "((CP.STA_LANCTO_CPAGAR <> 'PG' OR CP.DAT_PAGTO_CPAGAR IS NULL) "
                " AND CP.DAT_VENC_CPAGAR >= CONVERT(DATETIME, %s, 120) "
                " AND CP.DAT_VENC_CPAGAR <= CONVERT(DATETIME, %s, 120))"
                ")"
            )
            where_params.extend([dt_from, dt_to, dt_from, dt_to])
    else:
        if include_overdue and status != "PAGO":
            where_parts.append(
                "("
                "(CP.DAT_VENC_CPAGAR >= CONVERT(DATETIME, %s, 120) "
                " AND CP.DAT_VENC_CPAGAR <= CONVERT(DATETIME, %s, 120)) "
                "OR "
                "(CP.STA_LANCTO_CPAGAR = 'AB' AND CP.DAT_VENC_CPAGAR < CONVERT(DATETIME, %s, 120))"
                ")"
            )
            where_params.extend([dt_from, dt_to, dt_from])
        else:
            where_parts.append("CP.DAT_VENC_CPAGAR >= CONVERT(DATETIME, %s, 120)")
            where_parts.append("CP.DAT_VENC_CPAGAR <= CONVERT(DATETIME, %s, 120)")
            where_params.extend([dt_from, dt_to])

    search_clean = (search or "").strip()
    if search_clean:
        like_val = f"%{search_clean}%"
        where_parts.append(
            "("
            "ISNULL(FG.NOM_FORNECEDOR, '') LIKE %s "
            "OR ISNULL(FG.CNPF_CNPJ, '') LIKE %s "
            "OR ISNULL(FG.CPF, '') LIKE %s "
            "OR CAST(CP.NRO_LANCTO_CPAGAR AS VARCHAR(30)) LIKE %s "
            "OR ISNULL(CP.NRO_DUPLICATA, '') LIKE %s "
            "OR ISNULL(CP.OBS_CPAGAR, '') LIKE %s "
            "OR ISNULL(DGG.NOM_GRUP_DESP, '') LIKE %s "
            "OR ISNULL(DG.NOM_DESPESA, '') LIKE %s "
            "OR ISNULL(FP.NOM_FORMA, '') LIKE %s"
            ")"
        )
        where_params.extend([like_val] * 9)

    cte_sql = f""";WITH {cte_branches},
    BaseRows AS (
        SELECT
            SB.branch_id,
            SB.filial_nome,
            CP.COD_EMPRESA AS cod_empresa,
            CP.COD_FILIAL AS cod_filial,
            CP.NRO_LANCTO_CPAGAR AS nro_lancamento,
            CAST(RTRIM(LTRIM(ISNULL(CP.NRO_DUPLICATA, ''))) AS NVARCHAR(60)) AS nro_duplicata,
            CAST(CASE
                WHEN ISNULL(CP.NRO_LANCTO_PROJ, 0) > 0 THEN N'PROJEÇÃO'
                WHEN ISNULL(CP.COD_NF_ENTRADA, 0) > 0 OR ISNULL(CP.COD_NF, 0) > 0 THEN N'COMPRA (NF)'
                ELSE N'LANÇAMENTO MANUAL'
            END AS NVARCHAR(40)) AS origem,
            CASE WHEN ISNULL(CP.NRO_LANCTO_PROJ, 0) > 0 THEN 1 ELSE 0 END AS is_projection,
            ISNULL(CP.COD_FORNECEDOR, 0) AS cod_fornecedor,
            CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FORNECEDOR, N'(FORNECEDOR NÃO IDENTIFICADO)'))) AS NVARCHAR(255)) AS parceiro_nome,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(FG.CNPF_CNPJ, ''), ISNULL(FG.CPF, '')))) AS NVARCHAR(40)) AS parceiro_documento,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(DEP.NOM_DEPARTAMENTO, ''), N''))) AS NVARCHAR(200)) AS departamento,
            ISNULL(CP.COD_DEPARTAMENTO, 0) AS cod_departamento,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(CC.NOM_CENTRO_CUSTO, ''), N''))) AS NVARCHAR(200)) AS centro_custo,
            ISNULL(CP.COD_CENTRO_CUSTO, 0) AS cod_centro_custo,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(DGG.NOM_GRUP_DESP, ''), N'(SEM GRUPO)'))) AS NVARCHAR(200)) AS grupo_despesa,
            ISNULL(CP.COD_GRUP_DESP, 0) AS cod_grup_desp,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(DG.NOM_DESPESA, ''), N''))) AS NVARCHAR(200)) AS despesa,
            ISNULL(CP.COD_DESPESA, 0) AS cod_despesa,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(FP.NOM_FORMA, ''), N'(SEM FORMA)'))) AS NVARCHAR(160)) AS forma_pagto,
            ISNULL(NULLIF(CP.COD_FORMA_BAIXA, 0), ISNULL(CP.COD_FORMA, 0)) AS cod_forma,
            ISNULL(NULLIF(CP.COD_BANCO_PAGTO, 0), ISNULL(CP.COD_BANCO, 0)) AS cod_banco,
            ISNULL(CP.COD_AGENCIA_PAGTO, 0) AS cod_agencia,
            ISNULL(CP.COD_CONTAC_PAGTO, 0) AS cod_contac,
            CAST(ISNULL(CP.VLR_DESP_CARTORIO, 0) AS FLOAT) AS vlr_desp_cartorio,
            {bank_name_expr} AS banco_nome,
            CAST(RTRIM(LTRIM(ISNULL(CP.OBS_CPAGAR, ''))) AS NVARCHAR(400)) AS observacao,
            CAST(RTRIM(LTRIM(ISNULL(CP.LINHA_DIGITAVEL, ''))) AS NVARCHAR(120)) AS linha_digitavel,
            CASE
                WHEN CP.STA_LANCTO_CPAGAR = 'PG' THEN N'PAGO'
                WHEN CP.STA_LANCTO_CPAGAR = 'AB' AND CAST(CP.DAT_VENC_CPAGAR AS DATE) < CONVERT(DATE, %s, 120) THEN N'VENCIDO'
                WHEN CP.STA_LANCTO_CPAGAR = 'AB' THEN N'ABERTO'
                ELSE CAST(ISNULL(CP.STA_LANCTO_CPAGAR, '') AS NVARCHAR(20))
            END AS status,
            CAST(CP.DAT_EMISS_CPAGAR AS DATE) AS data_emissao,
            CAST(CP.DAT_VENC_CPAGAR AS DATE) AS data_vencimento,
            CAST(CP.DAT_PAGTO_CPAGAR AS DATE) AS data_pagamento,
            CASE
                WHEN CP.STA_LANCTO_CPAGAR = 'AB' AND CAST(CP.DAT_VENC_CPAGAR AS DATE) < CONVERT(DATE, %s, 120)
                    THEN DATEDIFF(day, CAST(CP.DAT_VENC_CPAGAR AS DATE), CONVERT(DATE, %s, 120))
                ELSE 0
            END AS dias_atraso,
            CASE
                WHEN CP.STA_LANCTO_CPAGAR = 'AB' AND CAST(CP.DAT_VENC_CPAGAR AS DATE) < CONVERT(DATE, %s, 120) THEN 1
                ELSE 0
            END AS is_overdue_carryover,
            CAST(ISNULL(CP.VLR_LANCTO_CPAGAR, 0) AS FLOAT) AS valor_original,
            CAST(ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) AS FLOAT) AS valor_liquido,
            CASE
                WHEN CP.STA_LANCTO_CPAGAR = 'PG' THEN
                    CASE
                        WHEN ISNULL(CP.VLR_LANCTO_PAGO, 0) > 0 THEN CAST(CP.VLR_LANCTO_PAGO AS FLOAT)
                        ELSE CAST(ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) AS FLOAT)
                    END
                ELSE CAST(ISNULL(CP.VLR_LANCTO_PAGO, 0) AS FLOAT)
            END AS valor_pago,
            CASE
                WHEN CP.STA_LANCTO_CPAGAR = 'AB' THEN
                    CASE
                        WHEN ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(CP.VLR_LANCTO_PAGO, 0) > 0
                            THEN CAST(ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(CP.VLR_LANCTO_PAGO, 0) AS FLOAT)
                        ELSE CAST(ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) AS FLOAT)
                    END
                ELSE 0.0
            END AS saldo_aberto
        FROM LANCTOS_CPAGAR_GERAL CP WITH (NOLOCK)
        INNER JOIN SelectedBranches SB
            ON SB.cod_empresa = CP.COD_EMPRESA
           AND SB.cod_filial = CP.COD_FILIAL
        LEFT JOIN FORNECEDORES_GERAL FG WITH (NOLOCK)
            ON FG.COD_EMPRESA = CP.COD_EMPRESA
           AND FG.COD_FILIAL = CP.COD_FILIAL
           AND FG.COD_GRP_FORNECEDOR = CP.COD_GRP_FORNECEDOR
           AND FG.COD_FORNECEDOR = CP.COD_FORNECEDOR
        LEFT JOIN DEPARTAMENTOS_GERAL DEP WITH (NOLOCK)
            ON DEP.COD_EMPRESA = CP.COD_EMPRESA
           AND DEP.COD_FILIAL = CP.COD_FILIAL
           AND DEP.COD_DEPARTAMENTO = CP.COD_DEPARTAMENTO
        LEFT JOIN CENTRO_CUSTOS_GERAL CC WITH (NOLOCK)
            ON CC.COD_EMPRESA = CP.COD_EMPRESA
           AND CC.COD_FILIAL = CP.COD_FILIAL
           AND CC.COD_DEPARTAMENTO = CP.COD_DEPARTAMENTO
           AND CC.COD_CENTRO_CUSTO = CP.COD_CENTRO_CUSTO
        LEFT JOIN DESPESAGRP_GERAL DGG WITH (NOLOCK) ON DGG.COD_GRUP_DESP = CP.COD_GRUP_DESP
        LEFT JOIN DESPESAS_GERAL DG WITH (NOLOCK) ON DG.COD_DESPESA = CP.COD_DESPESA
        LEFT JOIN FORMA_PAGTO FP WITH (NOLOCK) ON FP.COD_FORMA = ISNULL(NULLIF(CP.COD_FORMA_BAIXA, 0), CP.COD_FORMA)
        LEFT JOIN BBANCOS BB WITH (NOLOCK) ON BB.COD_BANCO = ISNULL(NULLIF(CP.COD_BANCO_PAGTO, 0), CP.COD_BANCO)
        WHERE {' AND '.join(where_parts)}
    )"""

    select_cols = (
        "B.branch_id, B.filial_nome, B.cod_empresa, B.cod_filial, "
        "B.nro_lancamento, B.nro_duplicata, B.origem, B.is_projection, "
        "B.cod_fornecedor, B.parceiro_nome, B.parceiro_documento, "
        "B.departamento, B.cod_departamento, B.centro_custo, B.cod_centro_custo, B.grupo_despesa, B.cod_grup_desp, B.despesa, B.cod_despesa, "
        "B.forma_pagto, B.cod_forma, B.cod_banco, B.cod_agencia, B.cod_contac, B.vlr_desp_cartorio, "
        "B.banco_nome, B.observacao, B.linha_digitavel, "
        "B.status, B.data_emissao, B.data_vencimento, B.data_pagamento, "
        "B.dias_atraso, B.is_overdue_carryover, "
        "B.valor_original, B.valor_liquido, B.valor_pago, B.saldo_aberto"
    )
    order_by_sql = (
        "CASE WHEN B.status = N'ABERTO' THEN 0 WHEN B.status = N'VENCIDO' THEN 1 ELSE 2 END ASC, "
        "B.data_vencimento ASC, B.valor_liquido DESC, B.nro_lancamento DESC"
    )
    sql, pag_mode = _wrap_paginated_query(cte_sql, select_cols, order_by_sql, limit_rows, legacy_pagination)
    return sql, tuple(select_params + where_params), pag_mode


def _build_overdue_summary_query(
    target_branches: List[Dict[str, Any]],
    before_date_iso: str,
    include_projections: bool,
) -> Tuple[str, Tuple[Any, ...]]:
    """
    Consulta agregada ultra-rápida (2 linhas no máximo) dos títulos em aberto vencidos ANTES de `before_date_iso`.
    Permite exibir no topo um alerta gerencial sem onerar o banco.
    """
    cte_branches = _build_branches_cte(target_branches)
    proj_filter = "" if include_projections else "AND ISNULL(CP.NRO_LANCTO_PROJ, 0) = 0"
    dt_before = f"{before_date_iso} 00:00:00"
    sql = f""";WITH {cte_branches}
    SELECT
        N'RECEBER' AS tipo,
        COUNT(*) AS qtd,
        ROUND(ISNULL(SUM(
            CASE
                WHEN ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) - ISNULL(LR.VLR_LANCTO_PAGO, 0) > 0
                    THEN CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) - ISNULL(LR.VLR_LANCTO_PAGO, 0) AS FLOAT)
                ELSE CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) AS FLOAT)
            END
        ), 0), 2) AS valor_aberto
    FROM LANCTOS_CRECEBER LR WITH (NOLOCK)
    INNER JOIN SelectedBranches SB
        ON SB.cod_empresa = LR.COD_EMPRESA
       AND SB.cod_filial = LR.COD_FILIAL
    WHERE LR.STA_LANCTO_CRECEBER = 'AB'
      AND LR.DAT_VENC_CRECEBER < CONVERT(DATETIME, %s, 120)

    UNION ALL

    SELECT
        N'PAGAR' AS tipo,
        COUNT(*) AS qtd,
        ROUND(ISNULL(SUM(
            CASE
                WHEN ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(CP.VLR_LANCTO_PAGO, 0) > 0
                    THEN CAST(ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(CP.VLR_LANCTO_PAGO, 0) AS FLOAT)
                ELSE CAST(ISNULL(CP.VLR_LANCTO_TOTAL, ISNULL(CP.VLR_LANCTO_CPAGAR, 0)) AS FLOAT)
            END
        ), 0), 2) AS valor_aberto
    FROM LANCTOS_CPAGAR_GERAL CP WITH (NOLOCK)
    INNER JOIN SelectedBranches SB
        ON SB.cod_empresa = CP.COD_EMPRESA
       AND SB.cod_filial = CP.COD_FILIAL
    WHERE CP.STA_LANCTO_CPAGAR = 'AB'
      AND CP.DAT_VENC_CPAGAR < CONVERT(DATETIME, %s, 120)
      {proj_filter}
    """
    return sql, (dt_before, dt_before)


def _serialize_receivable(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": f"CR-{r.get('cod_empresa')}-{r.get('cod_filial')}-{r.get('nro_lancamento')}",
        "tipo": "RECEBER",
        "branch_id": int(r.get("branch_id") or 0),
        "filial_nome": str(r.get("filial_nome") or "").strip(),
        "cod_empresa": int(r.get("cod_empresa") or 0),
        "cod_filial": int(r.get("cod_filial") or 0),
        "nro_lancamento": int(r.get("nro_lancamento") or 0),
        "cod_parcela": int(r.get("cod_parcela") or 1),
        "cod_pedido": int(r.get("cod_pedido") or 0),
        "cod_bordero": int(r.get("cod_bordero") or 0),
        "nro_documento": str(r.get("nro_nf") or "").strip(),
        "origem": str(r.get("origem") or "").strip(),
        "forma_pagto": str(r.get("forma_pagto") or "(SEM FORMA)").strip(),
        "cod_forma": int(r.get("cod_forma") or 0),
        "cod_banco": int(r.get("cod_banco") or 0),
        "cod_agencia": int(r.get("cod_agencia") or 0),
        "cod_contac": int(r.get("cod_contac") or 0),
        "nro_carteira": str(r.get("nro_carteira") or "").strip(),
        "banco_nome": str(r.get("banco_nome") or "").strip(),
        "cod_parceiro": int(r.get("cod_cli") or 0),
        "parceiro_nome": str(r.get("parceiro_nome") or "").strip(),
        "parceiro_documento": str(r.get("parceiro_documento") or "").strip(),
        "observacao": str(r.get("observacao") or "").strip(),
        "status": str(r.get("status") or "").strip(),
        "data_emissao": _format_iso_date_val(r.get("data_emissao")),
        "data_vencimento": _format_iso_date_val(r.get("data_vencimento")),
        "data_pagamento": _format_iso_date_val(r.get("data_pagamento")),
        "dias_atraso": int(r.get("dias_atraso") or 0),
        "is_overdue_carryover": bool(r.get("is_overdue_carryover")),
        "valor_original": _safe_float(r.get("valor_original")),
        "valor_liquido": _safe_float(r.get("valor_liquido")),
        "valor_pago": _safe_float(r.get("valor_pago")),
        "saldo_aberto": _safe_float(r.get("saldo_aberto")),
    }


def _serialize_payable(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": f"CP-{r.get('cod_empresa')}-{r.get('cod_filial')}-{r.get('nro_lancamento')}",
        "tipo": "PAGAR",
        "branch_id": int(r.get("branch_id") or 0),
        "filial_nome": str(r.get("filial_nome") or "").strip(),
        "cod_empresa": int(r.get("cod_empresa") or 0),
        "cod_filial": int(r.get("cod_filial") or 0),
        "nro_lancamento": int(r.get("nro_lancamento") or 0),
        "nro_documento": str(r.get("nro_duplicata") or "").strip(),
        "origem": str(r.get("origem") or "").strip(),
        "is_projection": bool(r.get("is_projection")),
        "cod_parceiro": int(r.get("cod_fornecedor") or 0),
        "parceiro_nome": str(r.get("parceiro_nome") or "").strip(),
        "parceiro_documento": str(r.get("parceiro_documento") or "").strip(),
        "departamento": str(r.get("departamento") or "").strip(),
        "cod_departamento": int(r.get("cod_departamento") or 0),
        "centro_custo": str(r.get("centro_custo") or "").strip(),
        "cod_centro_custo": int(r.get("cod_centro_custo") or 0),
        "grupo_despesa": str(r.get("grupo_despesa") or "(SEM GRUPO)").strip(),
        "cod_grup_desp": int(r.get("cod_grup_desp") or 0),
        "despesa": str(r.get("despesa") or "").strip(),
        "cod_despesa": int(r.get("cod_despesa") or 0),
        "forma_pagto": str(r.get("forma_pagto") or "(SEM FORMA)").strip(),
        "cod_forma": int(r.get("cod_forma") or 0),
        "cod_banco": int(r.get("cod_banco") or 0),
        "cod_agencia": int(r.get("cod_agencia") or 0),
        "cod_contac": int(r.get("cod_contac") or 0),
        "vlr_desp_cartorio": _safe_float(r.get("vlr_desp_cartorio")),
        "banco_nome": str(r.get("banco_nome") or "").strip(),
        "observacao": str(r.get("observacao") or "").strip(),
        "linha_digitavel": str(r.get("linha_digitavel") or "").strip(),
        "status": str(r.get("status") or "").strip(),
        "data_emissao": _format_iso_date_val(r.get("data_emissao")),
        "data_vencimento": _format_iso_date_val(r.get("data_vencimento")),
        "data_pagamento": _format_iso_date_val(r.get("data_pagamento")),
        "dias_atraso": int(r.get("dias_atraso") or 0),
        "is_overdue_carryover": bool(r.get("is_overdue_carryover")),
        "valor_original": _safe_float(r.get("valor_original")),
        "valor_liquido": _safe_float(r.get("valor_liquido")),
        "valor_pago": _safe_float(r.get("valor_pago")),
        "saldo_aberto": _safe_float(r.get("saldo_aberto")),
    }


def _compute_breakdowns(
    receivables: List[Dict[str, Any]],
    payables: List[Dict[str, Any]],
    overdue_raw: List[Dict[str, Any]],
) -> Dict[str, Any]:
    rec_total = 0.0
    rec_aberto = 0.0
    rec_pago = 0.0
    rec_qtd_aberto = 0
    rec_qtd_pago = 0
    rec_qtd_vencido = 0

    pag_total = 0.0
    pag_aberto = 0.0
    pag_pago = 0.0
    pag_qtd_aberto = 0
    pag_qtd_pago = 0
    pag_qtd_vencido = 0
    pag_total_proj = 0.0

    pm_map: Dict[str, Dict[str, Any]] = {}
    branch_map: Dict[str, Dict[str, Any]] = {}
    exp_map: Dict[str, Dict[str, Any]] = {}

    for r in receivables:
        vl = r["valor_liquido"]
        sa = r["saldo_aberto"]
        vp = r["valor_pago"]
        st = r["status"]
        rec_total += vl
        rec_aberto += sa
        rec_pago += vp
        if st == "PAGO":
            rec_qtd_pago += 1
        else:
            rec_qtd_aberto += 1
            if st == "VENCIDO":
                rec_qtd_vencido += 1

        pm_key = r["forma_pagto"] or "(SEM FORMA)"
        pm = pm_map.setdefault(
            pm_key,
            {
                "forma_pagto": pm_key,
                "receber_total": 0.0,
                "receber_aberto": 0.0,
                "receber_pago": 0.0,
                "receber_qtd": 0,
                "pagar_total": 0.0,
                "pagar_aberto": 0.0,
                "pagar_pago": 0.0,
                "pagar_qtd": 0,
            },
        )
        pm["receber_total"] += vl
        pm["receber_aberto"] += sa
        pm["receber_pago"] += vp
        pm["receber_qtd"] += 1

        b_key = r["filial_nome"] or "Filial Principal"
        bm = branch_map.setdefault(
            b_key,
            {
                "filial_nome": b_key,
                "receber_total": 0.0,
                "receber_aberto": 0.0,
                "receber_pago": 0.0,
                "receber_qtd": 0,
                "pagar_total": 0.0,
                "pagar_aberto": 0.0,
                "pagar_pago": 0.0,
                "pagar_qtd": 0,
            },
        )
        bm["receber_total"] += vl
        bm["receber_aberto"] += sa
        bm["receber_pago"] += vp
        bm["receber_qtd"] += 1

    for p in payables:
        vl = p["valor_liquido"]
        sa = p["saldo_aberto"]
        vp = p["valor_pago"]
        st = p["status"]
        pag_total += vl
        pag_aberto += sa
        pag_pago += vp
        if p.get("is_projection"):
            pag_total_proj += vl
        if st == "PAGO":
            pag_qtd_pago += 1
        else:
            pag_qtd_aberto += 1
            if st == "VENCIDO":
                pag_qtd_vencido += 1

        pm_key = p["forma_pagto"] or "(SEM FORMA)"
        pm = pm_map.setdefault(
            pm_key,
            {
                "forma_pagto": pm_key,
                "receber_total": 0.0,
                "receber_aberto": 0.0,
                "receber_pago": 0.0,
                "receber_qtd": 0,
                "pagar_total": 0.0,
                "pagar_aberto": 0.0,
                "pagar_pago": 0.0,
                "pagar_qtd": 0,
            },
        )
        pm["pagar_total"] += vl
        pm["pagar_aberto"] += sa
        pm["pagar_pago"] += vp
        pm["pagar_qtd"] += 1

        b_key = p["filial_nome"] or "Filial Principal"
        bm = branch_map.setdefault(
            b_key,
            {
                "filial_nome": b_key,
                "receber_total": 0.0,
                "receber_aberto": 0.0,
                "receber_pago": 0.0,
                "receber_qtd": 0,
                "pagar_total": 0.0,
                "pagar_aberto": 0.0,
                "pagar_pago": 0.0,
                "pagar_qtd": 0,
            },
        )
        bm["pagar_total"] += vl
        bm["pagar_aberto"] += sa
        bm["pagar_pago"] += vp
        bm["pagar_qtd"] += 1

        eg_key = p["grupo_despesa"] or "(SEM GRUPO)"
        eg = exp_map.setdefault(
            eg_key,
            {"grupo_despesa": eg_key, "total": 0.0, "aberto": 0.0, "pago": 0.0, "qtd": 0},
        )
        eg["total"] += vl
        eg["aberto"] += sa
        eg["pago"] += vp
        eg["qtd"] += 1

    overdue_rec_qtd = 0
    overdue_rec_val = 0.0
    overdue_pag_qtd = 0
    overdue_pag_val = 0.0
    for ov in overdue_raw:
        t = str(ov.get("tipo") or "").strip().upper()
        if t == "RECEBER":
            overdue_rec_qtd = int(ov.get("qtd") or 0)
            overdue_rec_val = _safe_float(ov.get("valor_aberto"))
        elif t == "PAGAR":
            overdue_pag_qtd = int(ov.get("qtd") or 0)
            overdue_pag_val = _safe_float(ov.get("valor_aberto"))

    by_payment_method = sorted(
        [
            {
                **v,
                "receber_total": round(v["receber_total"], 2),
                "receber_aberto": round(v["receber_aberto"], 2),
                "receber_pago": round(v["receber_pago"], 2),
                "pagar_total": round(v["pagar_total"], 2),
                "pagar_aberto": round(v["pagar_aberto"], 2),
                "pagar_pago": round(v["pagar_pago"], 2),
                "saldo_liquido": round(v["receber_total"] - v["pagar_total"], 2),
            }
            for v in pm_map.values()
        ],
        key=lambda x: (x["receber_total"] + x["pagar_total"]),
        reverse=True,
    )

    by_branch = sorted(
        [
            {
                **v,
                "receber_total": round(v["receber_total"], 2),
                "receber_aberto": round(v["receber_aberto"], 2),
                "receber_pago": round(v["receber_pago"], 2),
                "pagar_total": round(v["pagar_total"], 2),
                "pagar_aberto": round(v["pagar_aberto"], 2),
                "pagar_pago": round(v["pagar_pago"], 2),
                "saldo_liquido": round(v["receber_total"] - v["pagar_total"], 2),
                "saldo_pendente": round(v["receber_aberto"] - v["pagar_aberto"], 2),
            }
            for v in branch_map.values()
        ],
        key=lambda x: x["filial_nome"],
    )

    by_expense_group = sorted(
        [
            {
                **v,
                "total": round(v["total"], 2),
                "aberto": round(v["aberto"], 2),
                "pago": round(v["pago"], 2),
            }
            for v in exp_map.values()
        ],
        key=lambda x: x["total"],
        reverse=True,
    )

    return {
        "summary": {
            "receber": {
                "total_previsto": round(rec_total, 2),
                "a_receber_aberto": round(rec_aberto, 2),
                "ja_recebido": round(rec_pago, 2),
                "qtd_total": len(receivables),
                "qtd_aberto": rec_qtd_aberto,
                "qtd_pago": rec_qtd_pago,
                "qtd_vencido": rec_qtd_vencido,
            },
            "pagar": {
                "total_previsto": round(pag_total, 2),
                "a_pagar_aberto": round(pag_aberto, 2),
                "ja_pago": round(pag_pago, 2),
                "total_projecoes": round(pag_total_proj, 2),
                "qtd_total": len(payables),
                "qtd_aberto": pag_qtd_aberto,
                "qtd_pago": pag_qtd_pago,
                "qtd_vencido": pag_qtd_vencido,
            },
            "saldo": {
                "previsto_total": round(rec_total - pag_total, 2),
                "pendente_aberto": round(rec_aberto - pag_aberto, 2),
                "realizado_liquidado": round(rec_pago - pag_pago, 2),
            },
            "atrasados_anteriores": {
                "receber_qtd": overdue_rec_qtd,
                "receber_valor": overdue_rec_val,
                "pagar_qtd": overdue_pag_qtd,
                "pagar_valor": overdue_pag_val,
            },
        },
        "by_payment_method": by_payment_method,
        "by_branch": by_branch,
        "by_expense_group": by_expense_group,
    }


def _execute_daily_queries(
    db: Session,
    company_id: int,
    settings: CompanySettings,
    target_branches: List[Dict[str, Any]],
    date_from: str,
    date_to: str,
    today_iso: str,
    date_basis: Literal["VENCIMENTO", "CAIXA", "PAGAMENTO"],
    status: Literal["TODOS", "ABERTO", "PAGO"],
    include_projections: bool,
    include_overdue: bool,
    search: Optional[str],
    limit_per_side: int,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    legacy_pagination = bool(getattr(settings, "horus_legacy_pagination", False))

    try:
        sql_client = HorusSQLClient(db, company_id)
    except HorusSQLConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    bank_schema = _resolve_bank_schema_cols(sql_client, company_id)
    bank_name_col = bank_schema.get("bank_name_col")

    rec_sql, rec_params, pag_mode = _build_receivables_query(
        target_branches=target_branches,
        date_from=date_from,
        date_to=date_to,
        today_iso=today_iso,
        date_basis=date_basis,
        status=status,
        include_overdue=include_overdue,
        search=search,
        limit_rows=limit_per_side,
        legacy_pagination=legacy_pagination,
        bank_name_col=bank_name_col,
    )
    pag_sql, pag_params, _ = _build_payables_query(
        target_branches=target_branches,
        date_from=date_from,
        date_to=date_to,
        today_iso=today_iso,
        date_basis=date_basis,
        status=status,
        include_projections=include_projections,
        include_overdue=include_overdue,
        search=search,
        limit_rows=limit_per_side,
        legacy_pagination=legacy_pagination,
        bank_name_col=bank_name_col,
    )
    ov_sql, ov_params = _build_overdue_summary_query(
        target_branches=target_branches,
        before_date_iso=date_from,
        include_projections=include_projections,
    )

    try:
        rec_raw = sql_client.query(rec_sql, rec_params, max_rows=limit_per_side + 1)
    except Exception as exc:
        logger.exception("[DailyFinancial] Erro SQL em Contas a Receber company=%s", company_id)
        raise HTTPException(
            status_code=502,
            detail=f"Falha ao consultar Contas a Receber no Horus SQL Server: {exc}",
        )

    try:
        pag_raw = sql_client.query(pag_sql, pag_params, max_rows=limit_per_side + 1)
    except Exception as exc:
        logger.exception("[DailyFinancial] Erro SQL em Contas a Pagar company=%s", company_id)
        raise HTTPException(
            status_code=502,
            detail=f"Falha ao consultar Contas a Pagar no Horus SQL Server: {exc}",
        )

    try:
        ov_raw = sql_client.query(ov_sql, ov_params, max_rows=10)
    except Exception as exc:
        logger.warning("[DailyFinancial] Aviso ao consultar resumo de atrasados company=%s: %s", company_id, exc)
        ov_raw = []

    truncated_receber = len(rec_raw) > limit_per_side
    truncated_pagar = len(pag_raw) > limit_per_side
    if truncated_receber:
        rec_raw = rec_raw[:limit_per_side]
    if truncated_pagar:
        pag_raw = pag_raw[:limit_per_side]

    receivables = [_serialize_receivable(r) for r in rec_raw]
    payables = [_serialize_payable(p) for p in pag_raw]

    agg = _compute_breakdowns(receivables, payables, ov_raw)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)

    return {
        "date_from": date_from,
        "date_to": date_to,
        "today": today_iso,
        "date_basis": date_basis,
        "status": status,
        "include_projections": include_projections,
        "include_overdue": include_overdue,
        "receivables": receivables,
        "payables": payables,
        **agg,
        "meta": {
            "elapsed_ms": elapsed_ms,
            "pagination_mode": pag_mode,
            "limit_per_side": limit_per_side,
            "truncated_receber": truncated_receber,
            "truncated_pagar": truncated_pagar,
            "branches_count": len(target_branches),
        },
    }


# ── Endpoints Públicos (Autenticados) ────────────────────────────────────────

@router.get("/context")
def get_daily_financial_context(
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    profile = _extract_user_profile(current_user)
    is_master = bool(profile["is_master"])
    cid = _resolve_company_id(current_user, company_id)
    settings = _assert_feature_access(db, cid, is_master)
    _assert_permission(profile, "view")
    branches = _load_seller_branches(db, cid, settings, is_master=is_master, current_user=current_user)
    sql_configured = bool(
        settings.horus_sql_enabled
        and settings.horus_sql_host
        and settings.horus_sql_database
        and settings.horus_sql_username
        and settings.horus_sql_password
    )
    return {
        "company_id": cid,
        "today": _today_brt_iso(),
        "is_master": is_master,
        "sql_configured": sql_configured,
        "horus_legacy_pagination": bool(getattr(settings, "horus_legacy_pagination", False)),
        "branches": branches,
        "permissions": profile["permissions"],
        "operator_name": profile["user_name"],
    }


@router.get("/overview")
def get_daily_financial_overview(
    date_from: Optional[str] = Query(None, description="Data inicial (YYYY-MM-DD). Padrão: hoje (Brasília)."),
    date_to: Optional[str] = Query(None, description="Data final (YYYY-MM-DD). Padrão: igual a date_from."),
    branch_ids: Optional[str] = Query(None, description="IDs de filiais separados por vírgula. Vazio = todas."),
    date_basis: Literal["VENCIMENTO", "CAIXA", "PAGAMENTO"] = Query("VENCIMENTO"),
    status: Literal["TODOS", "ABERTO", "PAGO"] = Query("TODOS"),
    include_projections: bool = Query(True, description="Incluir títulos de projeção no Contas a Pagar."),
    include_overdue: bool = Query(False, description="Incluir títulos em aberto vencidos antes de date_from."),
    search: Optional[str] = Query(None, description="Busca por cliente, fornecedor, documento, NF ou observação."),
    limit_per_side: int = Query(1500, ge=50, le=5000),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    profile = _extract_user_profile(current_user)
    is_master = bool(profile["is_master"])
    cid = _resolve_company_id(current_user, company_id)
    settings = _assert_feature_access(db, cid, is_master)
    _assert_permission(profile, "view")

    today_iso = _today_brt_iso()
    d_from = _validate_iso_date(date_from, today_iso, "date_from")
    d_to = _validate_iso_date(date_to, d_from, "date_to")
    if d_to < d_from:
        raise HTTPException(
            status_code=422,
            detail=f"Intervalo de datas inválido: data final ({d_to}) anterior à data inicial ({d_from}).",
        )

    all_branches = _load_seller_branches(db, cid, settings, is_master=is_master, current_user=current_user)
    target_branches = _select_target_branches(all_branches, branch_ids)

    return _execute_daily_queries(
        db=db,
        company_id=cid,
        settings=settings,
        target_branches=target_branches,
        date_from=d_from,
        date_to=d_to,
        today_iso=today_iso,
        date_basis=date_basis,
        status=status,
        include_projections=include_projections,
        include_overdue=include_overdue,
        search=search,
        limit_per_side=limit_per_side,
    )


@router.get("/export/xlsx")
def export_daily_financial_xlsx(
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    branch_ids: Optional[str] = Query(None),
    date_basis: Literal["VENCIMENTO", "CAIXA", "PAGAMENTO"] = Query("VENCIMENTO"),
    status: Literal["TODOS", "ABERTO", "PAGO"] = Query("TODOS"),
    include_projections: bool = Query(True),
    include_overdue: bool = Query(False),
    search: Optional[str] = Query(None),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    profile = _extract_user_profile(current_user)
    is_master = bool(profile["is_master"])
    cid = _resolve_company_id(current_user, company_id)
    settings = _assert_feature_access(db, cid, is_master)
    _assert_permission(profile, "view")

    today_iso = _today_brt_iso()
    d_from = _validate_iso_date(date_from, today_iso, "date_from")
    d_to = _validate_iso_date(date_to, d_from, "date_to")
    if d_to < d_from:
        raise HTTPException(
            status_code=422,
            detail=f"Intervalo de datas inválido: data final ({d_to}) anterior à data inicial ({d_from}).",
        )

    all_branches = _load_seller_branches(db, cid, settings, is_master=is_master, current_user=current_user)
    target_branches = _select_target_branches(all_branches, branch_ids)

    data = _execute_daily_queries(
        db=db,
        company_id=cid,
        settings=settings,
        target_branches=target_branches,
        date_from=d_from,
        date_to=d_to,
        today_iso=today_iso,
        date_basis=date_basis,
        status=status,
        include_projections=include_projections,
        include_overdue=include_overdue,
        search=search,
        limit_per_side=25000,
    )

    wb = openpyxl.Workbook()
    money_fmt = 'R$ #,##0.00;[Red]-R$ #,##0.00'
    header_font = Font(bold=True, color="FFFFFF", size=11)
    title_font = Font(bold=True, color="1E293B", size=13)
    bold_font = Font(bold=True, size=10)
    fill_slate = PatternFill("solid", fgColor="1E293B")
    fill_green = PatternFill("solid", fgColor="059669")
    fill_rose = PatternFill("solid", fgColor="E11D48")
    fill_soft = PatternFill("solid", fgColor="F1F5F9")

    def _fmt_br_date(iso_str: Optional[str]) -> str:
        if not iso_str:
            return ""
        try:
            return datetime.strptime(iso_str[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
        except Exception:
            return iso_str

    # ── Aba 1: Resumo do Dia ──
    ws_sum = wb.active
    ws_sum.title = "Resumo do Dia"
    period_lbl = _fmt_br_date(d_from) if d_from == d_to else f"{_fmt_br_date(d_from)} a {_fmt_br_date(d_to)}"
    ws_sum.append([f"Financeiro do Dia — Horus Direct ({period_lbl})"])
    ws_sum["A1"].font = title_font
    ws_sum.append([f"Critério: {date_basis} | Status: {status} | Gerado em: {datetime.now(BRT_TZ).strftime('%d/%m/%Y %H:%M')} (BRT)"])
    ws_sum.append([])

    s = data["summary"]
    ws_sum.append(["Indicador", "Total Previsto", "Em Aberto (Pendente)", "Liquidado (Pago/Recebido)", "Qtd. Títulos"])
    for cell in ws_sum[4]:
        cell.font = header_font
        cell.fill = fill_slate
        cell.alignment = Alignment(horizontal="center")

    summary_rows = [
        ("A Receber (Entradas)", s["receber"]["total_previsto"], s["receber"]["a_receber_aberto"], s["receber"]["ja_recebido"], s["receber"]["qtd_total"]),
        ("A Pagar (Saídas)", s["pagar"]["total_previsto"], s["pagar"]["a_pagar_aberto"], s["pagar"]["ja_pago"], s["pagar"]["qtd_total"]),
        ("Saldo Líquido (Receber - Pagar)", s["saldo"]["previsto_total"], s["saldo"]["pendente_aberto"], s["saldo"]["realizado_liquidado"], s["receber"]["qtd_total"] + s["pagar"]["qtd_total"]),
    ]
    for row_vals in summary_rows:
        ws_sum.append(list(row_vals))
        r_idx = ws_sum.max_row
        ws_sum.cell(r_idx, 1).font = bold_font
        for c_idx in (2, 3, 4):
            ws_sum.cell(r_idx, c_idx).number_format = money_fmt
            if r_idx == 7:
                ws_sum.cell(r_idx, c_idx).font = bold_font
                ws_sum.cell(r_idx, c_idx).fill = fill_soft

    ws_sum.append([])
    ws_sum.append(["Resumo por Forma de Pagamento", "A Receber (R$)", "Qtd CR", "A Pagar (R$)", "Qtd CP", "Saldo (R$)"])
    hdr_row = ws_sum.max_row
    for cell in ws_sum[hdr_row]:
        cell.font = header_font
        cell.fill = fill_slate
    for pm in data["by_payment_method"]:
        ws_sum.append([
            pm["forma_pagto"],
            pm["receber_total"],
            pm["receber_qtd"],
            pm["pagar_total"],
            pm["pagar_qtd"],
            pm["saldo_liquido"],
        ])
        r_idx = ws_sum.max_row
        for c_idx in (2, 4, 6):
            ws_sum.cell(r_idx, c_idx).number_format = money_fmt

    ws_sum.column_dimensions["A"].width = 36
    for col_l in ("B", "C", "D", "E", "F"):
        ws_sum.column_dimensions[col_l].width = 22

    # ── Aba 2: Contas a Receber ──
    ws_cr = wb.create_sheet("A Receber")
    cr_headers = [
        "Filial", "Lançamento", "Parcela", "NF / Doc", "Pedido", "Borderô",
        "Cliente", "CNPJ/CPF", "Forma Pagto", "Banco", "Origem", "Status",
        "Emissão", "Vencimento", "Pagamento", "Dias Atraso",
        "Valor Original", "Valor Líquido", "Valor Recebido", "Saldo Aberto", "Observação",
    ]
    ws_cr.append(cr_headers)
    for cell in ws_cr[1]:
        cell.font = header_font
        cell.fill = fill_green
        cell.alignment = Alignment(horizontal="center")
    ws_cr.freeze_panes = "A2"

    for r in data["receivables"]:
        ws_cr.append([
            r["filial_nome"], r["nro_lancamento"], r["cod_parcela"], r["nro_documento"],
            r["cod_pedido"] or "", r["cod_bordero"] or "",
            r["parceiro_nome"], r["parceiro_documento"], r["forma_pagto"], r["banco_nome"],
            r["origem"], r["status"],
            _fmt_br_date(r["data_emissao"]), _fmt_br_date(r["data_vencimento"]), _fmt_br_date(r["data_pagamento"]),
            r["dias_atraso"],
            r["valor_original"], r["valor_liquido"], r["valor_pago"], r["saldo_aberto"],
            r["observacao"],
        ])
        r_idx = ws_cr.max_row
        for c_idx in (17, 18, 19, 20):
            ws_cr.cell(r_idx, c_idx).number_format = money_fmt

    for col_idx, width in enumerate([20, 14, 9, 14, 12, 11, 34, 18, 22, 18, 18, 12, 13, 13, 13, 12, 16, 16, 16, 16, 36], start=1):
        ws_cr.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = width

    # ── Aba 3: Contas a Pagar ──
    ws_cp = wb.create_sheet("A Pagar")
    cp_headers = [
        "Filial", "Lançamento", "Duplicata", "Fornecedor", "CNPJ/CPF",
        "Grupo Despesa", "Despesa", "Departamento", "Centro de Custo",
        "Forma Pagto", "Banco", "Origem", "Status",
        "Emissão", "Vencimento", "Pagamento", "Dias Atraso",
        "Valor Original", "Valor Líquido", "Valor Pago", "Saldo Aberto", "Observação",
    ]
    ws_cp.append(cp_headers)
    for cell in ws_cp[1]:
        cell.font = header_font
        cell.fill = fill_rose
        cell.alignment = Alignment(horizontal="center")
    ws_cp.freeze_panes = "A2"

    for p in data["payables"]:
        ws_cp.append([
            p["filial_nome"], p["nro_lancamento"], p["nro_documento"],
            p["parceiro_nome"], p["parceiro_documento"],
            p["grupo_despesa"], p["despesa"], p["departamento"], p["centro_custo"],
            p["forma_pagto"], p["banco_nome"], p["origem"], p["status"],
            _fmt_br_date(p["data_emissao"]), _fmt_br_date(p["data_vencimento"]), _fmt_br_date(p["data_pagamento"]),
            p["dias_atraso"],
            p["valor_original"], p["valor_liquido"], p["valor_pago"], p["saldo_aberto"],
            p["observacao"],
        ])
        r_idx = ws_cp.max_row
        for c_idx in (18, 19, 20, 21):
            ws_cp.cell(r_idx, c_idx).number_format = money_fmt

    for col_idx, width in enumerate([20, 14, 16, 34, 18, 22, 22, 18, 18, 22, 18, 18, 12, 13, 13, 13, 12, 16, 16, 16, 16, 36], start=1):
        ws_cp.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = width

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    suffix = d_from if d_from == d_to else f"{d_from}_a_{d_to}"
    filename = f"financeiro_dia_horus_{suffix}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )



# ── Catálogo Bancário / Formas / Despesas (para seleção inline no grid) ──────

@router.get("/options")
def get_daily_financial_options(
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Retorna em tempo real (READ-ONLY WITH NOLOCK) as opções reais do Horus ERP
    para seleção por lançamento diretamente no grid e nos filtros:
      - Contas bancárias (`BCONTAC_GERAL` + `BBANCOS` + `BAGENCIAS` + `BCONTAC_CARTEIRA`)
      - Formas de pagamento (`FORMA_PAGTO`)
      - Grupos de despesa (`DESPESAGRP_GERAL`) e Despesas (`DESPESAS_GERAL`)
    """
    profile = _extract_user_profile(current_user)
    is_master = bool(profile["is_master"])
    cid = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)
    _assert_permission(profile, "view")

    try:
        sql = HorusSQLClient(db, cid)
    except HorusSQLConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    bank_schema = _resolve_bank_schema_cols(sql, cid)
    b_name_sql = f"b.{bank_schema['bank_name_col']}" if bank_schema.get("bank_name_col") else "CAST(cg.COD_BANCO AS NVARCHAR(40))"
    ag_name_sql = f"ag.{bank_schema['agency_name_col']}" if bank_schema.get("agency_name_col") else "CAST(cg.COD_AGENCIA AS NVARCHAR(40))"
    cc_num_sql = f"cg.{bank_schema['account_num_col']}" if bank_schema.get("account_num_col") else "CAST(cg.COD_CONTAC AS NVARCHAR(40))"
    cc_desc_sql = f"cg.{bank_schema['account_desc_col']}" if bank_schema.get("account_desc_col") else "N''"

    bank_accounts: List[Dict[str, Any]] = []
    payment_forms: List[Dict[str, Any]] = []
    expense_groups: List[Dict[str, Any]] = []
    expenses: List[Dict[str, Any]] = []
    departments: List[Dict[str, Any]] = []
    cost_centers: List[Dict[str, Any]] = []
    errors: List[str] = []

    try:
        rows_b = sql.query(
            f"""
            SELECT
                cg.COD_EMPRESA,
                cg.COD_FILIAL,
                cg.COD_BANCO,
                {b_name_sql} AS NOME_BANCO,
                cg.COD_AGENCIA,
                {ag_name_sql} AS NOME_AGENCIA,
                cg.COD_CONTAC,
                {cc_num_sql} AS NUM_CC,
                {cc_desc_sql} AS NOME_CONTAC,
                cart.NRO_CARTEIRA
            FROM BCONTAC_GERAL cg WITH (NOLOCK)
            LEFT JOIN BBANCOS b WITH (NOLOCK) ON b.COD_BANCO = cg.COD_BANCO
            LEFT JOIN BAGENCIAS ag WITH (NOLOCK)
                ON ag.COD_BANCO = cg.COD_BANCO
               AND ag.COD_AGENCIA = cg.COD_AGENCIA
            LEFT JOIN BCONTAC_CARTEIRA cart WITH (NOLOCK)
                ON cart.COD_BANCO = cg.COD_BANCO
               AND cart.COD_AGENCIA = cg.COD_AGENCIA
               AND cart.COD_CONTAC = cg.COD_CONTAC
            ORDER BY cg.COD_BANCO, cg.COD_AGENCIA, cg.COD_CONTAC
            """,
            max_rows=500,
        )
        seen_acc = set()
        for r in rows_b:
            emp = _parse_int(r.get("COD_EMPRESA"), 1)
            fil = _parse_int(r.get("COD_FILIAL"), 1)
            cod_b = _parse_int(r.get("COD_BANCO"), 0)
            cod_ag = _parse_int(r.get("COD_AGENCIA"), 0)
            cod_cc = _parse_int(r.get("COD_CONTAC"), 0)
            cart = str(r.get("NRO_CARTEIRA") or "").strip()
            key = (emp, fil, cod_b, cod_ag, cod_cc, cart)
            if key in seen_acc:
                continue
            seen_acc.add(key)
            bank_accounts.append(
                {
                    "cod_empresa": emp,
                    "cod_filial": fil,
                    "cod_banco": cod_b,
                    "nome_banco": str(r.get("NOME_BANCO") or f"BANCO {cod_b}").strip(),
                    "cod_agencia": cod_ag,
                    "nome_agencia": str(r.get("NOME_AGENCIA") or f"AG {cod_ag}").strip(),
                    "cod_contac": cod_cc,
                    "num_cc": str(r.get("NUM_CC") or cod_cc).strip(),
                    "nome_contac": str(r.get("NOME_CONTAC") or "").strip(),
                    "nro_carteira": cart,
                }
            )
    except Exception as exc:
        logger.exception("[DailyFinancial] Erro ao ler contas bancárias company=%s", cid)
        errors.append(f"Contas bancárias (BCONTAC_GERAL): {exc}")

    try:
        rows_fp = sql.query(
            "SELECT COD_FORMA, NOM_FORMA, TIPO_FORMA FROM FORMA_PAGTO WITH (NOLOCK) ORDER BY NOM_FORMA, COD_FORMA",
            max_rows=500,
        )
        for f in rows_fp:
            payment_forms.append(
                {
                    "cod_forma": _parse_int(f.get("COD_FORMA"), 0),
                    "nom_forma": str(f.get("NOM_FORMA") or "").strip(),
                    "tipo_forma": str(f.get("TIPO_FORMA") or "").strip(),
                }
            )
    except Exception as exc:
        logger.exception("[DailyFinancial] Erro ao ler FORMA_PAGTO company=%s", cid)
        errors.append(f"Formas de pagamento (FORMA_PAGTO): {exc}")

    try:
        rows_gd = sql.query(
            "SELECT COD_GRUP_DESP, NOM_GRUP_DESP FROM DESPESAGRP_GERAL WITH (NOLOCK) "
            "WHERE ISNULL(STA_ATIVO, 'S') = 'S' ORDER BY NOM_GRUP_DESP",
            max_rows=500,
        )
        for gd in rows_gd:
            expense_groups.append(
                {
                    "cod_grup_desp": _parse_int(gd.get("COD_GRUP_DESP"), 0),
                    "nom_grup_desp": str(gd.get("NOM_GRUP_DESP") or "").strip(),
                }
            )
    except Exception as exc:
        logger.warning("[DailyFinancial] Aviso ao ler DESPESAGRP_GERAL company=%s: %s", cid, exc)

    try:
        rows_dp = sql.query(
            "SELECT COD_DESPESA, NOM_DESPESA, COD_GRUP_DESP FROM DESPESAS_GERAL WITH (NOLOCK) "
            "WHERE ISNULL(STA_ATIVO, 'S') = 'S' ORDER BY COD_GRUP_DESP, NOM_DESPESA",
            max_rows=1000,
        )
        for dp in rows_dp:
            expenses.append(
                {
                    "cod_despesa": _parse_int(dp.get("COD_DESPESA"), 0),
                    "cod_grup_desp": _parse_int(dp.get("COD_GRUP_DESP"), 0),
                    "nom_despesa": str(dp.get("NOM_DESPESA") or "").strip(),
                }
            )
    except Exception as exc:
        logger.warning("[DailyFinancial] Aviso ao ler DESPESAS_GERAL company=%s: %s", cid, exc)

    try:
        rows_dep = sql.query(
            "SELECT DISTINCT COD_DEPARTAMENTO, NOM_DEPARTAMENTO FROM DEPARTAMENTOS_GERAL WITH (NOLOCK) "
            "WHERE ISNULL(STA_ATIVO, 'S') = 'S' ORDER BY NOM_DEPARTAMENTO",
            max_rows=500,
        )
        seen_dep = set()
        for dp in rows_dep:
            c_dep = _parse_int(dp.get("COD_DEPARTAMENTO"), 0)
            if c_dep in seen_dep:
                continue
            seen_dep.add(c_dep)
            departments.append(
                {
                    "cod_departamento": c_dep,
                    "nom_departamento": str(dp.get("NOM_DEPARTAMENTO") or "").strip(),
                }
            )
    except Exception as exc:
        logger.warning("[DailyFinancial] Aviso ao ler DEPARTAMENTOS_GERAL company=%s: %s", cid, exc)

    try:
        rows_cc = sql.query(
            "SELECT DISTINCT COD_DEPARTAMENTO, COD_CENTRO_CUSTO, NOM_CENTRO_CUSTO FROM CENTRO_CUSTOS_GERAL WITH (NOLOCK) "
            "WHERE ISNULL(STA_ATIVO, 'S') = 'S' ORDER BY COD_DEPARTAMENTO, NOM_CENTRO_CUSTO",
            max_rows=1000,
        )
        seen_cc = set()
        for cc in rows_cc:
            c_dep = _parse_int(cc.get("COD_DEPARTAMENTO"), 0)
            c_cc = _parse_int(cc.get("COD_CENTRO_CUSTO"), 0)
            if (c_dep, c_cc) in seen_cc:
                continue
            seen_cc.add((c_dep, c_cc))
            cost_centers.append(
                {
                    "cod_departamento": c_dep,
                    "cod_centro_custo": c_cc,
                    "nom_centro_custo": str(cc.get("NOM_CENTRO_CUSTO") or "").strip(),
                }
            )
    except Exception as exc:
        logger.warning("[DailyFinancial] Aviso ao ler CENTRO_CUSTOS_GERAL company=%s: %s", cid, exc)

    if errors and not bank_accounts and not payment_forms:
        raise HTTPException(
            status_code=502,
            detail=f"Falha ao carregar opções bancárias no Horus SQL Server: {'; '.join(errors)}",
        )

    return {
        "bank_accounts": bank_accounts,
        "payment_forms": payment_forms,
        "expense_groups": expense_groups,
        "expenses": expenses,
        "departments": departments,
        "cost_centers": cost_centers,
        "warnings": errors,
    }


# ── Baixa Individual ou em Lote (Banco/Agência/Conta por Lançamento) ─────────

class SettleTitleItem(BaseModel):
    tipo: Literal["PAGAR", "RECEBER"]
    cod_empresa: int
    cod_filial: int
    nro_lancamento: int
    cod_parcela: int = 1
    parceiro_nome: Optional[str] = None
    nro_documento: Optional[str] = None
    cod_empresa_pagto: Optional[int] = None
    cod_filial_pagto: Optional[int] = None
    cod_banco: int = Field(..., gt=0, description="Código do Banco (BBANCOS.COD_BANCO)")
    cod_agencia: int = Field(..., gt=0, description="Código da Agência (BAGENCIAS.COD_AGENCIA)")
    cod_contac: int = Field(..., gt=0, description="Código da Conta Corrente (BCONTAC_GERAL.COD_CONTAC)")
    nro_carteira: Optional[str] = None
    cod_forma: int = Field(..., gt=0, description="Código da Forma de Pagamento (FORMA_PAGTO.COD_FORMA)")
    data_pagamento: str = Field(..., description="Data de pagamento/recebimento no formato YYYY-MM-DD")
    valor_pago: float = Field(..., gt=0, description="Valor efetivamente pago ou recebido")
    desp_cartorio: float = Field(0.0, ge=0, description="Despesa de cartório / acréscimo opcional")
    obs_append: Optional[str] = None


class BatchSettlePayload(BaseModel):
    items: List[SettleTitleItem] = Field(..., min_length=1, max_length=200)


def _merge_obs_upper(existing_obs: Any, append_obs: Optional[str], max_len: int = 500) -> str:
    base = str(existing_obs or "").strip()
    extra = (append_obs or "").strip().upper()
    if not extra:
        return base[:max_len]
    if not base:
        return extra[:max_len]
    merged = f"{base} | {extra}"
    return merged[:max_len]


@router.post("/settle")
def settle_daily_financial_titles(
    payload: BatchSettlePayload,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Executa a baixa individual ou em lote de títulos de Contas a Pagar (`LANCTOS_CPAGAR_GERAL`)
    e/ou Contas a Receber (`LANCTOS_CRECEBERA` + `LANCTOS_CRECEBER`) no Horus ERP,
    permitindo Banco, Agência, Conta Corrente, Forma de Pagamento, Data e Valor
    específicos por lançamento.

    Aciona as triggers nativas do Horus (`TRG_IMP_LANCTO_CPAGAR` e `TRG_IMP_LANCTO_CRECEBER`)
    para gerar os lançamentos bancários em aberto (`BLANCTOS.STA_FECHADO = 'N'`).
    """
    profile = _extract_user_profile(current_user)
    is_master = bool(profile["is_master"])
    cid = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)
    _assert_permission(profile, "settle")

    try:
        sql = HorusSQLClient(db, cid)
    except HorusSQLConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    settled: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    for item in payload.items:
        paid_date_iso = _validate_iso_date(item.data_pagamento, _today_brt_iso(), "data_pagamento")
        paid_val = Decimal(str(item.valor_pago)).quantize(Decimal("0.01"))
        desp_val = Decimal(str(item.desp_cartorio or 0)).quantize(Decimal("0.01"))
        emp_pagto = int(item.cod_empresa_pagto or item.cod_empresa)
        fil_pagto = int(item.cod_filial_pagto or item.cod_filial)

        item_ref = {
            "tipo": item.tipo,
            "cod_empresa": item.cod_empresa,
            "cod_filial": item.cod_filial,
            "nro_lancamento": item.nro_lancamento,
            "cod_parcela": item.cod_parcela,
            "cod_banco": item.cod_banco,
            "cod_agencia": item.cod_agencia,
            "cod_contac": item.cod_contac,
            "valor_pago": float(paid_val),
        }

        try:
            if item.tipo == "PAGAR":
                rows = sql.query(
                    """
                    SELECT TOP 1
                        STA_LANCTO_CPAGAR,
                        VLR_LANCTO_CPAGAR,
                        VLR_LANCTO_TOTAL,
                        OBS_CPAGAR
                    FROM LANCTOS_CPAGAR_GERAL WITH (NOLOCK)
                    WHERE COD_EMPRESA = %s
                      AND COD_FILIAL = %s
                      AND NRO_LANCTO_CPAGAR = %s
                    """,
                    (item.cod_empresa, item.cod_filial, item.nro_lancamento),
                    max_rows=1,
                )
                if not rows:
                    errors.append({**item_ref, "reason": f"Lançamento CP #{item.nro_lancamento} não encontrado no Horus."})
                    continue

                cur = rows[0]
                sta = str(cur.get("STA_LANCTO_CPAGAR") or "").strip().upper()
                if sta != "AB":
                    skipped.append({**item_ref, "reason": f"Título já está com status '{sta}' no Horus."})
                    continue

                new_obs = _merge_obs_upper(cur.get("OBS_CPAGAR"), item.obs_append, max_len=500)
                sql.execute(
                    """
                    UPDATE LANCTOS_CPAGAR_GERAL
                       SET STA_LANCTO_CPAGAR = 'PG',
                           VLR_DESP_CARTORIO = %s,
                           VLR_LANCTO_PAGO = %s,
                           DAT_PAGTO_CPAGAR = %s,
                           COD_EMPRESA_PAGTO = %s,
                           COD_FILIAL_PAGTO = %s,
                           COD_BANCO_PAGTO = %s,
                           COD_AGENCIA_PAGTO = %s,
                           COD_CONTAC_PAGTO = %s,
                           COD_FORMA_BAIXA = %s,
                           OBS_CPAGAR = %s,
                           DAT_ULT_ATL = GETDATE()
                     WHERE COD_EMPRESA = %s
                       AND COD_FILIAL = %s
                       AND NRO_LANCTO_CPAGAR = %s
                       AND STA_LANCTO_CPAGAR = 'AB'
                    """,
                    (
                        float(desp_val),
                        float(paid_val),
                        paid_date_iso,
                        emp_pagto,
                        fil_pagto,
                        int(item.cod_banco),
                        int(item.cod_agencia),
                        int(item.cod_contac),
                        int(item.cod_forma),
                        new_obs,
                        int(item.cod_empresa),
                        int(item.cod_filial),
                        int(item.nro_lancamento),
                    ),
                )
                settled.append({**item_ref, "status": "PG", "data_pagamento": paid_date_iso})
                _record_audit_log(
                    db,
                    company_id=cid,
                    profile=profile,
                    action="SETTLE",
                    tipo="PAGAR",
                    cod_empresa=item.cod_empresa,
                    cod_filial=item.cod_filial,
                    nro_lancamento=item.nro_lancamento,
                    cod_parcela=1,
                    parceiro_nome=item.parceiro_nome or "",
                    nro_documento=item.nro_documento or "",
                    reason=item.obs_append,
                    before_data={
                        "status": sta,
                        "valor_total": _safe_float(cur.get("VLR_LANCTO_TOTAL") or cur.get("VLR_LANCTO_CPAGAR")),
                        "observacao": str(cur.get("OBS_CPAGAR") or "").strip(),
                    },
                    after_data={
                        "status": "PG",
                        "data_pagamento": paid_date_iso,
                        "valor_pago": float(paid_val),
                        "desp_cartorio": float(desp_val),
                        "cod_banco": int(item.cod_banco),
                        "cod_agencia": int(item.cod_agencia),
                        "cod_contac": int(item.cod_contac),
                        "cod_forma": int(item.cod_forma),
                        "observacao": new_obs,
                    },
                    changes=[
                        {"field": "status", "label": "Status", "from": sta, "to": "PG"},
                        {"field": "valor_pago", "label": "Valor Pago", "from": 0.0, "to": float(paid_val)},
                        {"field": "data_pagamento", "label": "Data Pagamento", "from": None, "to": paid_date_iso},
                        {"field": "conta_bancaria", "label": "Banco / Ag / Conta", "from": "—", "to": f"B:{item.cod_banco} Ag:{item.cod_agencia} CC:{item.cod_contac}"},
                        {"field": "cod_forma", "label": "Cód. Forma Baixa", "from": "—", "to": int(item.cod_forma)},
                    ],
                )

            else:
                # CONTAS A RECEBER (LANCTOS_CRECEBERA + cabeçalho LANCTOS_CRECEBER)
                rows = sql.query(
                    """
                    SELECT
                        a.COD_EMPRESA,
                        a.COD_FILIAL,
                        a.NRO_LANCTO_CRECEBER,
                        a.COD_PARCELA,
                        a.STA_LANCTO_CRECEBER,
                        a.NRO_CARTEIRA,
                        r.VLR_LANCTO_CRECEBER,
                        r.VLR_LANCTO_TOTAL,
                        r.OBS_CRECEBER
                    FROM LANCTOS_CRECEBERA a WITH (NOLOCK)
                    INNER JOIN LANCTOS_CRECEBER r WITH (NOLOCK)
                        ON r.COD_EMPRESA = a.COD_EMPRESA
                       AND r.COD_FILIAL = a.COD_FILIAL
                       AND r.NRO_LANCTO_CRECEBER = a.NRO_LANCTO_CRECEBER
                    WHERE a.COD_EMPRESA = %s
                      AND a.COD_FILIAL = %s
                      AND a.NRO_LANCTO_CRECEBER = %s
                    ORDER BY a.COD_PARCELA ASC
                    """,
                    (item.cod_empresa, item.cod_filial, item.nro_lancamento),
                    max_rows=50,
                )
                if not rows:
                    errors.append({**item_ref, "reason": f"Lançamento CR #{item.nro_lancamento} não encontrado no Horus."})
                    continue

                matching = [r for r in rows if int(r.get("COD_PARCELA") or 1) == int(item.cod_parcela)]
                target = matching[0] if matching else rows[0]
                sta = str(target.get("STA_LANCTO_CRECEBER") or "").strip().upper()
                if sta != "AB":
                    skipped.append({**item_ref, "reason": f"Parcela {target.get('COD_PARCELA')} já está com status '{sta}' no Horus."})
                    continue

                cod_parcela_real = int(target.get("COD_PARCELA") or item.cod_parcela or 1)
                orig_val = Decimal(str(target.get("VLR_LANCTO_TOTAL") or target.get("VLR_LANCTO_CRECEBER") or "0.00")).quantize(Decimal("0.01"))
                correcao_val = (paid_val - orig_val) if paid_val > orig_val else Decimal("0.00")
                eff_carteira = ((item.nro_carteira or "").strip() or str(target.get("NRO_CARTEIRA") or "").strip())[:10] or None
                new_obs = _merge_obs_upper(target.get("OBS_CRECEBER"), item.obs_append, max_len=500)

                # Passo 1: Atualiza LANCTOS_CRECEBERA (aciona trigger TRG_IMP_LANCTO_CRECEBER -> BLANCTOS)
                sql.execute(
                    """
                    UPDATE LANCTOS_CRECEBERA
                       SET STA_LANCTO_CRECEBER = 'PG',
                           COD_SITUACAO = 2,
                           VLR_LANCTO_PAGO = %s,
                           VLR_LANCTO_RECEBIDO = %s,
                           VLR_LANCTO_CORRECAO = %s,
                           DAT_PAGTO_CRECEBER = %s,
                           DAT_PAGTO_CONTA = %s,
                           DAT_PAGTO_CRECEBER_REAL = GETDATE(),
                           COD_BANCO = %s,
                           COD_AGENCIA = %s,
                           COD_CONTAC = %s,
                           NRO_CARTEIRA = %s,
                           COD_FORMA = %s
                     WHERE COD_EMPRESA = %s
                       AND COD_FILIAL = %s
                       AND NRO_LANCTO_CRECEBER = %s
                       AND COD_PARCELA = %s
                       AND STA_LANCTO_CRECEBER = 'AB'
                    """,
                    (
                        float(paid_val),
                        float(paid_val),
                        float(correcao_val),
                        paid_date_iso,
                        paid_date_iso,
                        int(item.cod_banco),
                        int(item.cod_agencia),
                        int(item.cod_contac),
                        eff_carteira,
                        int(item.cod_forma),
                        int(item.cod_empresa),
                        int(item.cod_filial),
                        int(item.nro_lancamento),
                        cod_parcela_real,
                    ),
                )

                # Passo 2: Atualiza cabeçalho LANCTOS_CRECEBER caso não restem parcelas em aberto
                rem_rows = sql.query(
                    """
                    SELECT COUNT(1) AS CNT
                      FROM LANCTOS_CRECEBERA WITH (NOLOCK)
                     WHERE COD_EMPRESA = %s
                       AND COD_FILIAL = %s
                       AND NRO_LANCTO_CRECEBER = %s
                       AND STA_LANCTO_CRECEBER = 'AB'
                    """,
                    (int(item.cod_empresa), int(item.cod_filial), int(item.nro_lancamento)),
                    max_rows=1,
                )
                rem_cnt = int((rem_rows[0] if rem_rows else {}).get("CNT") or 0)
                if rem_cnt == 0:
                    sql.execute(
                        """
                        UPDATE LANCTOS_CRECEBER
                           SET STA_LANCTO_CRECEBER = 'PG',
                               VLR_LANCTO_PAGO = %s,
                               VLR_LANCTO_RECEBIDO = %s,
                               VLR_LANCTO_CORRECAO = %s,
                               DAT_PAGTO_CRECEBER = %s,
                               DAT_PAGTO_CONTA = %s,
                               DAT_PAGTO_CRECEBER_REAL = GETDATE(),
                               OBS_CRECEBER = %s
                         WHERE COD_EMPRESA = %s
                           AND COD_FILIAL = %s
                           AND NRO_LANCTO_CRECEBER = %s
                           AND STA_LANCTO_CRECEBER = 'AB'
                        """,
                        (
                            float(paid_val),
                            float(paid_val),
                            float(correcao_val),
                            paid_date_iso,
                            paid_date_iso,
                            new_obs,
                            int(item.cod_empresa),
                            int(item.cod_filial),
                            int(item.nro_lancamento),
                        ),
                    )
                settled.append({**item_ref, "status": "PG", "data_pagamento": paid_date_iso})
                _record_audit_log(
                    db,
                    company_id=cid,
                    profile=profile,
                    action="SETTLE",
                    tipo="RECEBER",
                    cod_empresa=item.cod_empresa,
                    cod_filial=item.cod_filial,
                    nro_lancamento=item.nro_lancamento,
                    cod_parcela=cod_parcela_real,
                    parceiro_nome=item.parceiro_nome or "",
                    nro_documento=item.nro_documento or "",
                    reason=item.obs_append,
                    before_data={
                        "status": sta,
                        "valor_total": float(orig_val),
                        "observacao": str(target.get("OBS_CRECEBER") or "").strip(),
                    },
                    after_data={
                        "status": "PG",
                        "data_pagamento": paid_date_iso,
                        "valor_pago": float(paid_val),
                        "cod_banco": int(item.cod_banco),
                        "cod_agencia": int(item.cod_agencia),
                        "cod_contac": int(item.cod_contac),
                        "cod_forma": int(item.cod_forma),
                        "observacao": new_obs,
                    },
                    changes=[
                        {"field": "status", "label": "Status", "from": sta, "to": "PG"},
                        {"field": "valor_pago", "label": "Valor Recebido", "from": 0.0, "to": float(paid_val)},
                        {"field": "data_pagamento", "label": "Data Recebimento", "from": None, "to": paid_date_iso},
                        {"field": "conta_bancaria", "label": "Banco / Ag / Conta", "from": "—", "to": f"B:{item.cod_banco} Ag:{item.cod_agencia} CC:{item.cod_contac}"},
                        {"field": "cod_forma", "label": "Cód. Forma Baixa", "from": "—", "to": int(item.cod_forma)},
                    ],
                )

        except Exception as exc:
            logger.exception(
                "[DailyFinancial][Settle] Erro ao baixar %s #%s company=%s",
                item.tipo,
                item.nro_lancamento,
                cid,
            )
            errors.append({**item_ref, "reason": str(exc)})

    if settled:
        try:
            db.commit()
        except Exception as exc:
            logger.exception("[DailyFinancial][Settle] Aviso ao gravar auditoria PostgreSQL company=%s", cid)
            db.rollback()

    return {
        "success": len(errors) == 0,
        "settled_count": len(settled),
        "skipped_count": len(skipped),
        "error_count": len(errors),
        "settled": settled,
        "skipped": skipped,
        "errors": errors,
    }



# ── Edição Direta de Lançamento em Aberto + Auditoria Imutável ───────────────

class EditTitlePayload(BaseModel):
    tipo: Literal["PAGAR", "RECEBER"]
    cod_empresa: int
    cod_filial: int
    nro_lancamento: int
    cod_parcela: int = 1
    parceiro_nome: Optional[str] = None
    reason: Optional[str] = Field(None, max_length=500, description="Motivo da alteração para o histórico de auditoria")

    # Campos editáveis comuns (CR e CP)
    data_vencimento: Optional[str] = None
    valor_liquido: Optional[float] = Field(None, gt=0)
    cod_forma: Optional[int] = Field(None, ge=0)
    cod_banco: Optional[int] = Field(None, ge=0)
    observacao: Optional[str] = None

    # Campos editáveis específicos de Contas a Receber
    cod_agencia: Optional[int] = Field(None, ge=0)
    cod_contac: Optional[int] = Field(None, ge=0)
    nro_carteira: Optional[str] = None

    # Campos editáveis específicos de Contas a Pagar
    nro_documento: Optional[str] = None
    vlr_desp_cartorio: Optional[float] = Field(None, ge=0)
    cod_departamento: Optional[int] = Field(None, ge=0)
    cod_centro_custo: Optional[int] = Field(None, ge=0)
    cod_grup_desp: Optional[int] = Field(None, ge=0)
    cod_despesa: Optional[int] = Field(None, ge=0)
    linha_digitavel: Optional[str] = None


def _diff_field(changes: List[Dict[str, Any]], field: str, label: str, before_val: Any, after_val: Any) -> None:
    if before_val != after_val:
        changes.append({"field": field, "label": label, "from": before_val, "to": after_val})


@router.patch("/title")
def edit_daily_financial_title(
    payload: EditTitlePayload,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Altera diretamente um lançamento EM ABERTO (`STA_LANCTO_* = 'AB'`) no Horus ERP
    (Contas a Pagar ou Contas a Receber), exigindo privilégio `horus_financeiro_dia_editar`,
    normalizando textos para CAIXA ALTA (Regra 11) e registrando o histórico completo
    (antes/depois/diff/operador/motivo) em `horus_daily_financial_audit` no PostgreSQL.
    """
    profile = _extract_user_profile(current_user)
    is_master = bool(profile["is_master"])
    cid = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)
    _assert_permission(profile, "edit")

    try:
        sql = HorusSQLClient(db, cid)
    except HorusSQLConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    changes: List[Dict[str, Any]] = []

    if payload.tipo == "PAGAR":
        rows = sql.query(
            """
            SELECT TOP 1
                STA_LANCTO_CPAGAR,
                DAT_VENC_CPAGAR,
                VLR_LANCTO_CPAGAR,
                VLR_LANCTO_TOTAL,
                VLR_DESP_CARTORIO,
                COD_FORMA,
                COD_BANCO,
                NRO_DUPLICATA,
                COD_DEPARTAMENTO,
                COD_CENTRO_CUSTO,
                COD_GRUP_DESP,
                COD_DESPESA,
                OBS_CPAGAR,
                LINHA_DIGITAVEL
            FROM LANCTOS_CPAGAR_GERAL WITH (NOLOCK)
            WHERE COD_EMPRESA = %s
              AND COD_FILIAL = %s
              AND NRO_LANCTO_CPAGAR = %s
            """,
            (payload.cod_empresa, payload.cod_filial, payload.nro_lancamento),
            max_rows=1,
        )
        if not rows:
            raise HTTPException(status_code=404, detail=f"Lançamento CP #{payload.nro_lancamento} não encontrado no Horus.")

        cur = rows[0]
        sta = str(cur.get("STA_LANCTO_CPAGAR") or "").strip().upper()
        if sta != "AB":
            raise HTTPException(
                status_code=400,
                detail=f"Somente títulos em aberto ('AB') podem ser alterados. Status atual no Horus: '{sta}'.",
            )

        before_snap = {
            "data_vencimento": _format_iso_date_val(cur.get("DAT_VENC_CPAGAR")),
            "valor_liquido": _safe_float(cur.get("VLR_LANCTO_TOTAL") or cur.get("VLR_LANCTO_CPAGAR")),
            "vlr_desp_cartorio": _safe_float(cur.get("VLR_DESP_CARTORIO")),
            "cod_forma": _parse_int(cur.get("COD_FORMA"), 0),
            "cod_banco": _parse_int(cur.get("COD_BANCO"), 0),
            "nro_documento": str(cur.get("NRO_DUPLICATA") or "").strip(),
            "cod_departamento": _parse_int(cur.get("COD_DEPARTAMENTO"), 0),
            "cod_centro_custo": _parse_int(cur.get("COD_CENTRO_CUSTO"), 0),
            "cod_grup_desp": _parse_int(cur.get("COD_GRUP_DESP"), 0),
            "cod_despesa": _parse_int(cur.get("COD_DESPESA"), 0),
            "observacao": str(cur.get("OBS_CPAGAR") or "").strip(),
            "linha_digitavel": str(cur.get("LINHA_DIGITAVEL") or "").strip(),
        }
        after_snap = dict(before_snap)
        set_clauses: List[str] = []
        set_params: List[Any] = []

        if payload.data_vencimento is not None:
            dt_v = _validate_iso_date(payload.data_vencimento, before_snap["data_vencimento"] or _today_brt_iso(), "data_vencimento")
            if dt_v != before_snap["data_vencimento"]:
                set_clauses.append("DAT_VENC_CPAGAR = %s")
                set_params.append(dt_v)
                after_snap["data_vencimento"] = dt_v
                _diff_field(changes, "data_vencimento", "Vencimento", before_snap["data_vencimento"], dt_v)

        if payload.valor_liquido is not None:
            vl = round(float(payload.valor_liquido), 2)
            if vl != before_snap["valor_liquido"]:
                set_clauses.append("VLR_LANCTO_CPAGAR = %s")
                set_clauses.append("VLR_LANCTO_TOTAL = %s")
                set_params.extend([vl, vl])
                after_snap["valor_liquido"] = vl
                _diff_field(changes, "valor_liquido", "Valor Líquido", before_snap["valor_liquido"], vl)

        if payload.vlr_desp_cartorio is not None:
            vd = round(float(payload.vlr_desp_cartorio), 2)
            if vd != before_snap["vlr_desp_cartorio"]:
                set_clauses.append("VLR_DESP_CARTORIO = %s")
                set_params.append(vd)
                after_snap["vlr_desp_cartorio"] = vd
                _diff_field(changes, "vlr_desp_cartorio", "Desp. Cartório", before_snap["vlr_desp_cartorio"], vd)

        if payload.cod_forma is not None and payload.cod_forma != before_snap["cod_forma"]:
            set_clauses.append("COD_FORMA = %s")
            set_params.append(int(payload.cod_forma) if payload.cod_forma > 0 else None)
            after_snap["cod_forma"] = int(payload.cod_forma)
            _diff_field(changes, "cod_forma", "Cód. Forma Pagto", before_snap["cod_forma"], int(payload.cod_forma))

        if payload.cod_banco is not None and payload.cod_banco != before_snap["cod_banco"]:
            set_clauses.append("COD_BANCO = %s")
            set_params.append(int(payload.cod_banco) if payload.cod_banco > 0 else None)
            after_snap["cod_banco"] = int(payload.cod_banco)
            _diff_field(changes, "cod_banco", "Cód. Banco", before_snap["cod_banco"], int(payload.cod_banco))

        if payload.nro_documento is not None:
            nd = payload.nro_documento.strip().upper()[:12]
            if nd != before_snap["nro_documento"]:
                set_clauses.append("NRO_DUPLICATA = %s")
                set_params.append(nd)
                after_snap["nro_documento"] = nd
                _diff_field(changes, "nro_documento", "Nº Duplicata", before_snap["nro_documento"], nd)

        if payload.cod_departamento is not None and payload.cod_departamento != before_snap["cod_departamento"]:
            set_clauses.append("COD_DEPARTAMENTO = %s")
            set_params.append(int(payload.cod_departamento) if payload.cod_departamento > 0 else None)
            after_snap["cod_departamento"] = int(payload.cod_departamento)
            _diff_field(changes, "cod_departamento", "Cód. Departamento", before_snap["cod_departamento"], int(payload.cod_departamento))

        if payload.cod_centro_custo is not None and payload.cod_centro_custo != before_snap["cod_centro_custo"]:
            set_clauses.append("COD_CENTRO_CUSTO = %s")
            set_params.append(int(payload.cod_centro_custo) if payload.cod_centro_custo > 0 else None)
            after_snap["cod_centro_custo"] = int(payload.cod_centro_custo)
            _diff_field(changes, "cod_centro_custo", "Cód. Centro Custo", before_snap["cod_centro_custo"], int(payload.cod_centro_custo))

        if payload.cod_grup_desp is not None and payload.cod_grup_desp != before_snap["cod_grup_desp"]:
            set_clauses.append("COD_GRUP_DESP = %s")
            set_params.append(int(payload.cod_grup_desp) if payload.cod_grup_desp > 0 else None)
            after_snap["cod_grup_desp"] = int(payload.cod_grup_desp)
            _diff_field(changes, "cod_grup_desp", "Cód. Grupo Desp.", before_snap["cod_grup_desp"], int(payload.cod_grup_desp))

        if payload.cod_despesa is not None and payload.cod_despesa != before_snap["cod_despesa"]:
            set_clauses.append("COD_DESPESA = %s")
            set_params.append(int(payload.cod_despesa) if payload.cod_despesa > 0 else None)
            after_snap["cod_despesa"] = int(payload.cod_despesa)
            _diff_field(changes, "cod_despesa", "Cód. Despesa", before_snap["cod_despesa"], int(payload.cod_despesa))

        if payload.observacao is not None:
            obs = payload.observacao.strip().upper()[:500]
            if obs != before_snap["observacao"]:
                set_clauses.append("OBS_CPAGAR = %s")
                set_params.append(obs)
                after_snap["observacao"] = obs
                _diff_field(changes, "observacao", "Observação", before_snap["observacao"], obs)

        if payload.linha_digitavel is not None:
            ld = payload.linha_digitavel.strip()[:120]
            if ld != before_snap["linha_digitavel"]:
                set_clauses.append("LINHA_DIGITAVEL = %s")
                set_params.append(ld)
                after_snap["linha_digitavel"] = ld
                _diff_field(changes, "linha_digitavel", "Linha Digitável", before_snap["linha_digitavel"], ld)

        if not set_clauses:
            return {"success": True, "changed": False, "message": "Nenhuma alteração detectada neste lançamento.", "changes": []}

        set_clauses.append("DAT_ULT_ATL = GETDATE()")
        try:
            sql.execute(
                f"""
                UPDATE LANCTOS_CPAGAR_GERAL
                   SET {', '.join(set_clauses)}
                 WHERE COD_EMPRESA = %s
                   AND COD_FILIAL = %s
                   AND NRO_LANCTO_CPAGAR = %s
                   AND STA_LANCTO_CPAGAR = 'AB'
                """,
                tuple(set_params + [int(payload.cod_empresa), int(payload.cod_filial), int(payload.nro_lancamento)]),
            )
        except Exception as exc:
            logger.exception("[DailyFinancial][Edit] Erro ao alterar CP #%s company=%s", payload.nro_lancamento, cid)
            raise HTTPException(status_code=502, detail=f"Erro ao gravar alteração no Horus SQL Server: {exc}")

        audit_entry = _record_audit_log(
            db,
            company_id=cid,
            profile=profile,
            action="EDIT",
            tipo="PAGAR",
            cod_empresa=payload.cod_empresa,
            cod_filial=payload.cod_filial,
            nro_lancamento=payload.nro_lancamento,
            cod_parcela=1,
            parceiro_nome=payload.parceiro_nome or "",
            nro_documento=after_snap["nro_documento"],
            reason=payload.reason,
            before_data=before_snap,
            after_data=after_snap,
            changes=changes,
        )
        db.commit()
        db.refresh(audit_entry)
        return {
            "success": True,
            "changed": True,
            "audit_id": audit_entry.id,
            "changes": changes,
            "after": after_snap,
        }

    else:
        # CONTAS A RECEBER (LANCTOS_CRECEBERA + LANCTOS_CRECEBER)
        rows = sql.query(
            """
            SELECT TOP 1
                a.COD_PARCELA,
                a.STA_LANCTO_CRECEBER,
                a.DAT_VENC_CRECEBER AS A_DAT_VENC,
                a.VLR_LANCTO_TOTAL AS A_VLR_TOTAL,
                a.COD_FORMA,
                a.COD_BANCO,
                a.COD_AGENCIA,
                a.COD_CONTAC,
                a.NRO_CARTEIRA,
                r.STA_LANCTO_CRECEBER AS R_STA,
                r.DAT_VENC_CRECEBER AS R_DAT_VENC,
                r.VLR_LANCTO_CRECEBER,
                r.VLR_LANCTO_TOTAL,
                r.OBS_CRECEBER
            FROM LANCTOS_CRECEBERA a WITH (NOLOCK)
            INNER JOIN LANCTOS_CRECEBER r WITH (NOLOCK)
                ON r.COD_EMPRESA = a.COD_EMPRESA
               AND r.COD_FILIAL = a.COD_FILIAL
               AND r.NRO_LANCTO_CRECEBER = a.NRO_LANCTO_CRECEBER
            WHERE a.COD_EMPRESA = %s
              AND a.COD_FILIAL = %s
              AND a.NRO_LANCTO_CRECEBER = %s
              AND a.COD_PARCELA = %s
            """,
            (payload.cod_empresa, payload.cod_filial, payload.nro_lancamento, payload.cod_parcela),
            max_rows=1,
        )
        if not rows:
            raise HTTPException(
                status_code=404,
                detail=f"Lançamento CR #{payload.nro_lancamento}/{payload.cod_parcela} não encontrado no Horus.",
            )

        cur = rows[0]
        sta = str(cur.get("STA_LANCTO_CRECEBER") or cur.get("R_STA") or "").strip().upper()
        if sta != "AB":
            raise HTTPException(
                status_code=400,
                detail=f"Somente títulos em aberto ('AB') podem ser alterados. Status atual no Horus: '{sta}'.",
            )

        before_snap = {
            "data_vencimento": _format_iso_date_val(cur.get("A_DAT_VENC") or cur.get("R_DAT_VENC")),
            "valor_liquido": _safe_float(cur.get("VLR_LANCTO_TOTAL") or cur.get("VLR_LANCTO_CRECEBER")),
            "cod_forma": _parse_int(cur.get("COD_FORMA"), 0),
            "cod_banco": _parse_int(cur.get("COD_BANCO"), 0),
            "cod_agencia": _parse_int(cur.get("COD_AGENCIA"), 0),
            "cod_contac": _parse_int(cur.get("COD_CONTAC"), 0),
            "nro_carteira": str(cur.get("NRO_CARTEIRA") or "").strip(),
            "observacao": str(cur.get("OBS_CRECEBER") or "").strip(),
        }
        after_snap = dict(before_snap)
        set_a: List[str] = []
        params_a: List[Any] = []
        set_r: List[str] = []
        params_r: List[Any] = []

        if payload.data_vencimento is not None:
            dt_v = _validate_iso_date(payload.data_vencimento, before_snap["data_vencimento"] or _today_brt_iso(), "data_vencimento")
            if dt_v != before_snap["data_vencimento"]:
                set_a.append("DAT_VENC_CRECEBER = %s")
                params_a.append(dt_v)
                set_r.append("DAT_VENC_CRECEBER = %s")
                params_r.append(dt_v)
                after_snap["data_vencimento"] = dt_v
                _diff_field(changes, "data_vencimento", "Vencimento", before_snap["data_vencimento"], dt_v)

        if payload.valor_liquido is not None:
            vl = round(float(payload.valor_liquido), 2)
            if vl != before_snap["valor_liquido"]:
                set_a.extend(["VLR_LANCTO_CRECEBER = %s", "VLR_LANCTO_TOTAL = %s"])
                params_a.extend([vl, vl])
                set_r.extend(["VLR_LANCTO_CRECEBER = %s", "VLR_LANCTO_TOTAL = %s"])
                params_r.extend([vl, vl])
                after_snap["valor_liquido"] = vl
                _diff_field(changes, "valor_liquido", "Valor Líquido", before_snap["valor_liquido"], vl)

        if payload.cod_forma is not None and payload.cod_forma != before_snap["cod_forma"]:
            set_a.append("COD_FORMA = %s")
            params_a.append(int(payload.cod_forma) if payload.cod_forma > 0 else None)
            after_snap["cod_forma"] = int(payload.cod_forma)
            _diff_field(changes, "cod_forma", "Cód. Forma Pagto", before_snap["cod_forma"], int(payload.cod_forma))

        if payload.cod_banco is not None and payload.cod_banco != before_snap["cod_banco"]:
            set_a.append("COD_BANCO = %s")
            params_a.append(int(payload.cod_banco) if payload.cod_banco > 0 else None)
            after_snap["cod_banco"] = int(payload.cod_banco)
            _diff_field(changes, "cod_banco", "Cód. Banco", before_snap["cod_banco"], int(payload.cod_banco))

        if payload.cod_agencia is not None and payload.cod_agencia != before_snap["cod_agencia"]:
            set_a.append("COD_AGENCIA = %s")
            params_a.append(int(payload.cod_agencia) if payload.cod_agencia > 0 else None)
            after_snap["cod_agencia"] = int(payload.cod_agencia)
            _diff_field(changes, "cod_agencia", "Cód. Agência", before_snap["cod_agencia"], int(payload.cod_agencia))

        if payload.cod_contac is not None and payload.cod_contac != before_snap["cod_contac"]:
            set_a.append("COD_CONTAC = %s")
            params_a.append(int(payload.cod_contac) if payload.cod_contac > 0 else None)
            after_snap["cod_contac"] = int(payload.cod_contac)
            _diff_field(changes, "cod_contac", "Cód. Conta", before_snap["cod_contac"], int(payload.cod_contac))

        if payload.nro_carteira is not None:
            nc = payload.nro_carteira.strip()[:10]
            if nc != before_snap["nro_carteira"]:
                set_a.append("NRO_CARTEIRA = %s")
                params_a.append(nc or None)
                after_snap["nro_carteira"] = nc
                _diff_field(changes, "nro_carteira", "Carteira", before_snap["nro_carteira"], nc)

        if payload.observacao is not None:
            obs = payload.observacao.strip().upper()[:500]
            if obs != before_snap["observacao"]:
                set_r.append("OBS_CRECEBER = %s")
                params_r.append(obs)
                after_snap["observacao"] = obs
                _diff_field(changes, "observacao", "Observação", before_snap["observacao"], obs)

        if not set_a and not set_r:
            return {"success": True, "changed": False, "message": "Nenhuma alteração detectada neste lançamento.", "changes": []}

        try:
            if set_a:
                set_a.append("DAT_ULT_ATL = GETDATE()")
                sql.execute(
                    f"""
                    UPDATE LANCTOS_CRECEBERA
                       SET {', '.join(set_a)}
                     WHERE COD_EMPRESA = %s
                       AND COD_FILIAL = %s
                       AND NRO_LANCTO_CRECEBER = %s
                       AND COD_PARCELA = %s
                       AND STA_LANCTO_CRECEBER = 'AB'
                    """,
                    tuple(params_a + [int(payload.cod_empresa), int(payload.cod_filial), int(payload.nro_lancamento), int(payload.cod_parcela)]),
                )
            if set_r:
                set_r.append("DAT_ULT_ATL = GETDATE()")
                sql.execute(
                    f"""
                    UPDATE LANCTOS_CRECEBER
                       SET {', '.join(set_r)}
                     WHERE COD_EMPRESA = %s
                       AND COD_FILIAL = %s
                       AND NRO_LANCTO_CRECEBER = %s
                       AND STA_LANCTO_CRECEBER = 'AB'
                    """,
                    tuple(params_r + [int(payload.cod_empresa), int(payload.cod_filial), int(payload.nro_lancamento)]),
                )
        except Exception as exc:
            logger.exception("[DailyFinancial][Edit] Erro ao alterar CR #%s company=%s", payload.nro_lancamento, cid)
            raise HTTPException(status_code=502, detail=f"Erro ao gravar alteração no Horus SQL Server: {exc}")

        audit_entry = _record_audit_log(
            db,
            company_id=cid,
            profile=profile,
            action="EDIT",
            tipo="RECEBER",
            cod_empresa=payload.cod_empresa,
            cod_filial=payload.cod_filial,
            nro_lancamento=payload.nro_lancamento,
            cod_parcela=payload.cod_parcela,
            parceiro_nome=payload.parceiro_nome or "",
            nro_documento=payload.nro_documento or "",
            reason=payload.reason,
            before_data=before_snap,
            after_data=after_snap,
            changes=changes,
        )
        db.commit()
        db.refresh(audit_entry)
        return {
            "success": True,
            "changed": True,
            "audit_id": audit_entry.id,
            "changes": changes,
            "after": after_snap,
        }


# ── Consulta do Histórico de Alterações & Baixas (PostgreSQL Cronuz) ─────────

@router.get("/audit")
def list_daily_financial_audit(
    tipo: Optional[Literal["PAGAR", "RECEBER"]] = Query(None),
    action: Optional[Literal["EDIT", "SETTLE"]] = Query(None),
    nro_lancamento: Optional[int] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Lista o histórico imutável de alterações e baixas executadas pelo Financeiro do Dia
    armazenado no banco PostgreSQL do Cronuz (com diff estruturado De -> Para e operador).
    """
    profile = _extract_user_profile(current_user)
    is_master = bool(profile["is_master"])
    cid = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)
    _assert_permission(profile, "view")

    q = db.query(HorusDailyFinancialAudit).filter(HorusDailyFinancialAudit.company_id == cid)
    if tipo:
        q = q.filter(HorusDailyFinancialAudit.tipo == tipo)
    if action:
        q = q.filter(HorusDailyFinancialAudit.action == action)
    if nro_lancamento:
        q = q.filter(HorusDailyFinancialAudit.nro_lancamento == int(nro_lancamento))
    if search and search.strip():
        like = f"%{search.strip()}%"
        q = q.filter(
            (HorusDailyFinancialAudit.parceiro_nome.ilike(like))
            | (HorusDailyFinancialAudit.user_name.ilike(like))
            | (HorusDailyFinancialAudit.user_email.ilike(like))
            | (HorusDailyFinancialAudit.nro_documento.ilike(like))
            | (HorusDailyFinancialAudit.reason.ilike(like))
        )

    rows = q.order_by(HorusDailyFinancialAudit.created_at.desc(), HorusDailyFinancialAudit.id.desc()).limit(limit).all()

    items: List[Dict[str, Any]] = []
    for row in rows:
        dt_brt = row.created_at.astimezone(BRT_TZ) if row.created_at and row.created_at.tzinfo else row.created_at
        items.append(
            {
                "id": row.id,
                "action": row.action,
                "tipo": row.tipo,
                "cod_empresa": row.cod_empresa,
                "cod_filial": row.cod_filial,
                "nro_lancamento": row.nro_lancamento,
                "cod_parcela": row.cod_parcela,
                "parceiro_nome": row.parceiro_nome,
                "nro_documento": row.nro_documento,
                "user_id": row.user_id,
                "user_name": row.user_name,
                "user_email": row.user_email,
                "reason": row.reason,
                "changes": row.changes_json or [],
                "before": row.before_json,
                "after": row.after_json,
                "created_at": dt_brt.isoformat() if dt_brt else None,
                "created_at_br": dt_brt.strftime("%d/%m/%Y %H:%M:%S") if dt_brt else "",
            }
        )

    return {"total": len(items), "items": items}
