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
from app.models.seller_branch import SellerBranch

logger = logging.getLogger("cronuz.horus_daily_financial")

router = APIRouter(prefix="/horus-direct/daily-financial", tags=["horus-daily-financial"])

BRT_TZ = timezone(timedelta(hours=-3))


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
) -> List[Dict[str, Any]]:
    rows = (
        db.query(SellerBranch)
        .filter(SellerBranch.company_id == company_id, SellerBranch.active == True)
        .order_by(SellerBranch.id.asc())
        .all()
    )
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

    if not branches:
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
) -> Tuple[str, Tuple[Any, ...], str]:
    cte_branches = _build_branches_cte(target_branches)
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
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(BB.NOM_BANCO, ''), N''))) AS NVARCHAR(160)) AS banco_nome,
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
) -> Tuple[str, Tuple[Any, ...], str]:
    cte_branches = _build_branches_cte(target_branches)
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
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(CC.NOM_CENTRO_CUSTO, ''), N''))) AS NVARCHAR(200)) AS centro_custo,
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
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(BB.NOM_BANCO, ''), N''))) AS NVARCHAR(160)) AS banco_nome,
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
        "B.departamento, B.centro_custo, B.grupo_despesa, B.cod_grup_desp, B.despesa, B.cod_despesa, "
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
        "centro_custo": str(r.get("centro_custo") or "").strip(),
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
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    settings = _assert_feature_access(db, cid, is_master)
    branches = _load_seller_branches(db, cid, settings, is_master=is_master)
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
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    settings = _assert_feature_access(db, cid, is_master)

    today_iso = _today_brt_iso()
    d_from = _validate_iso_date(date_from, today_iso, "date_from")
    d_to = _validate_iso_date(date_to, d_from, "date_to")
    if d_to < d_from:
        raise HTTPException(
            status_code=422,
            detail=f"Intervalo de datas inválido: data final ({d_to}) anterior à data inicial ({d_from}).",
        )

    all_branches = _load_seller_branches(db, cid, settings, is_master=is_master)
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

    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    settings = _assert_feature_access(db, cid, is_master)

    today_iso = _today_brt_iso()
    d_from = _validate_iso_date(date_from, today_iso, "date_from")
    d_to = _validate_iso_date(date_to, d_from, "date_to")
    if d_to < d_from:
        raise HTTPException(
            status_code=422,
            detail=f"Intervalo de datas inválido: data final ({d_to}) anterior à data inicial ({d_from}).",
        )

    all_branches = _load_seller_branches(db, cid, settings, is_master=is_master)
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
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)

    try:
        sql = HorusSQLClient(db, cid)
    except HorusSQLConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    bank_accounts: List[Dict[str, Any]] = []
    payment_forms: List[Dict[str, Any]] = []
    expense_groups: List[Dict[str, Any]] = []
    expenses: List[Dict[str, Any]] = []
    errors: List[str] = []

    try:
        rows_b = sql.query(
            """
            SELECT
                cg.COD_EMPRESA,
                cg.COD_FILIAL,
                cg.COD_BANCO,
                b.NOM_BANCO AS NOME_BANCO,
                cg.COD_AGENCIA,
                ag.NOM_AGENCIA AS NOME_AGENCIA,
                cg.COD_CONTAC,
                cg.NUM_CONTAC AS NUM_CC,
                cg.DESC_CONTAC AS NOME_CONTAC,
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
        "warnings": errors,
    }


# ── Baixa Individual ou em Lote (Banco/Agência/Conta por Lançamento) ─────────

class SettleTitleItem(BaseModel):
    tipo: Literal["PAGAR", "RECEBER"]
    cod_empresa: int
    cod_filial: int
    nro_lancamento: int
    cod_parcela: int = 1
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
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)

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

        except Exception as exc:
            logger.exception(
                "[DailyFinancial][Settle] Erro ao baixar %s #%s company=%s",
                item.tipo,
                item.nro_lancamento,
                cid,
            )
            errors.append({**item_ref, "reason": str(exc)})

    return {
        "success": len(errors) == 0,
        "settled_count": len(settled),
        "skipped_count": len(skipped),
        "error_count": len(errors),
        "settled": settled,
        "skipped": skipped,
        "errors": errors,
    }
