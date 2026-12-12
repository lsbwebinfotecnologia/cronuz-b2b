"""
horus_sales_dashboard.py
------------------------
API do Módulo "Dashboard de Vendas — Horus Direct" (Visão Executiva Multi-Loja & Metas).

Recursos:
  - KPIs consolidados em tempo real (Venda Bruta, Líquida, Devoluções, Venda Líquida Real,
    Cupons/NFs, Exemplares, Ticket Médio, PA - Peças por Atendimento, Desconto Médio %,
    Custo Médio Total e Margem Estimada R$ / %)
  - Comparativo automático com período anterior (`prev_period`) ou mesmo período do ano anterior (`prev_year`)
  - Pulso de Hoje ao Vivo (faturamento, cupons, última venda por loja e detecção de loja zerada hoje)
  - Ranking por Local de Estoque (Lojas) com acompanhamento de Meta Mensal, Semáforo de Ritmo (Pacing),
    Projeção de Fechamento, Meta Diária Recalculada e dados do Responsável/WhatsApp para cobrança em 1 toque
  - Evolução Diária (dia a dia + acumulado vs ritmo ideal da meta)
  - Ranking por Editoras (Share %, exemplares, desconto, custo/margem)
  - Ranking por Itens / ISBN com Estoque Atual no escopo e Alerta de Ruptura (RUPTURA / CRÍTICO / ATENÇÃO / OK)
  - Cross-filtering completo (Filial, Local de Estoque multi-select, Editora, Item/ISBN, Devoluções)
  - Gestão de Metas Mensais no PostgreSQL (`horus_sales_goals`) — Meta Geral + Meta por Local + Histórico + Cópia mês anterior

Diretrizes Arquiteturais:
  - 100% READ-ONLY no SQL Server do Horus (`SELECT` + `WITH (NOLOCK)` + parâmetros `%s`).
  - Compatível com `horus_legacy_pagination` (usa `TOP (N)` sem depender de `OFFSET/FETCH`).
  - Respeita `sales_cfops`, `SellerBranch` (`/logistics/branches`) e `user_scope.py` (`allowed_branch_ids`).
  - Cache em memória de curto prazo (TTL 180s) para resposta instantânea no mobile sem sobrecarregar o Horus.
  - Governança via `cmp_settings.horus_sql_feature_dashboard_vendas` (habilitado no Painel Master).
"""

from __future__ import annotations

import calendar
import hashlib
import json
import logging
import re
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional, Set, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.horus_report_compilers import (
    _build_branches_cte,
    build_sargable_cfop_in,
)
from app.core.user_scope import (
    filter_branches_for_user,
    get_user_allowed_branch_ids,
    resolve_target_branches_for_user,
)
from app.db.session import get_db
from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError
from app.models.company_settings import CompanySettings
from app.models.horus_sales_goal import HorusSalesGoal
from app.models.seller_branch import SellerBranch

logger = logging.getLogger("cronuz.horus_sales_dashboard")

router = APIRouter(prefix="/horus-direct/sales-dashboard", tags=["horus-sales-dashboard"])

BRT_TZ = timezone(timedelta(hours=-3))

# Cache em memória leve por empresa/chave (evita martelar o SQL Server do Horus em acessos mobile frequentes)
_OVERVIEW_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_META_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_CONSIGN_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_OVERVIEW_TTL_SECONDS = 180
_META_TTL_SECONDS = 600
_MAX_CACHE_ENTRIES = 250

DEV_CFOP_IN = "'1201','1202','2201','2202','3201','3202','1411','2411'"


# ── Helpers de Data, Usuário e Cache ─────────────────────────────────────────

def _now_brt() -> datetime:
    return datetime.now(BRT_TZ)


def _today_brt() -> date:
    return _now_brt().date()


def _parse_iso_date(raw: Optional[str], fallback: date, field_name: str) -> date:
    s = (raw or "").strip()
    if not s:
        return fallback
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=f"Data '{field_name}' inválida ('{s}'). Utilize o formato YYYY-MM-DD.",
        )


def _validate_year_month(raw: Optional[str]) -> str:
    s = (raw or "").strip()
    if not s:
        return _today_brt().strftime("%Y-%m")
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", s):
        raise HTTPException(
            status_code=422,
            detail=f"Competência inválida ('{s}'). Utilize o formato YYYY-MM (ex: 2026-12).",
        )
    return s


def _prev_year_month(ym: str) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    if m == 1:
        return f"{y - 1:04d}-12"
    return f"{y:04d}-{m - 1:02d}"


def _shift_year_safe(d: date, years_delta: int) -> date:
    target_year = d.year + years_delta
    last_day = calendar.monthrange(target_year, d.month)[1]
    return date(target_year, d.month, min(d.day, last_day))


def _compute_comparison_range(d_from: date, d_to: date, compare_mode: str) -> Optional[Tuple[date, date, str]]:
    if compare_mode == "none":
        return None
    if compare_mode == "prev_year":
        p_from = _shift_year_safe(d_from, -1)
        p_to = _shift_year_safe(d_to, -1)
        return (p_from, p_to, f"{p_from.strftime('%d/%m/%Y')} a {p_to.strftime('%d/%m/%Y')} (Ano Anterior)")

    # Default: prev_period
    # Se for mês fechado ou MTD iniciando no dia 1, compara contra o mesmo intervalo no mês anterior!
    if d_from.day == 1 and d_from.year == d_to.year and d_from.month == d_to.month:
        prev_ym = _prev_year_month(d_from.strftime("%Y-%m"))
        py, pm = int(prev_ym[:4]), int(prev_ym[5:7])
        last_prev = calendar.monthrange(py, pm)[1]
        last_curr = calendar.monthrange(d_from.year, d_from.month)[1]
        p_from = date(py, pm, 1)
        p_to = date(py, pm, last_prev if d_to.day == last_curr else min(d_to.day, last_prev))
        return (p_from, p_to, f"{p_from.strftime('%d/%m/%Y')} a {p_to.strftime('%d/%m/%Y')} (Mês Anterior)")

    span_days = (d_to - d_from).days + 1
    p_to = d_from - timedelta(days=1)
    p_from = p_to - timedelta(days=span_days - 1)
    return (p_from, p_to, f"{p_from.strftime('%d/%m/%Y')} a {p_to.strftime('%d/%m/%Y')} (Período Anterior)")


def _extract_user_profile(current_user: Any) -> Dict[str, Any]:
    if isinstance(current_user, dict):
        uid = current_user.get("id")
        cid = current_user.get("company_id")
        utype = str(current_user.get("type") or "").upper()
        name = str(current_user.get("name") or current_user.get("full_name") or "").strip()
        email = str(current_user.get("email") or "").strip()
    else:
        uid = getattr(current_user, "id", None)
        cid = getattr(current_user, "company_id", None)
        raw_t = getattr(current_user, "type", "")
        utype = str(raw_t.value if hasattr(raw_t, "value") else raw_t).upper()
        name = str(getattr(current_user, "name", None) or getattr(current_user, "full_name", None) or "").strip()
        email = str(getattr(current_user, "email", None) or "").strip()

    is_master = utype == "MASTER" or utype.endswith("MASTER")
    allowed_branch_ids = get_user_allowed_branch_ids(current_user)
    return {
        "user_id": int(uid) if uid else None,
        "company_id": int(cid) if cid else None,
        "is_master": is_master,
        "name": name or email or "Usuário",
        "email": email,
        "allowed_branch_ids": allowed_branch_ids,
        "is_restricted_branches": allowed_branch_ids is not None,
    }


def _resolve_company_id(profile: Dict[str, Any], company_id: Optional[int]) -> int:
    if profile["is_master"] and company_id:
        return int(company_id)
    if profile["company_id"]:
        if company_id and int(company_id) != int(profile["company_id"]) and not profile["is_master"]:
            raise HTTPException(status_code=403, detail="Acesso negado a outra empresa.")
        return int(profile["company_id"])
    if company_id:
        return int(company_id)
    raise HTTPException(status_code=400, detail="Empresa (Seller) não identificada.")


def _assert_feature_access(db: Session, company_id: int, is_master: bool) -> CompanySettings:
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    if not settings:
        raise HTTPException(status_code=404, detail="Configurações da empresa não encontradas.")
    if not settings.horus_sql_enabled:
        raise HTTPException(
            status_code=403,
            detail="Horus SQL Direct não está habilitado para esta empresa.",
        )
    if not is_master and not getattr(settings, "horus_sql_feature_dashboard_vendas", False):
        raise HTTPException(
            status_code=403,
            detail="O módulo 'Dashboard de Vendas (Horus Direct)' não está habilitado para esta empresa. Solicite a ativação no Painel Master.",
        )
    return settings


def _load_company_branches(db: Session, company_id: int, settings: CompanySettings, current_user: Any) -> List[Dict[str, Any]]:
    rows = (
        db.query(SellerBranch)
        .filter(SellerBranch.company_id == company_id, SellerBranch.active == True)
        .order_by(SellerBranch.id.asc())
        .all()
    )
    allowed_rows = filter_branches_for_user(rows, current_user)
    branches: List[Dict[str, Any]] = []
    for idx, b in enumerate(allowed_rows):
        try:
            emp = int(str(b.cod_empresa).strip())
            fil = int(str(b.cod_filial).strip())
        except Exception:
            continue
        locais: List[int] = []
        if b.cod_local and str(b.cod_local).strip().isdigit():
            locais.append(int(str(b.cod_local).strip()))
        if isinstance(b.cod_local_estoque, list):
            for raw_l in b.cod_local_estoque:
                sl = str(raw_l or "").strip()
                if sl.isdigit():
                    vl = int(sl)
                    if vl not in locais:
                        locais.append(vl)
        branches.append({
            "id": int(b.id),
            "nome": str(b.nome or f"Filial {emp}/{fil}").strip(),
            "cod_empresa": emp,
            "cod_filial": fil,
            "locais": locais,
            "is_default": idx == 0,
        })

    if not branches and not get_user_allowed_branch_ids(current_user):
        # Fallback para empresa/filial padrão em cmp_settings se não houver SellerBranch cadastrado
        try:
            emp = int(str(settings.horus_sql_cod_empresa or "1").strip())
            fil = int(str(settings.horus_sql_cod_filial or "1").strip())
        except Exception:
            emp, fil = 1, 1
        branches.append({
            "id": 0,
            "nome": f"Matriz ({emp}/{fil})",
            "cod_empresa": emp,
            "cod_filial": fil,
            "locais": [],
            "is_default": True,
        })

    return branches


def _resolve_consignment_permissions(
    db: Session,
    company_id: int,
    settings: CompanySettings,
    current_user: Any,
    is_master: bool,
) -> Dict[str, Any]:
    """
    Resolve quais visões de Acertos de Consignação estão habilitadas para a empresa e para o login:
      - 'C' (Compra / Fornecedores — lado livraria)
      - 'V' (Venda / Clientes)
      - 'E' (Exposição / Feiras & Eventos)
    """
    if is_master:
        return {
            "can_fornecedores": True,
            "can_clientes": True,
            "can_exposicao": True,
            "any_enabled": True,
            "default_contract_type": "C",
        }

    from app.models.company import Company

    company = db.query(Company).filter(Company.id == company_id).first()

    emp_forn = bool(
        getattr(settings, "horus_sql_feature_dashboard_consig_fornecedores", False)
        or getattr(settings, "horus_sql_feature_consignacao_fornecedores", False)
    )
    emp_cli = bool(
        getattr(settings, "horus_sql_feature_dashboard_consig_clientes", False)
        or (getattr(company, "module_consignment", False) if company else False)
    )
    emp_exp = bool(
        getattr(settings, "horus_sql_feature_dashboard_consig_exposicao", False)
        or emp_forn
        or emp_cli
    )

    raw_allowed = (
        current_user.get("allowed_modules")
        if isinstance(current_user, dict)
        else getattr(current_user, "allowed_modules", None)
    )
    has_restricted = isinstance(raw_allowed, list) and len(raw_allowed) > 0
    allowed_set = {str(x).strip() for x in raw_allowed} if has_restricted else set()

    if not has_restricted or "horus_sql" in allowed_set:
        usr_forn = True
        usr_cli = True
        usr_exp = True
    else:
        has_any_consig_perm = bool(
            allowed_set.intersection({
                "horus_dashboard_consig_fornecedores",
                "horus_dashboard_consig_clientes",
                "horus_dashboard_consig_exposicao",
                "horus_consignacao_fornecedores",
                "consignment",
            })
        )
        if has_any_consig_perm:
            usr_forn = (
                "horus_dashboard_consig_fornecedores" in allowed_set
                or "horus_consignacao_fornecedores" in allowed_set
            )
            usr_cli = (
                "horus_dashboard_consig_clientes" in allowed_set
                or "consignment" in allowed_set
            )
            usr_exp = (
                "horus_dashboard_consig_exposicao" in allowed_set
                or usr_forn
                or usr_cli
            )
        elif "horus_dashboard_vendas" in allowed_set:
            # Se liberou a dashboard sem especificar sub-permissões, herda as flags da empresa
            usr_forn = True
            usr_cli = True
            usr_exp = True
        else:
            usr_forn = False
            usr_cli = False
            usr_exp = False

    can_forn = emp_forn and usr_forn
    can_cli = emp_cli and usr_cli
    can_exp = emp_exp and usr_exp
    any_enabled = can_forn or can_cli or can_exp
    default_type = "C" if can_forn else ("V" if can_cli else ("E" if can_exp else None))

    return {
        "can_fornecedores": can_forn,
        "can_clientes": can_cli,
        "can_exposicao": can_exp,
        "any_enabled": any_enabled,
        "default_contract_type": default_type,
    }


def _invalidate_company_cache(company_id: int) -> None:
    prefix = f"{company_id}:"
    for k in [k for k in _OVERVIEW_CACHE.keys() if k.startswith(prefix)]:
        _OVERVIEW_CACHE.pop(k, None)
    for k in [k for k in _META_CACHE.keys() if k.startswith(prefix)]:
        _META_CACHE.pop(k, None)
    for k in [k for k in _CONSIGN_CACHE.keys() if k.startswith(prefix)]:
        _CONSIGN_CACHE.pop(k, None)


def _prune_cache(cache_dict: Dict[str, Tuple[float, Dict[str, Any]]], ttl: int) -> None:
    if len(cache_dict) <= _MAX_CACHE_ENTRIES:
        return
    now = time.time()
    expired = [k for k, (ts, _) in cache_dict.items() if (now - ts) > ttl]
    for k in expired:
        cache_dict.pop(k, None)
    if len(cache_dict) > _MAX_CACHE_ENTRIES:
        oldest = sorted(cache_dict.items(), key=lambda item: item[1][0])[: len(cache_dict) - _MAX_CACHE_ENTRIES]
        for k, _ in oldest:
            cache_dict.pop(k, None)


def _parse_int_csv(raw: Optional[str]) -> Optional[List[int]]:
    if not raw or not raw.strip():
        return None
    out: List[int] = []
    for part in raw.split(","):
        s = part.strip()
        if s.isdigit():
            v = int(s)
            if v not in out:
                out.append(v)
    return out or None


def _parse_local_keys(raw: Optional[str]) -> Optional[List[Tuple[int, int, int]]]:
    """Formato: 'emp:fil:loc,emp:fil:loc'"""
    if not raw or not raw.strip():
        return None
    out: List[Tuple[int, int, int]] = []
    for part in raw.split(","):
        p = part.strip()
        if not p:
            continue
        bits = p.split(":")
        if len(bits) == 3 and all(b.strip().isdigit() for b in bits):
            tup = (int(bits[0]), int(bits[1]), int(bits[2]))
            if tup not in out:
                out.append(tup)
    return out or None


def _safe_float(v: Any, default: float = 0.0) -> float:
    if v is None:
        return default
    try:
        return float(v)
    except Exception:
        return default


def _safe_int(v: Any, default: int = 0) -> int:
    if v is None:
        return default
    try:
        return int(round(float(v)))
    except Exception:
        return default


def _pct_delta(curr: float, prev: float) -> Optional[float]:
    if prev is None or abs(prev) < 0.005:
        return None
    return round(((curr - prev) / abs(prev)) * 100.0, 2)


def _sanitize_whatsapp(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    digits = re.sub(r"\D+", "", raw)
    if not digits:
        return None
    if len(digits) in (10, 11):
        digits = "55" + digits
    return digits[:20]


# ── Builders SQL READ-ONLY (Horus SQL Server) ────────────────────────────────

def _build_sales_base_cte(
    target_branches: List[Dict[str, Any]],
    sales_cfops_raw: Optional[str],
    dt_from_iso: str,
    dt_to_iso: str,
    include_returns: bool,
    local_keys: Optional[List[Tuple[int, int, int]]],
    editora_filter: Optional[str],
    item_query: Optional[str],
    include_cost: bool = True,
    genero_filter: Optional[str] = None,
) -> Tuple[str, List[Any]]:
    """
    Constrói CTE READ-ONLY (WITH (NOLOCK)) unificando Vendas (`NF_MESTRE` + `NF_ITENS`)
    e Devoluções de Venda (`EDEVSIM` em `NF_MESTRE` + `NF_ENTRADA`), com resolução de
    Local de Estoque (`COALESCE(PV.COD_LOCAL, PF.COD_LOCAL)`), Editora, Item e
    Custo Médio (`OUTER APPLY TOP 1 TABELA_SALDO_ITENS_GERAL`).
    """
    cte_branches, _, _ = _build_branches_cte(target_branches, include_locals=False)
    cfop_in = build_sargable_cfop_in(sales_cfops_raw)
    dt_from = f"{dt_from_iso} 00:00:00"
    dt_to = f"{dt_to_iso} 23:59:59"

    cost_apply_nf = (
        """
        OUTER APPLY (
            SELECT TOP 1
                CAST(CASE
                    WHEN ISNULL(TSG.CUSTO_MEDIO_ESTOQUE, 0) > 0 THEN TSG.CUSTO_MEDIO_ESTOQUE
                    ELSE ISNULL(TSG.CUSTO_MEDIO_ESTOQUE_REAL, 0)
                END AS FLOAT) AS custo_unit
            FROM TABELA_SALDO_ITENS_GERAL TSG WITH (NOLOCK)
            WHERE TSG.COD_EMPRESA = NF.COD_EMPRESA
              AND TSG.COD_FILIAL = NF.COD_FILIAL
              AND TSG.COD_ITEM = NFI.COD_ITEM
        ) CST
        """
        if include_cost
        else ""
    )
    cost_apply_ne = (
        """
        OUTER APPLY (
            SELECT TOP 1
                CAST(CASE
                    WHEN ISNULL(TSG.CUSTO_MEDIO_ESTOQUE, 0) > 0 THEN TSG.CUSTO_MEDIO_ESTOQUE
                    ELSE ISNULL(TSG.CUSTO_MEDIO_ESTOQUE_REAL, 0)
                END AS FLOAT) AS custo_unit
            FROM TABELA_SALDO_ITENS_GERAL TSG WITH (NOLOCK)
            WHERE TSG.COD_EMPRESA = NE.COD_EMPRESA
              AND TSG.COD_FILIAL = NE.COD_FILIAL
              AND TSG.COD_ITEM = INF.COD_ITEM
        ) CST
        """
        if include_cost
        else ""
    )
    custo_unit_expr = "ISNULL(CST.custo_unit, 0.0)" if include_cost else "CAST(0.0 AS FLOAT)"

    local_nome_nf = (
        "CAST(RTRIM(LTRIM(ISNULL(NULLIF(LE.NOM_LOCAL, ''), "
        "CASE WHEN COALESCE(PV.COD_LOCAL, PF.COD_LOCAL) IS NOT NULL "
        "THEN N'LOCAL #' + CAST(COALESCE(PV.COD_LOCAL, PF.COD_LOCAL) AS NVARCHAR(20)) "
        "ELSE N'(SEM LOCAL)' END))) AS NVARCHAR(160))"
    )
    local_nome_ne = (
        "CAST(RTRIM(LTRIM(ISNULL(NULLIF(LE.NOM_LOCAL, ''), "
        "CASE WHEN COALESCE(NE.COD_LOCAL, PF.COD_LOCAL) IS NOT NULL "
        "THEN N'LOCAL #' + CAST(COALESCE(NE.COD_LOCAL, PF.COD_LOCAL) AS NVARCHAR(20)) "
        "ELSE N'(SEM LOCAL)' END))) AS NVARCHAR(160))"
    )

    sales_sql = f"""
        SELECT
            B.branch_id,
            B.filial_nome,
            NF.COD_EMPRESA AS cod_empresa,
            NF.COD_FILIAL AS cod_filial,
            ISNULL(COALESCE(PV.COD_LOCAL, PF.COD_LOCAL), 0) AS cod_local,
            {local_nome_nf} AS local_estoque,
            NF.COD_NF AS cod_nf_venda,
            CAST(NF.DAT_EMISSAO_NF AS DATE) AS data_emissao,
            NF.DAT_EMISSAO_NF AS data_hora_emissao,
            NFI.COD_ITEM AS cod_item,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100)) AS isbn,
            CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(320)) AS titulo,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(ED.NOM_FANTASIA, ''), ISNULL(NULLIF(ED.NOM_EDITORA, ''), N'(SEM EDITORA)')))) AS NVARCHAR(200)) AS editora,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(GN.NOM_GENERO, ''), N'(SEM ASSUNTO)'))) AS NVARCHAR(180)) AS genero,
            CAST(ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS qtd_vendida,
            CAST(0.0 AS FLOAT) AS qtd_devolvida,
            CAST(ISNULL(NFI.VLR_BRUTO_ITEM, ISNULL(NFI.VLR_LIQUIDO_ITEM, 0)) * ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS valor_bruto,
            CAST(ISNULL(NFI.VLR_LIQUIDO_ITEM, 0) * ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS valor_liquido,
            CAST(0.0 AS FLOAT) AS valor_devolvido,
            CAST({custo_unit_expr} * ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS custo_vendido,
            CAST(0.0 AS FLOAT) AS custo_devolvido,
            CAST(CASE WHEN {custo_unit_expr} > 0 THEN ISNULL(NFI.VLR_LIQUIDO_ITEM, 0) * ISNULL(NFI.QTD_ITENS, 0) ELSE 0.0 END AS FLOAT) AS valor_com_custo
        FROM NF_ITENS NFI WITH (NOLOCK)
        INNER JOIN NF_MESTRE NF WITH (NOLOCK)
            ON NF.COD_NF = NFI.COD_NF AND NF.COD_FILIAL = NFI.COD_FILIAL AND NF.COD_EMPRESA = NFI.COD_EMPRESA
        INNER JOIN SelectedBranches B
            ON B.cod_empresa = NF.COD_EMPRESA AND B.cod_filial = NF.COD_FILIAL
        LEFT JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
            ON PF.COD_EMPRESA = NF.COD_EMPRESA AND PF.COD_FILIAL = NF.COD_FILIAL AND PF.COD_PARAM_FISCAL = NF.COD_PARAM_FISCAL
        LEFT JOIN PEDIDOS_VENDA PV WITH (NOLOCK)
            ON PV.COD_EMPRESA = NF.COD_EMPRESA AND PV.COD_FILIAL = NF.COD_FILIAL AND PV.COD_CLI = NF.COD_CLI AND PV.COD_PED_VENDA = NF.COD_PED_VENDA
        LEFT JOIN LOCAL_ESTOQUE LE WITH (NOLOCK)
            ON LE.COD_EMPRESA = NF.COD_EMPRESA AND LE.COD_FILIAL = NF.COD_FILIAL AND LE.COD_LOCAL = COALESCE(PV.COD_LOCAL, PF.COD_LOCAL)
        LEFT JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK) ON I.COD_ITEM = NFI.COD_ITEM
        LEFT JOIN EDITORA ED WITH (NOLOCK) ON ED.COD_EDITORA = I.COD_EDITORA
        LEFT JOIN TABELA_GENERO GN WITH (NOLOCK) ON GN.COD_GENERO = I.COD_GENERO
        {cost_apply_nf}
        WHERE NF.DAT_EMISSAO_NF >= CONVERT(DATETIME, %s, 120)
          AND NF.DAT_EMISSAO_NF <= CONVERT(DATETIME, %s, 120)
          AND ISNULL(NF.SIT_NF, '') NOT IN ('C', 'CAN')
          AND NFI.COD_NATUREZA IN ({cfop_in})
          AND RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) <> 'EDEVSIM'
          AND REPLACE(RTRIM(LTRIM(ISNULL(NFI.COD_NATUREZA, ''))), '.', '') NOT IN ({DEV_CFOP_IN})
    """

    branches_sql = [sales_sql]
    params: List[Any] = [dt_from, dt_to]

    if include_returns:
        returns_mestre_sql = f"""
        SELECT
            B.branch_id,
            B.filial_nome,
            NF.COD_EMPRESA AS cod_empresa,
            NF.COD_FILIAL AS cod_filial,
            ISNULL(COALESCE(PV.COD_LOCAL, PF.COD_LOCAL), 0) AS cod_local,
            {local_nome_nf} AS local_estoque,
            CAST(NULL AS INT) AS cod_nf_venda,
            CAST(NF.DAT_EMISSAO_NF AS DATE) AS data_emissao,
            CAST(NULL AS DATETIME) AS data_hora_emissao,
            NFI.COD_ITEM AS cod_item,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100)) AS isbn,
            CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(320)) AS titulo,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(ED.NOM_FANTASIA, ''), ISNULL(NULLIF(ED.NOM_EDITORA, ''), N'(SEM EDITORA)')))) AS NVARCHAR(200)) AS editora,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(GN.NOM_GENERO, ''), N'(SEM ASSUNTO)'))) AS NVARCHAR(180)) AS genero,
            CAST(0.0 AS FLOAT) AS qtd_vendida,
            CAST(ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS qtd_devolvida,
            CAST(0.0 AS FLOAT) AS valor_bruto,
            CAST(0.0 AS FLOAT) AS valor_liquido,
            CAST(ISNULL(NFI.VLR_LIQUIDO_ITEM, 0) * ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS valor_devolvido,
            CAST(0.0 AS FLOAT) AS custo_vendido,
            CAST({custo_unit_expr} * ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS custo_devolvido,
            CAST(CASE WHEN {custo_unit_expr} > 0 THEN -(ISNULL(NFI.VLR_LIQUIDO_ITEM, 0) * ISNULL(NFI.QTD_ITENS, 0)) ELSE 0.0 END AS FLOAT) AS valor_com_custo
        FROM NF_ITENS NFI WITH (NOLOCK)
        INNER JOIN NF_MESTRE NF WITH (NOLOCK)
            ON NF.COD_NF = NFI.COD_NF AND NF.COD_FILIAL = NFI.COD_FILIAL AND NF.COD_EMPRESA = NFI.COD_EMPRESA
        INNER JOIN SelectedBranches B
            ON B.cod_empresa = NF.COD_EMPRESA AND B.cod_filial = NF.COD_FILIAL
        LEFT JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
            ON PF.COD_EMPRESA = NF.COD_EMPRESA AND PF.COD_FILIAL = NF.COD_FILIAL AND PF.COD_PARAM_FISCAL = NF.COD_PARAM_FISCAL
        LEFT JOIN PEDIDOS_VENDA PV WITH (NOLOCK)
            ON PV.COD_EMPRESA = NF.COD_EMPRESA AND PV.COD_FILIAL = NF.COD_FILIAL AND PV.COD_CLI = NF.COD_CLI AND PV.COD_PED_VENDA = NF.COD_PED_VENDA
        LEFT JOIN LOCAL_ESTOQUE LE WITH (NOLOCK)
            ON LE.COD_EMPRESA = NF.COD_EMPRESA AND LE.COD_FILIAL = NF.COD_FILIAL AND LE.COD_LOCAL = COALESCE(PV.COD_LOCAL, PF.COD_LOCAL)
        LEFT JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK) ON I.COD_ITEM = NFI.COD_ITEM
        LEFT JOIN EDITORA ED WITH (NOLOCK) ON ED.COD_EDITORA = I.COD_EDITORA
        LEFT JOIN TABELA_GENERO GN WITH (NOLOCK) ON GN.COD_GENERO = I.COD_GENERO
        {cost_apply_nf}
        WHERE NF.DAT_EMISSAO_NF >= CONVERT(DATETIME, %s, 120)
          AND NF.DAT_EMISSAO_NF <= CONVERT(DATETIME, %s, 120)
          AND ISNULL(NF.SIT_NF, '') NOT IN ('C', 'CAN')
          AND (
              RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'EDEVSIM'
              OR REPLACE(RTRIM(LTRIM(ISNULL(NFI.COD_NATUREZA, ''))), '.', '') IN ({DEV_CFOP_IN})
          )
        """
        returns_entrada_sql = f"""
        SELECT
            B.branch_id,
            B.filial_nome,
            NE.COD_EMPRESA AS cod_empresa,
            NE.COD_FILIAL AS cod_filial,
            ISNULL(COALESCE(NE.COD_LOCAL, PF.COD_LOCAL), 0) AS cod_local,
            {local_nome_ne} AS local_estoque,
            CAST(NULL AS INT) AS cod_nf_venda,
            CAST(NE.DAT_EMISSAO_NF AS DATE) AS data_emissao,
            CAST(NULL AS DATETIME) AS data_hora_emissao,
            INF.COD_ITEM AS cod_item,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100)) AS isbn,
            CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(320)) AS titulo,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(ED.NOM_FANTASIA, ''), ISNULL(NULLIF(ED.NOM_EDITORA, ''), N'(SEM EDITORA)')))) AS NVARCHAR(200)) AS editora,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(GN.NOM_GENERO, ''), N'(SEM ASSUNTO)'))) AS NVARCHAR(180)) AS genero,
            CAST(0.0 AS FLOAT) AS qtd_vendida,
            CAST(ISNULL(INF.QTD_ITENS, 0) AS FLOAT) AS qtd_devolvida,
            CAST(0.0 AS FLOAT) AS valor_bruto,
            CAST(0.0 AS FLOAT) AS valor_liquido,
            CAST(ISNULL(INF.VLR_LIQUIDO_ITEM, 0) * ISNULL(INF.QTD_ITENS, 0) AS FLOAT) AS valor_devolvido,
            CAST(0.0 AS FLOAT) AS custo_vendido,
            CAST({custo_unit_expr} * ISNULL(INF.QTD_ITENS, 0) AS FLOAT) AS custo_devolvido,
            CAST(CASE WHEN {custo_unit_expr} > 0 THEN -(ISNULL(INF.VLR_LIQUIDO_ITEM, 0) * ISNULL(INF.QTD_ITENS, 0)) ELSE 0.0 END AS FLOAT) AS valor_com_custo
        FROM ITENS_NOTAS_FISCAIS INF WITH (NOLOCK)
        INNER JOIN NF_ENTRADA NE WITH (NOLOCK)
            ON NE.COD_NF_ENTRADA = INF.COD_NF_ENTRADA AND NE.COD_FILIAL = INF.COD_FILIAL AND NE.COD_EMPRESA = INF.COD_EMPRESA
        INNER JOIN SelectedBranches B
            ON B.cod_empresa = NE.COD_EMPRESA AND B.cod_filial = NE.COD_FILIAL
        LEFT JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
            ON PF.COD_EMPRESA = NE.COD_EMPRESA AND PF.COD_FILIAL = NE.COD_FILIAL AND PF.COD_PARAM_FISCAL = NE.COD_PARAM_FISCAL
        LEFT JOIN LOCAL_ESTOQUE LE WITH (NOLOCK)
            ON LE.COD_EMPRESA = NE.COD_EMPRESA AND LE.COD_FILIAL = NE.COD_FILIAL AND LE.COD_LOCAL = COALESCE(NE.COD_LOCAL, PF.COD_LOCAL)
        LEFT JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK) ON I.COD_ITEM = INF.COD_ITEM
        LEFT JOIN EDITORA ED WITH (NOLOCK) ON ED.COD_EDITORA = I.COD_EDITORA
        LEFT JOIN TABELA_GENERO GN WITH (NOLOCK) ON GN.COD_GENERO = I.COD_GENERO
        {cost_apply_ne}
        WHERE NE.DAT_EMISSAO_NF >= CONVERT(DATETIME, %s, 120)
          AND NE.DAT_EMISSAO_NF <= CONVERT(DATETIME, %s, 120)
          AND ISNULL(NE.SIT_NF, '') NOT IN ('C', 'CAN')
          AND (
              RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'EDEVSIM'
              OR REPLACE(RTRIM(LTRIM(ISNULL(INF.COD_NATUREZA, ''))), '.', '') IN ({DEV_CFOP_IN})
          )
        """
        branches_sql.extend([returns_mestre_sql, returns_entrada_sql])
        params.extend([dt_from, dt_to, dt_from, dt_to])

    # Filtros transversais aplicados em BaseRows
    filter_parts: List[str] = ["1 = 1"]
    if local_keys:
        loc_or = " OR ".join(
            f"(U.cod_empresa = {int(e)} AND U.cod_filial = {int(f)} AND U.cod_local = {int(l)})"
            for (e, f, l) in local_keys
        )
        filter_parts.append(f"({loc_or})")

    if editora_filter and editora_filter.strip():
        filter_parts.append("UPPER(U.editora) LIKE UPPER(%s)")
        params.append(f"%{editora_filter.strip()}%")

    if genero_filter and genero_filter.strip():
        filter_parts.append("UPPER(U.genero) LIKE UPPER(%s)")
        params.append(f"%{genero_filter.strip()}%")

    if item_query and item_query.strip():
        iq = item_query.strip()
        like_iq = f"%{iq}%"
        if iq.isdigit():
            filter_parts.append("(U.isbn LIKE %s OR U.titulo LIKE %s OR CAST(U.cod_item AS VARCHAR(30)) = %s)")
            params.extend([like_iq, like_iq, iq])
        else:
            filter_parts.append("(U.isbn LIKE %s OR UPPER(U.titulo) LIKE UPPER(%s))")
            params.extend([like_iq, like_iq])

    cte_sql = f"""
    WITH {cte_branches},
    RawSalesAndReturns AS (
        {"UNION ALL".join(branches_sql)}
    ),
    BaseRows AS (
        SELECT U.*
        FROM RawSalesAndReturns U
        WHERE {" AND ".join(filter_parts)}
    )
    """
    return cte_sql, params


def _fetch_horus_locais(sql_client: HorusSQLClient, branches: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Lista locais de estoque ativos das filiais liberadas no Horus."""
    if not branches:
        return []
    pair_conds = " OR ".join(
        f"(LE.COD_EMPRESA = {int(b['cod_empresa'])} AND LE.COD_FILIAL = {int(b['cod_filial'])})"
        for b in branches
    )
    branch_by_pair: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for b in branches:
        pair = (int(b["cod_empresa"]), int(b["cod_filial"]))
        if pair not in branch_by_pair:
            branch_by_pair[pair] = b

    sql = f"""
        SELECT DISTINCT
            LE.COD_EMPRESA AS cod_empresa,
            LE.COD_FILIAL AS cod_filial,
            LE.COD_LOCAL AS cod_local,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(LE.NOM_LOCAL, ''), N'LOCAL #' + CAST(LE.COD_LOCAL AS NVARCHAR(20))))) AS NVARCHAR(160)) AS nom_local
        FROM LOCAL_ESTOQUE LE WITH (NOLOCK)
        WHERE ({pair_conds})
        ORDER BY LE.COD_EMPRESA, LE.COD_FILIAL, LE.COD_LOCAL
    """
    rows = sql_client.query(sql, max_rows=500)
    out: List[Dict[str, Any]] = []
    seen: Set[Tuple[int, int, int]] = set()
    for r in rows or []:
        emp = _safe_int(r.get("cod_empresa"))
        fil = _safe_int(r.get("cod_filial"))
        loc = _safe_int(r.get("cod_local"))
        tup = (emp, fil, loc)
        if tup in seen:
            continue
        seen.add(tup)
        b_info = branch_by_pair.get((emp, fil))
        # Se a filial em SellerBranch tiver restrição explícita de locais, respeita-a
        if b_info and b_info.get("locais") and loc not in b_info["locais"]:
            continue
        out.append({
            "key": f"{emp}:{fil}:{loc}",
            "cod_empresa": emp,
            "cod_filial": fil,
            "cod_local": loc,
            "nom_local": str(r.get("nom_local") or f"Local #{loc}").strip(),
            "branch_id": b_info["id"] if b_info else 0,
            "filial_nome": b_info["nome"] if b_info else f"Filial {emp}/{fil}",
        })
    return out


def _fetch_horus_editoras(sql_client: HorusSQLClient) -> List[str]:
    sql = """
        SELECT DISTINCT TOP (400)
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(ED.NOM_FANTASIA, ''), ED.NOM_EDITORA))) AS NVARCHAR(200)) AS editora
        FROM EDITORA ED WITH (NOLOCK)
        WHERE RTRIM(LTRIM(ISNULL(NULLIF(ED.NOM_FANTASIA, ''), ISNULL(ED.NOM_EDITORA, '')))) <> ''
        ORDER BY 1 ASC
    """
    try:
        rows = sql_client.query(sql, max_rows=400)
        return [str(r.get("editora") or "").strip() for r in (rows or []) if str(r.get("editora") or "").strip()]
    except Exception as exc:
        logger.warning("[HorusSalesDashboard] Aviso ao listar editoras: %s", exc)
        return []


def _fetch_horus_generos(sql_client: HorusSQLClient) -> List[str]:
    sql = """
        SELECT DISTINCT TOP (400)
            CAST(RTRIM(LTRIM(GN.NOM_GENERO)) AS NVARCHAR(180)) AS genero
        FROM TABELA_GENERO GN WITH (NOLOCK)
        WHERE RTRIM(LTRIM(ISNULL(GN.NOM_GENERO, ''))) <> ''
        ORDER BY 1 ASC
    """
    try:
        rows = sql_client.query(sql, max_rows=400)
        return [str(r.get("genero") or "").strip() for r in (rows or []) if str(r.get("genero") or "").strip()]
    except Exception as exc:
        logger.warning("[HorusSalesDashboard] Aviso ao listar gêneros/assuntos: %s", exc)
        return []


def _fetch_stock_for_items(
    sql_client: HorusSQLClient,
    cod_items: List[int],
    target_branches: List[Dict[str, Any]],
    local_keys: Optional[List[Tuple[int, int, int]]],
) -> Dict[int, int]:
    """
    Busca saldo atual em lote para os Top N itens mais vendidos (alerta de ruptura).
    Respeita os locais filtrados (`local_keys`) ou todos os locais das filiais selecionadas.
    """
    if not cod_items or not target_branches:
        return {}
    cods_in = ", ".join(str(int(c)) for c in cod_items)
    stock_by_item: Dict[int, int] = {}

    if local_keys:
        loc_conds = " OR ".join(
            f"(COD_EMPRESA = {int(e)} AND COD_FILIAL = {int(f)} AND COD_LOCAL = {int(l)})"
            for (e, f, l) in local_keys
        )
        sql_loc = f"""
            SELECT COD_ITEM AS cod_item, SUM(ISNULL(SALDO_TOTAL, 0)) AS saldo
            FROM TABELA_SALDO_ITENS WITH (NOLOCK)
            WHERE COD_ITEM IN ({cods_in})
              AND ({loc_conds})
            GROUP BY COD_ITEM
        """
        try:
            for r in sql_client.query(sql_loc, max_rows=len(cod_items) + 10) or []:
                stock_by_item[_safe_int(r.get("cod_item"))] = _safe_int(r.get("saldo"))
            return stock_by_item
        except Exception as exc:
            logger.warning("[HorusSalesDashboard] Aviso estoque por local: %s", exc)

    # Sem filtro específico de local: verifica se há locais nas filiais, senão usa TABELA_SALDO_ITENS_GERAL
    branches_with_locals = [b for b in target_branches if b.get("locais")]
    branches_no_locals = [b for b in target_branches if not b.get("locais")]

    if branches_with_locals:
        loc_conds = " OR ".join(
            f"(COD_EMPRESA = {int(b['cod_empresa'])} AND COD_FILIAL = {int(b['cod_filial'])} AND COD_LOCAL IN ({', '.join(str(int(l)) for l in b['locais'])}))"
            for b in branches_with_locals
        )
        sql_loc = f"""
            SELECT COD_ITEM AS cod_item, SUM(ISNULL(SALDO_TOTAL, 0)) AS saldo
            FROM TABELA_SALDO_ITENS WITH (NOLOCK)
            WHERE COD_ITEM IN ({cods_in})
              AND ({loc_conds})
            GROUP BY COD_ITEM
        """
        try:
            for r in sql_client.query(sql_loc, max_rows=len(cod_items) + 10) or []:
                ci = _safe_int(r.get("cod_item"))
                stock_by_item[ci] = stock_by_item.get(ci, 0) + _safe_int(r.get("saldo"))
        except Exception as exc:
            logger.warning("[HorusSalesDashboard] Aviso estoque TABELA_SALDO_ITENS: %s", exc)

    if branches_no_locals:
        pair_conds = " OR ".join(
            f"(COD_EMPRESA = {int(b['cod_empresa'])} AND COD_FILIAL = {int(b['cod_filial'])})"
            for b in branches_no_locals
        )
        sql_ger = f"""
            SELECT COD_ITEM AS cod_item,
                   SUM(ISNULL(SALDO_VENDAVEL, 0) - ISNULL(SALDO_RESERVADO_VENDA, 0)) AS saldo
            FROM TABELA_SALDO_ITENS_GERAL WITH (NOLOCK)
            WHERE COD_ITEM IN ({cods_in})
              AND ({pair_conds})
            GROUP BY COD_ITEM
        """
        try:
            for r in sql_client.query(sql_ger, max_rows=len(cod_items) + 10) or []:
                ci = _safe_int(r.get("cod_item"))
                stock_by_item[ci] = stock_by_item.get(ci, 0) + max(0, _safe_int(r.get("saldo")))
        except Exception as exc:
            logger.warning("[HorusSalesDashboard] Aviso estoque TABELA_SALDO_ITENS_GERAL: %s", exc)

    return stock_by_item


# ── Helpers de Cálculo de Metas e Pacing ─────────────────────────────────────

def _compute_goal_metrics(
    realized: float,
    goal_monthly: float,
    d_from: date,
    d_to: date,
    today: date,
) -> Dict[str, Any]:
    """
    Calcula o termômetro de meta (Pacing / Run-rate):
    - Se a visão cobre do dia 1 ao dia atual do mês (MTD) ou mês inteiro: compara contra a meta mensal
      com linha de ritmo ideal (dias decorridos / dias do mês).
    - Se a visão é um recorte curto (ex: Hoje ou 7 dias): também calcula a meta proporcional do período
      (pro-rata) para avaliação justa do ritmo na janela escolhida.
    """
    ym_ref = d_to.strftime("%Y-%m")
    y_ref, m_ref = d_to.year, d_to.month
    days_in_month = calendar.monthrange(y_ref, m_ref)[1]
    period_days = max(1, (d_to - d_from).days + 1)

    is_current_month = (y_ref == today.year and m_ref == today.month)
    is_same_month_range = (d_from.year == d_to.year and d_from.month == d_to.month)
    is_mtd_or_full_month = is_same_month_range and d_from.day == 1 and (
        (is_current_month and d_to >= today) or (not is_current_month and d_to.day == days_in_month)
    )

    if is_current_month:
        days_elapsed_month = max(1, min(today.day, days_in_month))
    elif (y_ref, m_ref) < (today.year, today.month):
        days_elapsed_month = days_in_month
    else:
        days_elapsed_month = 1

    days_remaining_month = max(0, days_in_month - days_elapsed_month)
    ideal_pacing_pct = round((days_elapsed_month / days_in_month) * 100.0, 2)

    goal_m = round(max(0.0, float(goal_monthly or 0.0)), 2)

    if is_mtd_or_full_month:
        goal_period_target = goal_m
    else:
        # Pro-rata para janelas curtas (Hoje, Ontem, 7 dias, etc.)
        goal_period_target = round((goal_m / days_in_month) * period_days, 2) if goal_m > 0 else 0.0

    if goal_m <= 0:
        return {
            "year_month": ym_ref,
            "days_in_month": days_in_month,
            "days_elapsed_month": days_elapsed_month,
            "days_remaining_month": days_remaining_month,
            "period_days": period_days,
            "is_mtd_or_full_month": is_mtd_or_full_month,
            "goal_monthly": 0.0,
            "goal_period_target": 0.0,
            "expected_to_date": 0.0,
            "attainment_pct": None,
            "period_attainment_pct": None,
            "ideal_pacing_pct": ideal_pacing_pct,
            "pacing_delta_pct": None,
            "projected_month_end": round((realized / max(1, days_elapsed_month)) * days_in_month, 2) if is_mtd_or_full_month else None,
            "remaining_amount": 0.0,
            "current_daily_avg": round(realized / period_days, 2),
            "required_daily_avg": 0.0,
            "status": "NO_GOAL",
        }

    expected_to_date = round(goal_m * (days_elapsed_month / days_in_month), 2)
    attainment_pct = round((realized / goal_m) * 100.0, 2)
    period_attainment_pct = round((realized / goal_period_target) * 100.0, 2) if goal_period_target > 0 else None

    if is_mtd_or_full_month:
        pacing_delta_pct = round(attainment_pct - ideal_pacing_pct, 2)
        projected_month_end = round((realized / max(1, days_elapsed_month)) * days_in_month, 2)
        remaining_amount = round(max(0.0, goal_m - realized), 2)
        required_daily_avg = round(
            remaining_amount / days_remaining_month if days_remaining_month > 0 else remaining_amount, 2
        )
        current_daily_avg = round(realized / max(1, days_elapsed_month), 2)
        # Semáforo baseado na distância para o ritmo ideal
        if attainment_pct >= 100.0 or pacing_delta_pct >= -5.0:
            status = "ON_TRACK"
        elif pacing_delta_pct >= -15.0:
            status = "ATTENTION"
        else:
            status = "CRITICAL"
    else:
        # Janela curta (ex: Hoje ou 7 dias): compara realizado da janela vs meta proporcional
        pacing_delta_pct = round((period_attainment_pct or 0.0) - 100.0, 2)
        projected_month_end = None
        remaining_amount = round(max(0.0, goal_period_target - realized), 2)
        required_daily_avg = round(goal_m / days_in_month, 2)
        current_daily_avg = round(realized / period_days, 2)
        if (period_attainment_pct or 0.0) >= 95.0:
            status = "ON_TRACK"
        elif (period_attainment_pct or 0.0) >= 80.0:
            status = "ATTENTION"
        else:
            status = "CRITICAL"

    return {
        "year_month": ym_ref,
        "days_in_month": days_in_month,
        "days_elapsed_month": days_elapsed_month,
        "days_remaining_month": days_remaining_month,
        "period_days": period_days,
        "is_mtd_or_full_month": is_mtd_or_full_month,
        "goal_monthly": goal_m,
        "goal_period_target": goal_period_target,
        "expected_to_date": expected_to_date,
        "attainment_pct": attainment_pct,
        "period_attainment_pct": period_attainment_pct,
        "ideal_pacing_pct": ideal_pacing_pct,
        "pacing_delta_pct": pacing_delta_pct,
        "projected_month_end": projected_month_end,
        "remaining_amount": remaining_amount,
        "current_daily_avg": current_daily_avg,
        "required_daily_avg": required_daily_avg,
        "status": status,
    }


def _compute_margin_metrics(valor_com_custo: float, custo_liquido: float) -> Tuple[float, Optional[float]]:
    if valor_com_custo <= 0.005 or custo_liquido <= 0.005:
        return (0.0, None)
    margem_valor = round(valor_com_custo - custo_liquido, 2)
    margem_pct = round((margem_valor / valor_com_custo) * 100.0, 2)
    return (margem_valor, margem_pct)


# ── Schemas Pydantic para Metas ──────────────────────────────────────────────

class LocalGoalInput(BaseModel):
    cod_empresa: int
    cod_filial: int
    cod_local: int
    local_label: str = ""
    goal_amount: float = Field(default=0.0, ge=0.0)
    responsible_name: Optional[str] = None
    responsible_whatsapp: Optional[str] = None
    notes: Optional[str] = None


class SalesGoalsBulkUpsert(BaseModel):
    year_month: str = Field(..., description="Competência YYYY-MM")
    global_goal_amount: Optional[float] = Field(default=None, ge=0.0)
    global_notes: Optional[str] = None
    locals: List[LocalGoalInput] = Field(default_factory=list)


class CopyGoalsPayload(BaseModel):
    target_year_month: str
    source_year_month: Optional[str] = None
    multiplier: float = Field(default=1.0, ge=0.1, le=5.0)


# ── Endpoints ────────────────────────────────────────────────────────────────

@router.get("/filters-meta")
def get_sales_dashboard_filters_meta(
    company_id: Optional[int] = Query(None),
    force_refresh: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Retorna os metadados para preencher os filtros do dashboard:
    filiais liberadas, locais de estoque do Horus, lista de editoras e permissões.
    """
    profile = _extract_user_profile(current_user)
    cid = _resolve_company_id(profile, company_id)
    settings = _assert_feature_access(db, cid, profile["is_master"])
    branches = _load_company_branches(db, cid, settings, current_user)
    consign_perms = _resolve_consignment_permissions(db, cid, settings, current_user, profile["is_master"])

    scope_sig = ",".join(str(b["id"]) for b in branches)
    cache_key = f"{cid}:meta:{scope_sig}"
    now = time.time()
    if not force_refresh and cache_key in _META_CACHE:
        ts, cached = _META_CACHE[cache_key]
        if (now - ts) < _META_TTL_SECONDS:
            return {
                **cached,
                "today": _today_brt().isoformat(),
                "current_year_month": _today_brt().strftime("%Y-%m"),
                "permissions": {
                    "can_view": True,
                    "can_edit_goals": True,
                    "can_edit_global_goal": not profile["is_restricted_branches"],
                    "is_restricted_branches": profile["is_restricted_branches"],
                },
                "consignment_permissions": consign_perms,
            }

    if not branches:
        return {
            "branches": [],
            "locais": [],
            "editoras": [],
            "generos": [],
            "today": _today_brt().isoformat(),
            "current_year_month": _today_brt().strftime("%Y-%m"),
            "permissions": {
                "can_view": True,
                "can_edit_goals": False,
                "can_edit_global_goal": False,
                "is_restricted_branches": profile["is_restricted_branches"],
            },
            "consignment_permissions": consign_perms,
        }

    try:
        sql_client = HorusSQLClient(db, cid)
        locais = _fetch_horus_locais(sql_client, branches)
        editoras = _fetch_horus_editoras(sql_client)
        generos = _fetch_horus_generos(sql_client)
    except HorusSQLConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.error("[HorusSalesDashboard] Erro ao carregar filtros company=%s: %s", cid, exc)
        raise HTTPException(
            status_code=502,
            detail=f"Não foi possível consultar filiais/locais no Horus SQL Server: {exc}",
        )

    payload = {
        "branches": branches,
        "locais": locais,
        "editoras": editoras,
        "generos": generos,
    }
    _META_CACHE[cache_key] = (now, payload)
    _prune_cache(_META_CACHE, _META_TTL_SECONDS)

    return {
        **payload,
        "today": _today_brt().isoformat(),
        "current_year_month": _today_brt().strftime("%Y-%m"),
        "permissions": {
            "can_view": True,
            "can_edit_goals": True,
            "can_edit_global_goal": not profile["is_restricted_branches"],
            "is_restricted_branches": profile["is_restricted_branches"],
        },
        "consignment_permissions": consign_perms,
    }


@router.get("/overview")
def get_sales_dashboard_overview(
    company_id: Optional[int] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    compare_mode: Literal["prev_period", "prev_year", "none"] = Query("prev_period"),
    branch_ids: Optional[str] = Query(None),
    local_keys: Optional[str] = Query(None),
    editora: Optional[str] = Query(None),
    genero: Optional[str] = Query(None),
    item_query: Optional[str] = Query(None),
    include_returns: bool = Query(True),
    sort_by: Literal["value", "quantity"] = Query("value"),
    top_items_limit: int = Query(50, ge=10, le=200),
    top_publishers_limit: int = Query(50, ge=10, le=200),
    top_genres_limit: int = Query(50, ge=10, le=200),
    force_refresh: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Endpoint principal da Dashboard de Vendas Horus Direct.
    Carrega por padrão o Mês Atual (MTD) com todos os filtros abertos (respeitando escopo do login).
    """
    t0 = time.time()
    profile = _extract_user_profile(current_user)
    cid = _resolve_company_id(profile, company_id)
    settings = _assert_feature_access(db, cid, profile["is_master"])

    today = _today_brt()
    default_from = today.replace(day=1)
    d_from = _parse_iso_date(date_from, default_from, "date_from")
    d_to = _parse_iso_date(date_to, today, "date_to")
    if d_from > d_to:
        raise HTTPException(status_code=422, detail="A data inicial não pode ser maior que a data final.")
    if (d_to - d_from).days > 366:
        raise HTTPException(status_code=422, detail="O intervalo máximo permitido para consulta é de 366 dias.")

    allowed_branches = _load_company_branches(db, cid, settings, current_user)
    if not allowed_branches:
        raise HTTPException(
            status_code=400,
            detail="Nenhuma filial ativa liberada para este usuário. Verifique em Logística > Filiais do Seller.",
        )

    req_branch_ids = _parse_int_csv(branch_ids)
    target_branches = resolve_target_branches_for_user(allowed_branches, req_branch_ids, current_user)
    if not target_branches:
        target_branches = allowed_branches

    parsed_locals = _parse_local_keys(local_keys)
    # Filtra local_keys para pertencerem às filiais permitidas
    allowed_pairs = {(int(b["cod_empresa"]), int(b["cod_filial"])) for b in target_branches}
    if parsed_locals:
        parsed_locals = [lk for lk in parsed_locals if (lk[0], lk[1]) in allowed_pairs] or None

    # Se alguma filial em SellerBranch restringe cod_local e usuário não passou local_keys explícito,
    # mantemos todas as notas da filial ou aplicamos restrição se todas definirem locais
    ed_clean = (editora or "").strip() or None
    gen_clean = (genero or "").strip() or None
    iq_clean = (item_query or "").strip() or None
    ym_ref = d_to.strftime("%Y-%m")

    # Cache key (inclui assinatura de metas para refletir alterações imediatamente)
    goals_rows = (
        db.query(HorusSalesGoal)
        .filter(HorusSalesGoal.company_id == cid, HorusSalesGoal.year_month == ym_ref)
        .all()
    )
    goals_sig = hashlib.md5(
        "|".join(
            f"{g.scope_type}:{g.cod_empresa}:{g.cod_filial}:{g.cod_local}:{g.goal_amount}:{g.updated_at}"
            for g in sorted(goals_rows, key=lambda x: x.id)
        ).encode()
    ).hexdigest()[:12]

    cache_raw = json.dumps(
        {
            "d_from": d_from.isoformat(),
            "d_to": d_to.isoformat(),
            "cmp": compare_mode,
            "b": [b["id"] for b in target_branches],
            "l": parsed_locals,
            "ed": ed_clean,
            "gen": gen_clean,
            "iq": iq_clean,
            "ret": include_returns,
            "sb": sort_by,
            "ti": top_items_limit,
            "tp": top_publishers_limit,
            "tg": top_genres_limit,
            "g": goals_sig,
        },
        sort_keys=True,
    )
    cache_key = f"{cid}:ov:{hashlib.md5(cache_raw.encode()).hexdigest()}"
    now_ts = time.time()
    if not force_refresh and cache_key in _OVERVIEW_CACHE:
        ts, cached_resp = _OVERVIEW_CACHE[cache_key]
        if (now_ts - ts) < _OVERVIEW_TTL_SECONDS:
            return {
                **cached_resp,
                "meta": {
                    **cached_resp.get("meta", {}),
                    "from_cache": True,
                    "cache_age_seconds": int(now_ts - ts),
                },
            }

    try:
        sql_client = HorusSQLClient(db, cid)
    except HorusSQLConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    sales_cfops_raw = getattr(settings, "sales_cfops", None)
    base_cte, base_params = _build_sales_base_cte(
        target_branches=target_branches,
        sales_cfops_raw=sales_cfops_raw,
        dt_from_iso=d_from.isoformat(),
        dt_to_iso=d_to.isoformat(),
        include_returns=include_returns,
        local_keys=parsed_locals,
        editora_filter=ed_clean,
        item_query=iq_clean,
        include_cost=True,
        genero_filter=gen_clean,
    )
    rank_order_sql = (
        "SUM(qtd_vendida - qtd_devolvida) DESC, SUM(valor_liquido - valor_devolvido) DESC"
        if sort_by == "quantity"
        else "SUM(valor_liquido - valor_devolvido) DESC, SUM(qtd_vendida - qtd_devolvida) DESC"
    )

    try:
        # 1. Query principal: agregação por (data_emissao, local) — gera Totais, Série Diária e Ranking de Lojas
        sql_day_local = f"""
            {base_cte}
            SELECT
                data_emissao,
                branch_id,
                filial_nome,
                cod_empresa,
                cod_filial,
                cod_local,
                local_estoque,
                COUNT(DISTINCT cod_nf_venda) AS qtd_cupons,
                COUNT(DISTINCT cod_item) AS qtd_skus,
                SUM(qtd_vendida) AS qtd_vendida,
                SUM(qtd_devolvida) AS qtd_devolvida,
                SUM(valor_bruto) AS valor_bruto,
                SUM(valor_liquido) AS valor_liquido,
                SUM(valor_devolvido) AS valor_devolvido,
                SUM(valor_liquido - valor_devolvido) AS venda_liquida_real,
                SUM(custo_vendido - custo_devolvido) AS custo_liquido,
                SUM(valor_com_custo) AS valor_com_custo,
                MAX(data_hora_emissao) AS ultima_venda_em
            FROM BaseRows
            GROUP BY data_emissao, branch_id, filial_nome, cod_empresa, cod_filial, cod_local, local_estoque
            ORDER BY data_emissao ASC, cod_empresa ASC, cod_filial ASC, cod_local ASC
        """
        day_local_rows = sql_client.query(sql_day_local, params=tuple(base_params), max_rows=10000) or []

        # 2. Ranking por Editoras (TOP N)
        sql_publishers = f"""
            {base_cte}
            SELECT TOP ({int(top_publishers_limit)})
                editora,
                COUNT(DISTINCT cod_nf_venda) AS qtd_cupons,
                COUNT(DISTINCT cod_item) AS qtd_skus,
                SUM(qtd_vendida) AS qtd_vendida,
                SUM(qtd_devolvida) AS qtd_devolvida,
                SUM(valor_bruto) AS valor_bruto,
                SUM(valor_liquido) AS valor_liquido,
                SUM(valor_devolvido) AS valor_devolvido,
                SUM(valor_liquido - valor_devolvido) AS venda_liquida_real,
                SUM(custo_vendido - custo_devolvido) AS custo_liquido,
                SUM(valor_com_custo) AS valor_com_custo
            FROM BaseRows
            GROUP BY editora
            ORDER BY {rank_order_sql}
        """
        pub_rows = sql_client.query(sql_publishers, params=tuple(base_params), max_rows=top_publishers_limit) or []

        # 2B. Ranking por Assunto / Gênero (TABELA_GENERO — TOP N)
        sql_genres = f"""
            {base_cte}
            SELECT TOP ({int(top_genres_limit)})
                genero,
                COUNT(DISTINCT cod_nf_venda) AS qtd_cupons,
                COUNT(DISTINCT cod_item) AS qtd_skus,
                SUM(qtd_vendida) AS qtd_vendida,
                SUM(qtd_devolvida) AS qtd_devolvida,
                SUM(valor_bruto) AS valor_bruto,
                SUM(valor_liquido) AS valor_liquido,
                SUM(valor_devolvido) AS valor_devolvido,
                SUM(valor_liquido - valor_devolvido) AS venda_liquida_real,
                SUM(custo_vendido - custo_devolvido) AS custo_liquido,
                SUM(valor_com_custo) AS valor_com_custo
            FROM BaseRows
            GROUP BY genero
            ORDER BY {rank_order_sql}
        """
        genre_rows = sql_client.query(sql_genres, params=tuple(base_params), max_rows=top_genres_limit) or []

        # 3. Ranking por Itens / ISBN (TOP N)
        sql_items = f"""
            {base_cte}
            SELECT TOP ({int(top_items_limit)})
                cod_item,
                MAX(isbn) AS isbn,
                MAX(titulo) AS titulo,
                MAX(editora) AS editora,
                MAX(genero) AS genero,
                COUNT(DISTINCT cod_nf_venda) AS qtd_cupons,
                COUNT(DISTINCT CAST(cod_empresa AS VARCHAR(10)) + ':' + CAST(cod_filial AS VARCHAR(10)) + ':' + CAST(cod_local AS VARCHAR(10))) AS qtd_locais,
                SUM(qtd_vendida) AS qtd_vendida,
                SUM(qtd_devolvida) AS qtd_devolvida,
                SUM(valor_bruto) AS valor_bruto,
                SUM(valor_liquido) AS valor_liquido,
                SUM(valor_devolvido) AS valor_devolvido,
                SUM(valor_liquido - valor_devolvido) AS venda_liquida_real,
                SUM(custo_vendido - custo_devolvido) AS custo_liquido,
                SUM(valor_com_custo) AS valor_com_custo
            FROM BaseRows
            GROUP BY cod_item
            ORDER BY {rank_order_sql}
        """
        item_rows = sql_client.query(sql_items, params=tuple(base_params), max_rows=top_items_limit) or []

        # 4. Estoque atual em lote dos Top Itens para Alerta de Ruptura
        top_cod_items = [_safe_int(r.get("cod_item")) for r in item_rows if _safe_int(r.get("cod_item")) > 0]
        stock_map = _fetch_stock_for_items(sql_client, top_cod_items, target_branches, parsed_locals)

        # 5. Pulso de HOJE (se hoje não estiver coberto pelo intervalo selecionado)
        today_iso = today.isoformat()
        today_in_range = (d_from <= today <= d_to)
        today_by_local: Dict[Tuple[int, int, int], Dict[str, Any]] = {}
        today_totals = {
            "venda_liquida_real": 0.0,
            "qtd_cupons": 0,
            "qtd_vendida": 0,
            "ultima_venda_em": None,
        }

        if not today_in_range:
            today_cte, today_params = _build_sales_base_cte(
                target_branches=target_branches,
                sales_cfops_raw=sales_cfops_raw,
                dt_from_iso=today_iso,
                dt_to_iso=today_iso,
                include_returns=include_returns,
                local_keys=parsed_locals,
                editora_filter=ed_clean,
                item_query=iq_clean,
                include_cost=False,
                genero_filter=gen_clean,
            )
            sql_today = f"""
                {today_cte}
                SELECT
                    cod_empresa,
                    cod_filial,
                    cod_local,
                    COUNT(DISTINCT cod_nf_venda) AS qtd_cupons,
                    SUM(qtd_vendida) AS qtd_vendida,
                    SUM(valor_liquido - valor_devolvido) AS venda_liquida_real,
                    MAX(data_hora_emissao) AS ultima_venda_em
                FROM BaseRows
                GROUP BY cod_empresa, cod_filial, cod_local
            """
            t_rows = sql_client.query(sql_today, params=tuple(today_params), max_rows=500) or []
            for tr in t_rows:
                lk = (_safe_int(tr.get("cod_empresa")), _safe_int(tr.get("cod_filial")), _safe_int(tr.get("cod_local")))
                vlr = _safe_float(tr.get("venda_liquida_real"))
                cup = _safe_int(tr.get("qtd_cupons"))
                qtd = _safe_int(tr.get("qtd_vendida"))
                ult = tr.get("ultima_venda_em")
                ult_iso = ult.isoformat() if hasattr(ult, "isoformat") else (str(ult) if ult else None)
                today_by_local[lk] = {
                    "venda_liquida_real": round(vlr, 2),
                    "qtd_cupons": cup,
                    "qtd_vendida": qtd,
                    "ultima_venda_em": ult_iso,
                }
                today_totals["venda_liquida_real"] += vlr
                today_totals["qtd_cupons"] += cup
                today_totals["qtd_vendida"] += qtd
                if ult_iso and (today_totals["ultima_venda_em"] is None or ult_iso > today_totals["ultima_venda_em"]):
                    today_totals["ultima_venda_em"] = ult_iso

        # 6. Comparativo com Período Anterior (se ativado)
        cmp_info = _compute_comparison_range(d_from, d_to, compare_mode)
        prev_totals: Optional[Dict[str, Any]] = None
        prev_by_local: Dict[Tuple[int, int, int], float] = {}
        cmp_label: Optional[str] = None

        if cmp_info:
            p_from, p_to, cmp_label = cmp_info
            prev_cte, prev_params = _build_sales_base_cte(
                target_branches=target_branches,
                sales_cfops_raw=sales_cfops_raw,
                dt_from_iso=p_from.isoformat(),
                dt_to_iso=p_to.isoformat(),
                include_returns=include_returns,
                local_keys=parsed_locals,
                editora_filter=ed_clean,
                item_query=iq_clean,
                include_cost=True,
                genero_filter=gen_clean,
            )
            sql_prev = f"""
                {prev_cte}
                SELECT
                    cod_empresa,
                    cod_filial,
                    cod_local,
                    COUNT(DISTINCT cod_nf_venda) AS qtd_cupons,
                    SUM(qtd_vendida) AS qtd_vendida,
                    SUM(qtd_devolvida) AS qtd_devolvida,
                    SUM(valor_bruto) AS valor_bruto,
                    SUM(valor_liquido) AS valor_liquido,
                    SUM(valor_devolvido) AS valor_devolvido,
                    SUM(valor_liquido - valor_devolvido) AS venda_liquida_real,
                    SUM(custo_vendido - custo_devolvido) AS custo_liquido,
                    SUM(valor_com_custo) AS valor_com_custo
                FROM BaseRows
                GROUP BY cod_empresa, cod_filial, cod_local
            """
            p_rows = sql_client.query(sql_prev, params=tuple(prev_params), max_rows=500) or []
            pt_vlr_real = 0.0
            pt_vlr_bruto = 0.0
            pt_vlr_liq = 0.0
            pt_vlr_dev = 0.0
            pt_cupons = 0
            pt_qtd = 0
            pt_custo = 0.0
            pt_vlr_custo = 0.0
            for pr in p_rows:
                lk = (_safe_int(pr.get("cod_empresa")), _safe_int(pr.get("cod_filial")), _safe_int(pr.get("cod_local")))
                v_real = _safe_float(pr.get("venda_liquida_real"))
                prev_by_local[lk] = round(prev_by_local.get(lk, 0.0) + v_real, 2)
                pt_vlr_real += v_real
                pt_vlr_bruto += _safe_float(pr.get("valor_bruto"))
                pt_vlr_liq += _safe_float(pr.get("valor_liquido"))
                pt_vlr_dev += _safe_float(pr.get("valor_devolvido"))
                pt_cupons += _safe_int(pr.get("qtd_cupons"))
                pt_qtd += _safe_int(pr.get("qtd_vendida"))
                pt_custo += _safe_float(pr.get("custo_liquido"))
                pt_vlr_custo += _safe_float(pr.get("valor_com_custo"))

            _, pt_margin_pct = _compute_margin_metrics(pt_vlr_custo, pt_custo)
            prev_totals = {
                "date_from": p_from.isoformat(),
                "date_to": p_to.isoformat(),
                "label": cmp_label,
                "venda_liquida_real": round(pt_vlr_real, 2),
                "valor_bruto": round(pt_vlr_bruto, 2),
                "valor_liquido": round(pt_vlr_liq, 2),
                "valor_devolvido": round(pt_vlr_dev, 2),
                "qtd_cupons": pt_cupons,
                "qtd_vendida": pt_qtd,
                "ticket_medio": round(pt_vlr_real / pt_cupons, 2) if pt_cupons > 0 else 0.0,
                "pa": round(pt_qtd / pt_cupons, 2) if pt_cupons > 0 else 0.0,
                "desconto_pct": round(((pt_vlr_bruto - pt_vlr_liq) / pt_vlr_bruto) * 100.0, 2) if pt_vlr_bruto > 0 else 0.0,
                "margem_pct": pt_margin_pct,
            }

    except HorusSQLConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("[HorusSalesDashboard] Erro SQL Horus company=%s", cid)
        raise HTTPException(
            status_code=502,
            detail=f"Erro ao consultar vendas no Horus SQL Server: {exc}",
        )

    # ── Consolidação em Memória (Totais, Série Diária e Ranking de Locais) ──
    tot_bruto = 0.0
    tot_liq = 0.0
    tot_dev = 0.0
    tot_real = 0.0
    tot_cupons = 0
    tot_qtd = 0.0
    tot_qtd_dev = 0.0
    tot_custo = 0.0
    tot_vlr_custo = 0.0

    daily_acc: Dict[str, Dict[str, Any]] = {}
    local_acc: Dict[Tuple[int, int, int], Dict[str, Any]] = {}

    for r in day_local_rows:
        raw_dt = r.get("data_emissao")
        dt_iso = raw_dt.isoformat()[:10] if hasattr(raw_dt, "isoformat") else str(raw_dt or "")[:10]
        emp = _safe_int(r.get("cod_empresa"))
        fil = _safe_int(r.get("cod_filial"))
        loc = _safe_int(r.get("cod_local"))
        lk = (emp, fil, loc)

        v_bruto = _safe_float(r.get("valor_bruto"))
        v_liq = _safe_float(r.get("valor_liquido"))
        v_dev = _safe_float(r.get("valor_devolvido"))
        v_real = _safe_float(r.get("venda_liquida_real"))
        q_cup = _safe_int(r.get("qtd_cupons"))
        q_v = _safe_float(r.get("qtd_vendida"))
        q_d = _safe_float(r.get("qtd_devolvida"))
        c_liq = _safe_float(r.get("custo_liquido"))
        v_cst = _safe_float(r.get("valor_com_custo"))
        ult = r.get("ultima_venda_em")
        ult_iso = ult.isoformat() if hasattr(ult, "isoformat") else (str(ult) if ult else None)

        tot_bruto += v_bruto
        tot_liq += v_liq
        tot_dev += v_dev
        tot_real += v_real
        tot_cupons += q_cup
        tot_qtd += q_v
        tot_qtd_dev += q_d
        tot_custo += c_liq
        tot_vlr_custo += v_cst

        # Série Diária
        if dt_iso:
            d_entry = daily_acc.setdefault(
                dt_iso,
                {
                    "date": dt_iso,
                    "venda_liquida_real": 0.0,
                    "valor_devolvido": 0.0,
                    "qtd_cupons": 0,
                    "qtd_vendida": 0.0,
                    "custo_liquido": 0.0,
                    "valor_com_custo": 0.0,
                },
            )
            d_entry["venda_liquida_real"] += v_real
            d_entry["valor_devolvido"] += v_dev
            d_entry["qtd_cupons"] += q_cup
            d_entry["qtd_vendida"] += q_v
            d_entry["custo_liquido"] += c_liq
            d_entry["valor_com_custo"] += v_cst

        # Pulso de Hoje quando hoje está dentro do período
        if today_in_range and dt_iso == today_iso:
            t_loc = today_by_local.setdefault(
                lk,
                {"venda_liquida_real": 0.0, "qtd_cupons": 0, "qtd_vendida": 0, "ultima_venda_em": None},
            )
            t_loc["venda_liquida_real"] = round(t_loc["venda_liquida_real"] + v_real, 2)
            t_loc["qtd_cupons"] += q_cup
            t_loc["qtd_vendida"] += int(round(q_v))
            if ult_iso and (t_loc["ultima_venda_em"] is None or ult_iso > t_loc["ultima_venda_em"]):
                t_loc["ultima_venda_em"] = ult_iso

            today_totals["venda_liquida_real"] += v_real
            today_totals["qtd_cupons"] += q_cup
            today_totals["qtd_vendida"] += int(round(q_v))
            if ult_iso and (today_totals["ultima_venda_em"] is None or ult_iso > today_totals["ultima_venda_em"]):
                today_totals["ultima_venda_em"] = ult_iso

        # Acumulador por Local de Estoque
        l_entry = local_acc.setdefault(
            lk,
            {
                "key": f"{emp}:{fil}:{loc}",
                "branch_id": _safe_int(r.get("branch_id")),
                "filial_nome": str(r.get("filial_nome") or f"Filial {emp}/{fil}").strip(),
                "cod_empresa": emp,
                "cod_filial": fil,
                "cod_local": loc,
                "local_estoque": str(r.get("local_estoque") or f"Local #{loc}").strip(),
                "qtd_cupons": 0,
                "qtd_vendida": 0.0,
                "qtd_devolvida": 0.0,
                "valor_bruto": 0.0,
                "valor_liquido": 0.0,
                "valor_devolvido": 0.0,
                "venda_liquida_real": 0.0,
                "custo_liquido": 0.0,
                "valor_com_custo": 0.0,
                "ultima_venda_em": None,
            },
        )
        l_entry["qtd_cupons"] += q_cup
        l_entry["qtd_vendida"] += q_v
        l_entry["qtd_devolvida"] += q_d
        l_entry["valor_bruto"] += v_bruto
        l_entry["valor_liquido"] += v_liq
        l_entry["valor_devolvido"] += v_dev
        l_entry["venda_liquida_real"] += v_real
        l_entry["custo_liquido"] += c_liq
        l_entry["valor_com_custo"] += v_cst
        if ult_iso and (l_entry["ultima_venda_em"] is None or ult_iso > l_entry["ultima_venda_em"]):
            l_entry["ultima_venda_em"] = ult_iso

    # ── Integração com Metas do PostgreSQL (`horus_sales_goals`) ────────────
    global_goal_row: Optional[HorusSalesGoal] = None
    local_goals_map: Dict[Tuple[int, int, int], HorusSalesGoal] = {}
    branch_name_by_pair = {
        (int(b["cod_empresa"]), int(b["cod_filial"])): (int(b["id"]), b["nome"])
        for b in target_branches
    }

    for g in goals_rows:
        if g.scope_type == "GLOBAL":
            global_goal_row = g
        elif g.scope_type == "LOCAL_ESTOQUE":
            lk = (int(g.cod_empresa), int(g.cod_filial), int(g.cod_local))
            if (lk[0], lk[1]) not in allowed_pairs:
                continue
            if parsed_locals and lk not in parsed_locals:
                continue
            local_goals_map[lk] = g
            # Garante que loja com meta cadastrada e R$ 0 de venda apareça no ranking!
            if lk not in local_acc and not ed_clean and not iq_clean:
                bid, bname = branch_name_by_pair.get((lk[0], lk[1]), (0, f"Filial {lk[0]}/{lk[1]}"))
                local_acc[lk] = {
                    "key": f"{lk[0]}:{lk[1]}:{lk[2]}",
                    "branch_id": bid,
                    "filial_nome": bname,
                    "cod_empresa": lk[0],
                    "cod_filial": lk[1],
                    "cod_local": lk[2],
                    "local_estoque": g.local_label or f"Local #{lk[2]}",
                    "qtd_cupons": 0,
                    "qtd_vendida": 0.0,
                    "qtd_devolvida": 0.0,
                    "valor_bruto": 0.0,
                    "valor_liquido": 0.0,
                    "valor_devolvido": 0.0,
                    "venda_liquida_real": 0.0,
                    "custo_liquido": 0.0,
                    "valor_com_custo": 0.0,
                    "ultima_venda_em": None,
                }

    # Determina a Meta Efetiva da visão atual:
    # - Se filtrado por locais/filiais específicos ou login restrito, soma as metas dos locais visíveis
    # - Se visão aberta da rede, usa Meta Global (se > 0) ou soma das metas por local
    is_filtered_scope = bool(
        parsed_locals
        or (req_branch_ids and len(target_branches) < len(allowed_branches))
        or profile["is_restricted_branches"]
    )
    sum_visible_local_goals = sum(float(g.goal_amount or 0) for g in local_goals_map.values())
    raw_global_goal = float(global_goal_row.goal_amount or 0) if global_goal_row else 0.0

    if is_filtered_scope:
        effective_goal_amount = sum_visible_local_goals
        goal_source = "SUM_FILTERED_LOCALS"
    elif raw_global_goal > 0:
        effective_goal_amount = raw_global_goal
        goal_source = "GLOBAL"
    elif sum_visible_local_goals > 0:
        effective_goal_amount = sum_visible_local_goals
        goal_source = "SUM_ALL_LOCALS"
    else:
        effective_goal_amount = 0.0
        goal_source = "NONE"

    # Se filtrado por editora ou item específico, meta de loja/rede é informativa (mantemos referência)
    goal_metrics_global = _compute_goal_metrics(tot_real, effective_goal_amount, d_from, d_to, today)
    goal_metrics_global["goal_source"] = goal_source
    goal_metrics_global["global_goal_configured"] = round(raw_global_goal, 2)
    goal_metrics_global["sum_local_goals"] = round(sum_visible_local_goals, 2)
    goal_metrics_global["updated_by_name"] = global_goal_row.updated_by_name if global_goal_row else None
    goal_metrics_global["updated_at"] = (
        global_goal_row.updated_at.isoformat() if (global_goal_row and global_goal_row.updated_at) else None
    )

    # ── Montagem dos KPIs Principais ────────────────────────────────────────
    tot_ticket = round(tot_real / tot_cupons, 2) if tot_cupons > 0 else 0.0
    tot_pa = round(tot_qtd / tot_cupons, 2) if tot_cupons > 0 else 0.0
    tot_desc_pct = round(((tot_bruto - tot_liq) / tot_bruto) * 100.0, 2) if tot_bruto > 0 else 0.0
    tot_dev_pct = round((tot_dev / tot_liq) * 100.0, 2) if tot_liq > 0 else 0.0
    tot_margem_val, tot_margem_pct = _compute_margin_metrics(tot_vlr_custo, tot_custo)
    tot_custo_cobertura_pct = round((tot_vlr_custo / tot_real) * 100.0, 1) if tot_real > 0 else 0.0

    kpis = {
        "venda_bruta": round(tot_bruto, 2),
        "venda_liquida": round(tot_liq, 2),
        "valor_devolvido": round(tot_dev, 2),
        "devolucao_pct": tot_dev_pct,
        "venda_liquida_real": round(tot_real, 2),
        "qtd_cupons": tot_cupons,
        "qtd_vendida": int(round(tot_qtd)),
        "qtd_devolvida": int(round(tot_qtd_dev)),
        "qtd_liquida": int(round(tot_qtd - tot_qtd_dev)),
        "ticket_medio": tot_ticket,
        "pa": tot_pa,
        "desconto_pct": tot_desc_pct,
        "custo_total": round(tot_custo, 2),
        "margem_estimada_valor": tot_margem_val,
        "margem_estimada_pct": tot_margem_pct,
        "custo_cobertura_pct": min(100.0, max(0.0, tot_custo_cobertura_pct)),
        "deltas": {
            "venda_liquida_real_pct": _pct_delta(tot_real, prev_totals["venda_liquida_real"]) if prev_totals else None,
            "qtd_cupons_pct": _pct_delta(tot_cupons, prev_totals["qtd_cupons"]) if prev_totals else None,
            "qtd_vendida_pct": _pct_delta(tot_qtd, prev_totals["qtd_vendida"]) if prev_totals else None,
            "ticket_medio_pct": _pct_delta(tot_ticket, prev_totals["ticket_medio"]) if prev_totals else None,
            "pa_pct": _pct_delta(tot_pa, prev_totals["pa"]) if prev_totals else None,
            "desconto_pp": round(tot_desc_pct - prev_totals["desconto_pct"], 2) if prev_totals else None,
            "margem_pp": (
                round(tot_margem_pct - prev_totals["margem_pct"], 2)
                if (prev_totals and tot_margem_pct is not None and prev_totals.get("margem_pct") is not None)
                else None
            ),
        },
    }

    today_pulse = {
        "date": today_iso,
        "venda_liquida_real": round(today_totals["venda_liquida_real"], 2),
        "qtd_cupons": today_totals["qtd_cupons"],
        "qtd_vendida": today_totals["qtd_vendida"],
        "ticket_medio": round(today_totals["venda_liquida_real"] / today_totals["qtd_cupons"], 2)
        if today_totals["qtd_cupons"] > 0
        else 0.0,
        "pa": round(today_totals["qtd_vendida"] / today_totals["qtd_cupons"], 2)
        if today_totals["qtd_cupons"] > 0
        else 0.0,
        "ultima_venda_em": today_totals["ultima_venda_em"],
    }

    # ── Montagem do Ranking por Local de Estoque ────────────────────────────
    by_local: List[Dict[str, Any]] = []
    for lk, item in local_acc.items():
        v_real = round(item["venda_liquida_real"], 2)
        v_bruto = round(item["valor_bruto"], 2)
        v_liq = round(item["valor_liquido"], 2)
        v_dev = round(item["valor_devolvido"], 2)
        q_cup = item["qtd_cupons"]
        q_v = int(round(item["qtd_vendida"]))
        q_d = int(round(item["qtd_devolvida"]))
        c_liq = round(item["custo_liquido"], 2)
        m_val, m_pct = _compute_margin_metrics(item["valor_com_custo"], item["custo_liquido"])
        desc_pct = round(((v_bruto - v_liq) / v_bruto) * 100.0, 2) if v_bruto > 0 else 0.0
        dev_pct = round((v_dev / v_liq) * 100.0, 2) if v_liq > 0 else 0.0
        share_pct = round((v_real / tot_real) * 100.0, 2) if tot_real > 0 else 0.0

        g_row = local_goals_map.get(lk)
        g_amt = float(g_row.goal_amount or 0) if g_row else 0.0
        g_metrics = _compute_goal_metrics(v_real, g_amt, d_from, d_to, today)

        t_info = today_by_local.get(lk, {"venda_liquida_real": 0.0, "qtd_cupons": 0, "qtd_vendida": 0, "ultima_venda_em": None})
        prev_v = prev_by_local.get(lk)
        delta_pct = _pct_delta(v_real, prev_v) if (prev_totals is not None and prev_v is not None) else None

        by_local.append({
            "key": item["key"],
            "branch_id": item["branch_id"],
            "filial_nome": item["filial_nome"],
            "cod_empresa": item["cod_empresa"],
            "cod_filial": item["cod_filial"],
            "cod_local": item["cod_local"],
            "local_estoque": item["local_estoque"],
            "venda_bruta": v_bruto,
            "venda_liquida": v_liq,
            "valor_devolvido": v_dev,
            "devolucao_pct": dev_pct,
            "venda_liquida_real": v_real,
            "share_pct": share_pct,
            "share_qtd_pct": round(((q_v - q_d) / max(1.0, tot_qtd - tot_qtd_dev)) * 100.0, 2) if (tot_qtd - tot_qtd_dev) > 0 else 0.0,
            "qtd_cupons": q_cup,
            "qtd_vendida": q_v,
            "qtd_devolvida": q_d,
            "qtd_liquida": max(0, q_v - q_d),
            "ticket_medio": round(v_real / q_cup, 2) if q_cup > 0 else 0.0,
            "pa": round(q_v / q_cup, 2) if q_cup > 0 else 0.0,
            "desconto_pct": desc_pct,
            "custo_total": c_liq,
            "margem_estimada_valor": m_val,
            "margem_estimada_pct": m_pct,
            "delta_prev_pct": delta_pct,
            "prev_venda_liquida_real": prev_v,
            "today_venda_liquida_real": round(t_info["venda_liquida_real"], 2),
            "today_qtd_cupons": t_info["qtd_cupons"],
            "today_qtd_vendida": t_info["qtd_vendida"],
            "ultima_venda_em": t_info["ultima_venda_em"] or item["ultima_venda_em"],
            "no_sales_today": t_info["venda_liquida_real"] <= 0.005,
            "responsible_name": g_row.responsible_name if g_row else None,
            "responsible_whatsapp": g_row.responsible_whatsapp if g_row else None,
            "goal": g_metrics,
        })

    if sort_by == "quantity":
        by_local.sort(key=lambda x: (-x["qtd_liquida"], -x["venda_liquida_real"], x["local_estoque"]))
    else:
        by_local.sort(key=lambda x: (-x["venda_liquida_real"], -x["qtd_liquida"], x["local_estoque"]))

    # ── Montagem da Série Diária (preenchendo dias sem movimento no intervalo) ─
    daily_series: List[Dict[str, Any]] = []
    days_in_ref_month = calendar.monthrange(d_to.year, d_to.month)[1]
    daily_goal_line = round(effective_goal_amount / days_in_ref_month, 2) if effective_goal_amount > 0 else 0.0
    cum_real = 0.0
    cum_goal = 0.0

    # Limita preenchimento contínuo para intervalos de até 95 dias (senão usa os dias com movimento)
    if (d_to - d_from).days <= 95:
        cur_d = d_from
        while cur_d <= d_to:
            d_iso = cur_d.isoformat()
            raw_d = daily_acc.get(d_iso)
            v_real = round(raw_d["venda_liquida_real"], 2) if raw_d else 0.0
            v_dev = round(raw_d["valor_devolvido"], 2) if raw_d else 0.0
            q_cup = raw_d["qtd_cupons"] if raw_d else 0
            q_v = int(round(raw_d["qtd_vendida"])) if raw_d else 0
            _, m_pct = _compute_margin_metrics(raw_d["valor_com_custo"], raw_d["custo_liquido"]) if raw_d else (0.0, None)
            cum_real = round(cum_real + v_real, 2)
            cum_goal = round(cum_goal + daily_goal_line, 2)
            daily_series.append({
                "date": d_iso,
                "label": cur_d.strftime("%d/%m"),
                "weekday": cur_d.weekday(),  # 0=Seg .. 6=Dom
                "venda_liquida_real": v_real,
                "valor_devolvido": v_dev,
                "qtd_cupons": q_cup,
                "qtd_vendida": q_v,
                "margem_pct": m_pct,
                "daily_goal": daily_goal_line,
                "cumulative_real": cum_real,
                "cumulative_goal": cum_goal,
            })
            cur_d += timedelta(days=1)
    else:
        for d_iso in sorted(daily_acc.keys()):
            raw_d = daily_acc[d_iso]
            v_real = round(raw_d["venda_liquida_real"], 2)
            cum_real = round(cum_real + v_real, 2)
            _, m_pct = _compute_margin_metrics(raw_d["valor_com_custo"], raw_d["custo_liquido"])
            daily_series.append({
                "date": d_iso,
                "label": f"{d_iso[8:10]}/{d_iso[5:7]}",
                "weekday": datetime.strptime(d_iso, "%Y-%m-%d").weekday(),
                "venda_liquida_real": v_real,
                "valor_devolvido": round(raw_d["valor_devolvido"], 2),
                "qtd_cupons": raw_d["qtd_cupons"],
                "qtd_vendida": int(round(raw_d["qtd_vendida"])),
                "margem_pct": m_pct,
                "daily_goal": daily_goal_line,
                "cumulative_real": cum_real,
                "cumulative_goal": 0.0,
            })

    # ── Montagem do Ranking por Editoras ────────────────────────────────────
    tot_qtd_liq_all = max(0.0, tot_qtd - tot_qtd_dev)
    by_publisher: List[Dict[str, Any]] = []
    for r in pub_rows:
        v_bruto = round(_safe_float(r.get("valor_bruto")), 2)
        v_liq = round(_safe_float(r.get("valor_liquido")), 2)
        v_dev = round(_safe_float(r.get("valor_devolvido")), 2)
        v_real = round(_safe_float(r.get("venda_liquida_real")), 2)
        q_v = _safe_int(r.get("qtd_vendida"))
        q_d = _safe_int(r.get("qtd_devolvida"))
        q_liq = q_v - q_d
        c_liq = round(_safe_float(r.get("custo_liquido")), 2)
        m_val, m_pct = _compute_margin_metrics(_safe_float(r.get("valor_com_custo")), c_liq)
        by_publisher.append({
            "editora": str(r.get("editora") or "(SEM EDITORA)").strip(),
            "qtd_cupons": _safe_int(r.get("qtd_cupons")),
            "qtd_skus": _safe_int(r.get("qtd_skus")),
            "qtd_vendida": q_v,
            "qtd_devolvida": q_d,
            "qtd_liquida": q_liq,
            "valor_bruto": v_bruto,
            "valor_liquido": v_liq,
            "valor_devolvido": v_dev,
            "venda_liquida_real": v_real,
            "share_pct": round((v_real / tot_real) * 100.0, 2) if tot_real > 0 else 0.0,
            "share_qtd_pct": round((q_liq / tot_qtd_liq_all) * 100.0, 2) if tot_qtd_liq_all > 0 else 0.0,
            "preco_medio": round(v_liq / q_v, 2) if q_v > 0 else 0.0,
            "desconto_pct": round(((v_bruto - v_liq) / v_bruto) * 100.0, 2) if v_bruto > 0 else 0.0,
            "custo_total": c_liq,
            "margem_estimada_valor": m_val,
            "margem_estimada_pct": m_pct,
        })

    # ── Montagem do Ranking por Assunto / Gênero (TABELA_GENERO) ───────────
    by_genre: List[Dict[str, Any]] = []
    for r in genre_rows:
        v_bruto = round(_safe_float(r.get("valor_bruto")), 2)
        v_liq = round(_safe_float(r.get("valor_liquido")), 2)
        v_dev = round(_safe_float(r.get("valor_devolvido")), 2)
        v_real = round(_safe_float(r.get("venda_liquida_real")), 2)
        q_v = _safe_int(r.get("qtd_vendida"))
        q_d = _safe_int(r.get("qtd_devolvida"))
        q_liq = q_v - q_d
        c_liq = round(_safe_float(r.get("custo_liquido")), 2)
        m_val, m_pct = _compute_margin_metrics(_safe_float(r.get("valor_com_custo")), c_liq)
        by_genre.append({
            "genero": str(r.get("genero") or "(SEM ASSUNTO)").strip(),
            "qtd_cupons": _safe_int(r.get("qtd_cupons")),
            "qtd_skus": _safe_int(r.get("qtd_skus")),
            "qtd_vendida": q_v,
            "qtd_devolvida": q_d,
            "qtd_liquida": q_liq,
            "valor_bruto": v_bruto,
            "valor_liquido": v_liq,
            "valor_devolvido": v_dev,
            "venda_liquida_real": v_real,
            "share_pct": round((v_real / tot_real) * 100.0, 2) if tot_real > 0 else 0.0,
            "share_qtd_pct": round((q_liq / tot_qtd_liq_all) * 100.0, 2) if tot_qtd_liq_all > 0 else 0.0,
            "preco_medio": round(v_liq / q_v, 2) if q_v > 0 else 0.0,
            "desconto_pct": round(((v_bruto - v_liq) / v_bruto) * 100.0, 2) if v_bruto > 0 else 0.0,
            "custo_total": c_liq,
            "margem_estimada_valor": m_val,
            "margem_estimada_pct": m_pct,
        })

    # ── Montagem do Ranking por Itens + Alerta de Ruptura ───────────────────
    period_days = max(1, (d_to - d_from).days + 1)
    by_item: List[Dict[str, Any]] = []
    rupture_items: List[Dict[str, Any]] = []

    for r in item_rows:
        ci = _safe_int(r.get("cod_item"))
        v_bruto = round(_safe_float(r.get("valor_bruto")), 2)
        v_liq = round(_safe_float(r.get("valor_liquido")), 2)
        v_dev = round(_safe_float(r.get("valor_devolvido")), 2)
        v_real = round(_safe_float(r.get("venda_liquida_real")), 2)
        q_v = _safe_int(r.get("qtd_vendida"))
        q_d = _safe_int(r.get("qtd_devolvida"))
        q_liq = max(0, q_v - q_d)
        c_liq = round(_safe_float(r.get("custo_liquido")), 2)
        m_val, m_pct = _compute_margin_metrics(_safe_float(r.get("valor_com_custo")), c_liq)
        custo_unit = round(c_liq / q_liq, 2) if (q_liq > 0 and c_liq > 0) else 0.0

        est_atual = stock_map.get(ci, 0)
        media_dia = round(q_liq / period_days, 2)
        cobertura_dias = round(est_atual / media_dia, 1) if media_dia > 0 else None

        if q_liq > 0 and est_atual <= 0:
            rup_status = "RUPTURA"
        elif q_liq > 0 and (est_atual <= 3 or (cobertura_dias is not None and cobertura_dias <= 5.0)):
            rup_status = "CRITICO"
        elif q_liq > 0 and cobertura_dias is not None and cobertura_dias <= 12.0:
            rup_status = "ATENCAO"
        else:
            rup_status = "OK"

        entry = {
            "cod_item": ci,
            "isbn": str(r.get("isbn") or "").strip(),
            "titulo": str(r.get("titulo") or f"Item #{ci}").strip(),
            "editora": str(r.get("editora") or "(SEM EDITORA)").strip(),
            "genero": str(r.get("genero") or "(SEM ASSUNTO)").strip(),
            "qtd_cupons": _safe_int(r.get("qtd_cupons")),
            "qtd_locais": _safe_int(r.get("qtd_locais")),
            "qtd_vendida": q_v,
            "qtd_devolvida": q_d,
            "qtd_liquida": q_liq,
            "valor_bruto": v_bruto,
            "valor_liquido": v_liq,
            "valor_devolvido": v_dev,
            "venda_liquida_real": v_real,
            "share_pct": round((v_real / tot_real) * 100.0, 2) if tot_real > 0 else 0.0,
            "share_qtd_pct": round((q_liq / tot_qtd_liq_all) * 100.0, 2) if tot_qtd_liq_all > 0 else 0.0,
            "preco_medio": round(v_liq / q_v, 2) if q_v > 0 else 0.0,
            "desconto_pct": round(((v_bruto - v_liq) / v_bruto) * 100.0, 2) if v_bruto > 0 else 0.0,
            "custo_unitario": custo_unit,
            "custo_total": c_liq,
            "margem_estimada_valor": m_val,
            "margem_estimada_pct": m_pct,
            "estoque_atual": est_atual,
            "media_vendas_dia": media_dia,
            "cobertura_dias": cobertura_dias,
            "ruptura_status": rup_status,
        }
        by_item.append(entry)
        if rup_status in ("RUPTURA", "CRITICO"):
            rupture_items.append(entry)

    # ── Alertas Inteligentes de Gestão (Pontos de Atenção) ──────────────────
    alerts: List[Dict[str, Any]] = []

    # 1. Lojas sem venda hoje
    zero_today = [l for l in by_local if l["no_sales_today"] and (l["goal"]["goal_monthly"] > 0 or l["venda_liquida_real"] > 0)]
    if zero_today:
        names = ", ".join(l["local_estoque"] for l in zero_today[:4])
        extra = f" (+{len(zero_today) - 4})" if len(zero_today) > 4 else ""
        alerts.append({
            "type": "NO_SALES_TODAY",
            "severity": "danger",
            "title": f"{len(zero_today)} {'loja sem faturamento hoje' if len(zero_today) == 1 else 'lojas sem faturamento hoje'}",
            "detail": f"{names}{extra}. Verifique movimento de caixa ou sincronismo no Horus.",
            "keys": [l["key"] for l in zero_today],
        })

    # 2. Lojas críticas na meta
    critical_goal = [l for l in by_local if l["goal"]["status"] == "CRITICAL"]
    if critical_goal:
        critical_goal.sort(key=lambda x: x["goal"]["pacing_delta_pct"] or 0)
        worst = critical_goal[0]
        alerts.append({
            "type": "GOAL_CRITICAL",
            "severity": "danger",
            "title": f"{len(critical_goal)} {'loja crítica' if len(critical_goal) == 1 else 'lojas críticas'} no ritmo da meta",
            "detail": (
                f"Maior atraso: {worst['local_estoque']} ({worst['goal']['attainment_pct']}% da meta; "
                f"ritmo ideal {worst['goal']['ideal_pacing_pct']}%)."
            ),
            "keys": [l["key"] for l in critical_goal],
        })

    # 3. Desconto médio acima da rede (+3 p.p.)
    high_disc = [
        l for l in by_local
        if l["venda_liquida_real"] > 0 and tot_desc_pct > 0 and (l["desconto_pct"] - tot_desc_pct) >= 3.0
    ]
    if high_disc:
        high_disc.sort(key=lambda x: -x["desconto_pct"])
        top_d = high_disc[0]
        alerts.append({
            "type": "HIGH_DISCOUNT",
            "severity": "warning",
            "title": f"Desconto elevado em {len(high_disc)} {'loja' if len(high_disc) == 1 else 'lojas'}",
            "detail": f"{top_d['local_estoque']} com {top_d['desconto_pct']}% de desconto médio (rede: {tot_desc_pct}%).",
            "keys": [l["key"] for l in high_disc],
        })

    # 4. Ruptura nos Top Best-Sellers
    if rupture_items:
        rup_zero = [i for i in rupture_items if i["ruptura_status"] == "RUPTURA"]
        top_r = rupture_items[0]
        alerts.append({
            "type": "STOCK_RUPTURE",
            "severity": "warning" if not rup_zero else "danger",
            "title": f"{len(rupture_items)} campeões de venda em ruptura ou estoque crítico",
            "detail": f"Destaque: \"{top_r['titulo'][:55]}\" ({top_r['qtd_liquida']} un. vendidas | saldo atual: {top_r['estoque_atual']}).",
            "keys": [str(i["cod_item"]) for i in rupture_items[:10]],
        })

    elapsed_ms = int((time.time() - t0) * 1000)

    response = {
        "period": {
            "date_from": d_from.isoformat(),
            "date_to": d_to.isoformat(),
            "year_month": ym_ref,
            "period_days": period_days,
            "compare_mode": compare_mode,
            "compare_label": cmp_label,
        },
        "kpis": kpis,
        "previous_period": prev_totals,
        "today_pulse": today_pulse,
        "goal_summary": goal_metrics_global,
        "alerts": alerts,
        "daily_series": daily_series,
        "by_local": by_local,
        "by_genre": by_genre,
        "by_publisher": by_publisher,
        "by_item": by_item,
        "meta": {
            "sort_by": sort_by,
            "elapsed_ms": elapsed_ms,
            "from_cache": False,
            "cache_age_seconds": 0,
            "branches_count": len(target_branches),
            "locais_count": len(by_local),
            "include_returns": include_returns,
            "generated_at": _now_brt().isoformat(),
        },
    }

    _OVERVIEW_CACHE[cache_key] = (now_ts, response)
    _prune_cache(_OVERVIEW_CACHE, _OVERVIEW_TTL_SECONDS)
    return response


@router.get("/goals")
def get_sales_goals(
    year_month: Optional[str] = Query(None),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Lista a Meta Geral e as Metas por Local de Estoque de uma competência (YYYY-MM),
    cruzando com os locais disponíveis no Horus (respeitando escopo do login).
    """
    profile = _extract_user_profile(current_user)
    cid = _resolve_company_id(profile, company_id)
    settings = _assert_feature_access(db, cid, profile["is_master"])
    ym = _validate_year_month(year_month)
    branches = _load_company_branches(db, cid, settings, current_user)
    allowed_pairs = {(int(b["cod_empresa"]), int(b["cod_filial"])) for b in branches}

    rows = (
        db.query(HorusSalesGoal)
        .filter(HorusSalesGoal.company_id == cid, HorusSalesGoal.year_month == ym)
        .order_by(HorusSalesGoal.cod_empresa.asc(), HorusSalesGoal.cod_filial.asc(), HorusSalesGoal.cod_local.asc())
        .all()
    )

    global_goal = None
    local_map: Dict[Tuple[int, int, int], HorusSalesGoal] = {}
    for g in rows:
        if g.scope_type == "GLOBAL":
            global_goal = g
        elif g.scope_type == "LOCAL_ESTOQUE":
            lk = (int(g.cod_empresa), int(g.cod_filial), int(g.cod_local))
            if (lk[0], lk[1]) in allowed_pairs:
                local_map[lk] = g

    # Busca locais reais no Horus para facilitar preenchimento de todas as lojas
    horus_locais: List[Dict[str, Any]] = []
    if branches:
        try:
            sql_client = HorusSQLClient(db, cid)
            horus_locais = _fetch_horus_locais(sql_client, branches)
        except Exception as exc:
            logger.warning("[HorusSalesDashboard] Aviso ao listar locais para metas: %s", exc)

    seen_keys: Set[Tuple[int, int, int]] = set()
    locals_payload: List[Dict[str, Any]] = []

    def _serialize_local(
        emp: int, fil: int, loc: int, label: str, filial_nome: str, g: Optional[HorusSalesGoal]
    ) -> Dict[str, Any]:
        return {
            "key": f"{emp}:{fil}:{loc}",
            "cod_empresa": emp,
            "cod_filial": fil,
            "cod_local": loc,
            "local_label": (g.local_label if (g and g.local_label) else label),
            "filial_nome": filial_nome,
            "goal_amount": round(float(g.goal_amount or 0), 2) if g else 0.0,
            "responsible_name": g.responsible_name if g else "",
            "responsible_whatsapp": g.responsible_whatsapp if g else "",
            "notes": g.notes if g else "",
            "updated_by_name": g.updated_by_name if g else None,
            "updated_by_email": g.updated_by_email if g else None,
            "updated_at": g.updated_at.isoformat() if (g and g.updated_at) else None,
            "history": (g.history_json or [])[:10] if g else [],
        }

    for hl in horus_locais:
        lk = (hl["cod_empresa"], hl["cod_filial"], hl["cod_local"])
        seen_keys.add(lk)
        locals_payload.append(
            _serialize_local(lk[0], lk[1], lk[2], hl["nom_local"], hl["filial_nome"], local_map.get(lk))
        )

    # Inclui eventuais locais que possuem meta salva mas não retornaram em LOCAL_ESTOQUE
    for lk, g in local_map.items():
        if lk not in seen_keys:
            locals_payload.append(
                _serialize_local(lk[0], lk[1], lk[2], g.local_label or f"Local #{lk[2]}", f"Filial {lk[0]}/{lk[1]}", g)
            )

    sum_local_goals = round(sum(x["goal_amount"] for x in locals_payload), 2)

    return {
        "year_month": ym,
        "can_edit_global_goal": not profile["is_restricted_branches"],
        "global_goal": {
            "goal_amount": round(float(global_goal.goal_amount or 0), 2) if global_goal else 0.0,
            "notes": global_goal.notes if global_goal else "",
            "updated_by_name": global_goal.updated_by_name if global_goal else None,
            "updated_by_email": global_goal.updated_by_email if global_goal else None,
            "updated_at": global_goal.updated_at.isoformat() if (global_goal and global_goal.updated_at) else None,
            "history": (global_goal.history_json or [])[:15] if global_goal else [],
        },
        "sum_local_goals": sum_local_goals,
        "locals": locals_payload,
    }


@router.put("/goals")
def upsert_sales_goals(
    payload: SalesGoalsBulkUpsert,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Salva/atualiza a Meta Geral e/ou Metas por Local de Estoque para a competência `year_month`,
    registrando usuário responsável pela alteração e histórico.
    """
    profile = _extract_user_profile(current_user)
    cid = _resolve_company_id(profile, company_id)
    settings = _assert_feature_access(db, cid, profile["is_master"])
    ym = _validate_year_month(payload.year_month)
    branches = _load_company_branches(db, cid, settings, current_user)
    allowed_pairs = {(int(b["cod_empresa"]), int(b["cod_filial"])) for b in branches}
    now_dt = _now_brt()

    def _append_history(existing_hist: Any, old_val: float, new_val: float) -> List[Dict[str, Any]]:
        hist = list(existing_hist) if isinstance(existing_hist, list) else []
        if abs(old_val - new_val) >= 0.01 or not hist:
            hist.insert(0, {
                "at": now_dt.isoformat(),
                "user_id": profile["user_id"],
                "user_name": profile["name"],
                "user_email": profile["email"],
                "old_goal": round(old_val, 2),
                "new_goal": round(new_val, 2),
            })
        return hist[:20]

    # 1. Meta Global (somente para logins sem restrição de filial)
    if payload.global_goal_amount is not None:
        if profile["is_restricted_branches"]:
            raise HTTPException(
                status_code=403,
                detail="Seu perfil possui acesso restrito por filial e não pode alterar a Meta Geral da rede.",
            )
        new_global = round(float(payload.global_goal_amount), 2)
        g_row = (
            db.query(HorusSalesGoal)
            .filter(
                HorusSalesGoal.company_id == cid,
                HorusSalesGoal.year_month == ym,
                HorusSalesGoal.scope_type == "GLOBAL",
                HorusSalesGoal.cod_empresa == 0,
                HorusSalesGoal.cod_filial == 0,
                HorusSalesGoal.cod_local == 0,
            )
            .first()
        )
        if g_row:
            old_val = float(g_row.goal_amount or 0)
            g_row.goal_amount = Decimal(str(new_global))
            if payload.global_notes is not None:
                g_row.notes = payload.global_notes.strip()[:500] or None
            g_row.updated_by_user_id = profile["user_id"]
            g_row.updated_by_name = profile["name"][:180]
            g_row.updated_by_email = profile["email"][:180]
            g_row.updated_at = now_dt
            g_row.history_json = _append_history(g_row.history_json, old_val, new_global)
        else:
            g_row = HorusSalesGoal(
                company_id=cid,
                year_month=ym,
                scope_type="GLOBAL",
                cod_empresa=0,
                cod_filial=0,
                cod_local=0,
                local_label="Meta Geral da Rede",
                goal_amount=Decimal(str(new_global)),
                notes=(payload.global_notes.strip()[:500] if payload.global_notes else None),
                updated_by_user_id=profile["user_id"],
                updated_by_name=profile["name"][:180],
                updated_by_email=profile["email"][:180],
                history_json=_append_history([], 0.0, new_global),
                created_at=now_dt,
                updated_at=now_dt,
            )
            db.add(g_row)

    # 2. Metas por Local de Estoque
    saved_locals = 0
    for loc_in in payload.locals:
        pair = (int(loc_in.cod_empresa), int(loc_in.cod_filial))
        if pair not in allowed_pairs:
            raise HTTPException(
                status_code=403,
                detail=f"Seu usuário não tem permissão para alterar metas da filial {pair[0]}/{pair[1]}.",
            )
        new_amt = round(float(loc_in.goal_amount or 0), 2)
        clean_wpp = _sanitize_whatsapp(loc_in.responsible_whatsapp)
        clean_resp = (loc_in.responsible_name or "").strip()[:140] or None
        clean_notes = (loc_in.notes or "").strip()[:500] or None
        clean_label = (loc_in.local_label or "").strip()[:180] or f"Local #{loc_in.cod_local}"

        existing = (
            db.query(HorusSalesGoal)
            .filter(
                HorusSalesGoal.company_id == cid,
                HorusSalesGoal.year_month == ym,
                HorusSalesGoal.scope_type == "LOCAL_ESTOQUE",
                HorusSalesGoal.cod_empresa == int(loc_in.cod_empresa),
                HorusSalesGoal.cod_filial == int(loc_in.cod_filial),
                HorusSalesGoal.cod_local == int(loc_in.cod_local),
            )
            .first()
        )
        if existing:
            old_val = float(existing.goal_amount or 0)
            changed = (
                abs(old_val - new_amt) >= 0.01
                or (existing.responsible_name or "") != (clean_resp or "")
                or (existing.responsible_whatsapp or "") != (clean_wpp or "")
                or (existing.notes or "") != (clean_notes or "")
            )
            if changed:
                existing.local_label = clean_label
                existing.goal_amount = Decimal(str(new_amt))
                existing.responsible_name = clean_resp
                existing.responsible_whatsapp = clean_wpp
                existing.notes = clean_notes
                existing.updated_by_user_id = profile["user_id"]
                existing.updated_by_name = profile["name"][:180]
                existing.updated_by_email = profile["email"][:180]
                existing.updated_at = now_dt
                if abs(old_val - new_amt) >= 0.01:
                    existing.history_json = _append_history(existing.history_json, old_val, new_amt)
                saved_locals += 1
        elif new_amt > 0 or clean_resp or clean_wpp:
            db.add(
                HorusSalesGoal(
                    company_id=cid,
                    year_month=ym,
                    scope_type="LOCAL_ESTOQUE",
                    cod_empresa=int(loc_in.cod_empresa),
                    cod_filial=int(loc_in.cod_filial),
                    cod_local=int(loc_in.cod_local),
                    local_label=clean_label,
                    goal_amount=Decimal(str(new_amt)),
                    responsible_name=clean_resp,
                    responsible_whatsapp=clean_wpp,
                    notes=clean_notes,
                    updated_by_user_id=profile["user_id"],
                    updated_by_name=profile["name"][:180],
                    updated_by_email=profile["email"][:180],
                    history_json=_append_history([], 0.0, new_amt),
                    created_at=now_dt,
                    updated_at=now_dt,
                )
            )
            saved_locals += 1

    db.commit()
    _invalidate_company_cache(cid)

    return {
        "success": True,
        "year_month": ym,
        "saved_locals": saved_locals,
        "message": f"Metas de {ym} salvas com sucesso.",
    }


@router.post("/goals/copy-previous")
def copy_sales_goals_from_previous_month(
    payload: CopyGoalsPayload,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Copia metas (e responsáveis/WhatsApp das lojas) de uma competência anterior para `target_year_month`,
    com multiplicador opcional (ex: 1.05 para +5%, 1.10 para +10%).
    """
    profile = _extract_user_profile(current_user)
    cid = _resolve_company_id(profile, company_id)
    settings = _assert_feature_access(db, cid, profile["is_master"])
    target_ym = _validate_year_month(payload.target_year_month)
    source_ym = _validate_year_month(payload.source_year_month) if payload.source_year_month else _prev_year_month(target_ym)

    if source_ym == target_ym:
        raise HTTPException(status_code=422, detail="A competência de origem deve ser diferente da competência de destino.")

    branches = _load_company_branches(db, cid, settings, current_user)
    allowed_pairs = {(int(b["cod_empresa"]), int(b["cod_filial"])) for b in branches}

    source_rows = (
        db.query(HorusSalesGoal)
        .filter(HorusSalesGoal.company_id == cid, HorusSalesGoal.year_month == source_ym)
        .all()
    )
    if not source_rows:
        raise HTTPException(
            status_code=404,
            detail=f"Nenhuma meta encontrada em {source_ym} para copiar.",
        )

    now_dt = _now_brt()
    copied = 0
    for src in source_rows:
        if src.scope_type == "GLOBAL" and profile["is_restricted_branches"]:
            continue
        if src.scope_type == "LOCAL_ESTOQUE" and (int(src.cod_empresa), int(src.cod_filial)) not in allowed_pairs:
            continue

        new_amt = round(float(src.goal_amount or 0) * float(payload.multiplier or 1.0), 2)
        existing = (
            db.query(HorusSalesGoal)
            .filter(
                HorusSalesGoal.company_id == cid,
                HorusSalesGoal.year_month == target_ym,
                HorusSalesGoal.scope_type == src.scope_type,
                HorusSalesGoal.cod_empresa == src.cod_empresa,
                HorusSalesGoal.cod_filial == src.cod_filial,
                HorusSalesGoal.cod_local == src.cod_local,
            )
            .first()
        )
        if existing:
            old_val = float(existing.goal_amount or 0)
            hist = list(existing.history_json) if isinstance(existing.history_json, list) else []
            hist.insert(0, {
                "at": now_dt.isoformat(),
                "user_id": profile["user_id"],
                "user_name": profile["name"],
                "user_email": profile["email"],
                "old_goal": round(old_val, 2),
                "new_goal": new_amt,
            })
            existing.goal_amount = Decimal(str(new_amt))
            existing.local_label = src.local_label
            existing.responsible_name = src.responsible_name
            existing.responsible_whatsapp = src.responsible_whatsapp
            existing.updated_by_user_id = profile["user_id"]
            existing.updated_by_name = profile["name"][:180]
            existing.updated_by_email = profile["email"][:180]
            existing.updated_at = now_dt
            existing.history_json = hist[:20]
        else:
            db.add(
                HorusSalesGoal(
                    company_id=cid,
                    year_month=target_ym,
                    scope_type=src.scope_type,
                    cod_empresa=src.cod_empresa,
                    cod_filial=src.cod_filial,
                    cod_local=src.cod_local,
                    local_label=src.local_label,
                    goal_amount=Decimal(str(new_amt)),
                    responsible_name=src.responsible_name,
                    responsible_whatsapp=src.responsible_whatsapp,
                    notes=src.notes,
                    updated_by_user_id=profile["user_id"],
                    updated_by_name=profile["name"][:180],
                    updated_by_email=profile["email"][:180],
                    history_json=[{
                        "at": now_dt.isoformat(),
                        "user_id": profile["user_id"],
                        "user_name": profile["name"],
                        "user_email": profile["email"],
                        "old_goal": 0.0,
                        "new_goal": new_amt,
                    }],
                    created_at=now_dt,
                    updated_at=now_dt,
                )
            )
        copied += 1

    db.commit()
    _invalidate_company_cache(cid)

    return {
        "success": True,
        "source_year_month": source_ym,
        "target_year_month": target_ym,
        "copied_count": copied,
        "message": f"{copied} metas copiadas de {source_ym} para {target_ym}.",
    }



# ═════════════════════════════════════════════════════════════════════════════
# VISÃO DASHBOARD DE ACERTOS DE CONSIGNAÇÃO (COMPRA 'C' | VENDA 'V' | EXPOSIÇÃO 'E')
# ═════════════════════════════════════════════════════════════════════════════

def _classify_fin_status(
    qtd_titulos: int,
    qtd_pagos: int,
    qtd_vencidos: int,
    valor_pago: float,
    valor_aberto: float,
    valor_vencido: float,
    is_receivable: bool,
) -> Tuple[str, str]:
    paid_code = "RECEBIDO" if is_receivable else "PAGO"
    paid_label = "Recebido" if is_receivable else "Pago"
    if qtd_titulos <= 0 and valor_pago <= 0.005 and valor_aberto <= 0.005:
        return ("SEM_FINANCEIRO", "Sem títulos")
    if valor_vencido > 0.005 or qtd_vencidos > 0:
        return ("VENCIDO", "Vencido")
    if valor_aberto <= 0.005 and (valor_pago > 0.005 or qtd_pagos > 0):
        return (paid_code, paid_label)
    if valor_pago > 0.005 and valor_aberto > 0.005:
        return ("PARCIAL", "Parcial")
    return ("ABERTO", "A vencer")


def _format_branch_pairs_where(target_branches: List[Dict[str, Any]], alias: str) -> str:
    pairs = sorted({(int(b["cod_empresa"]), int(b["cod_filial"])) for b in target_branches})
    return "(" + " OR ".join(
        f"({alias}.COD_EMPRESA = {e} AND {alias}.COD_FILIAL = {f})" for (e, f) in pairs
    ) + ")"


def _build_consignment_sql_pack(
    contract_type: str,
    target_branches: List[Dict[str, Any]],
    dt_from_iso: str,
    dt_to_iso: str,
    partner_cod: Optional[int],
    partner_query: Optional[str],
    editora_filter: Optional[str],
    item_query: Optional[str],
    top_limit: int,
    sort_by: str = "value",
    genero_filter: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Monta o pacote de queries READ-ONLY (WITH (NOLOCK)) para Acertos de Consignação:
      - 'C': Fornecedores / Compra (NF_ENTRADA + ITENS_NOTAS_FISCAIS + LANCTOS_CPAGAR_GERAL + CONTRATO 'C')
      - 'V': Clientes / Venda (NF_MESTRE + NF_ITENS + LANCTOS_CRECEBER + CONTRATO 'V')
      - 'E': Feiras & Eventos / Exposição (NF_MESTRE + NF_ITENS + LANCTOS_CRECEBER + CONTRATO 'E')
    """
    dt_from = f"{dt_from_iso} 00:00:00"
    dt_to = f"{dt_to_iso} 23:59:59"
    p_clean = (partner_query or "").strip()
    ed_clean = (editora_filter or "").strip()
    gen_clean = (genero_filter or "").strip()
    iq_clean = (item_query or "").strip()
    c_item_order_sql = (
        "SUM(CAST(ISNULL(INF.QTD_ITENS, 0) AS FLOAT)) DESC, SUM(CAST(ISNULL(INF.VLR_LIQUIDO_ITEM, 0) * ISNULL(INF.QTD_ITENS, 0) AS FLOAT)) DESC"
        if sort_by == "quantity"
        else "SUM(CAST(ISNULL(INF.VLR_LIQUIDO_ITEM, 0) * ISNULL(INF.QTD_ITENS, 0) AS FLOAT)) DESC, SUM(CAST(ISNULL(INF.QTD_ITENS, 0) AS FLOAT)) DESC"
    )
    v_item_order_sql = (
        "SUM(CAST(ISNULL(NFI.QTD_ITENS, 0) AS FLOAT)) DESC, SUM(CAST(ISNULL(NFI.VLR_LIQUIDO_ITEM, 0) * ISNULL(NFI.QTD_ITENS, 0) AS FLOAT)) DESC"
        if sort_by == "quantity"
        else "SUM(CAST(ISNULL(NFI.VLR_LIQUIDO_ITEM, 0) * ISNULL(NFI.QTD_ITENS, 0) AS FLOAT)) DESC, SUM(CAST(ISNULL(NFI.QTD_ITENS, 0) AS FLOAT)) DESC"
    )

    if contract_type == "C":
        where_pairs_ne = _format_branch_pairs_where(target_branches, "NE")
        where_pairs_c = _format_branch_pairs_where(target_branches, "C")

        nf_extra: List[str] = []
        nf_params: List[Any] = [dt_from, dt_to]
        if partner_cod and partner_cod > 0:
            nf_extra.append("ISNULL(NE.COD_FORNECEDOR, 0) = %s")
            nf_params.append(int(partner_cod))
        if p_clean:
            nf_extra.append("UPPER(ISNULL(F.NOM_PARCEIRO, '')) LIKE UPPER(%s)")
            nf_params.append(f"%{p_clean}%")
        if ed_clean or gen_clean or iq_clean:
            sub_parts: List[str] = []
            if ed_clean:
                sub_parts.append("UPPER(ISNULL(NULLIF(EDX.NOM_FANTASIA, ''), ISNULL(EDX.NOM_EDITORA, ''))) LIKE UPPER(%s)")
                nf_params.append(f"%{ed_clean}%")
            if gen_clean:
                sub_parts.append("UPPER(ISNULL(GNX.NOM_GENERO, '')) LIKE UPPER(%s)")
                nf_params.append(f"%{gen_clean}%")
            if iq_clean:
                like_iq = f"%{iq_clean}%"
                if iq_clean.isdigit():
                    sub_parts.append("(IX.COD_BARRA_ITEM LIKE %s OR IX.COD_ISBN_ITEM LIKE %s OR CAST(INFX.COD_ITEM AS VARCHAR(30)) = %s)")
                    nf_params.extend([like_iq, like_iq, iq_clean])
                else:
                    sub_parts.append("(IX.COD_BARRA_ITEM LIKE %s OR UPPER(ISNULL(IX.NOM_ITEM, '')) LIKE UPPER(%s))")
                    nf_params.extend([like_iq, like_iq])
            nf_extra.append(
                "EXISTS (SELECT 1 FROM ITENS_NOTAS_FISCAIS INFX WITH (NOLOCK) "
                "LEFT JOIN ITENS_ESTOQUE_GERAL IX WITH (NOLOCK) ON IX.COD_ITEM = INFX.COD_ITEM "
                "LEFT JOIN EDITORA EDX WITH (NOLOCK) ON EDX.COD_EDITORA = IX.COD_EDITORA "
                "LEFT JOIN TABELA_GENERO GNX WITH (NOLOCK) ON GNX.COD_GENERO = IX.COD_GENERO "
                "WHERE INFX.COD_EMPRESA = NE.COD_EMPRESA AND INFX.COD_FILIAL = NE.COD_FILIAL "
                f"AND INFX.COD_NF_ENTRADA = NE.COD_NF_ENTRADA AND {' AND '.join(sub_parts)})"
            )
        nf_extra_sql = (" AND " + " AND ".join(nf_extra)) if nf_extra else ""

        sql_settlements = f"""
            SELECT
                NE.COD_EMPRESA AS cod_empresa,
                NE.COD_FILIAL AS cod_filial,
                NE.COD_NF_ENTRADA AS cod_nf,
                CAST(RTRIM(LTRIM(ISNULL(CAST(NE.NRO_NOTA_FISCAL AS VARCHAR(40)), CAST(NE.COD_NF_ENTRADA AS VARCHAR(40))))) AS NVARCHAR(40)) AS nro_nf,
                CAST(COALESCE(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) AS DATE) AS data_acerto,
                ISNULL(NE.COD_FORNECEDOR, 0) AS cod_parceiro,
                CAST(RTRIM(LTRIM(ISNULL(NULLIF(F.NOM_PARCEIRO, ''), N'Fornecedor #' + CAST(ISNULL(NE.COD_FORNECEDOR, 0) AS NVARCHAR(20))))) AS NVARCHAR(250)) AS parceiro_nome,
                CAST(RTRIM(LTRIM(ISNULL(F.DOC_PARCEIRO, ''))) AS NVARCHAR(40)) AS parceiro_doc,
                ISNULL(NE.COD_CTR, 0) AS cod_ctr,
                CAST(RTRIM(LTRIM(ISNULL(C.DESC_COD_CTR, ''))) AS NVARCHAR(160)) AS desc_ctr,
                CAST(RTRIM(LTRIM(ISNULL(PF.DESC_PARAM_FISCAL, ''))) AS NVARCHAR(160)) AS desc_operacao,
                CAST(ISNULL(NE.VLR_LIQUIDO_NF, 0) AS FLOAT) AS valor_nf,
                CAST(ISNULL(IT.valor_bruto, ISNULL(NE.VLR_LIQUIDO_NF, 0)) AS FLOAT) AS valor_bruto,
                CAST(ISNULL(IT.qtd_exemplares, 0) AS FLOAT) AS qtd_exemplares,
                ISNULL(IT.qtd_skus, 0) AS qtd_skus,
                ISNULL(CP.qtd_titulos, 0) AS qtd_titulos,
                ISNULL(CP.qtd_pagos, 0) AS qtd_pagos,
                ISNULL(CP.qtd_vencidos, 0) AS qtd_vencidos,
                CAST(ISNULL(CP.vlr_pago, 0) AS FLOAT) AS vlr_pago,
                CAST(ISNULL(CP.vlr_aberto, 0) AS FLOAT) AS vlr_aberto,
                CAST(ISNULL(CP.vlr_vencido, 0) AS FLOAT) AS vlr_vencido
            FROM NF_ENTRADA NE WITH (NOLOCK)
            INNER JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
                ON PF.COD_EMPRESA = NE.COD_EMPRESA AND PF.COD_FILIAL = NE.COD_FILIAL AND PF.COD_PARAM_FISCAL = NE.COD_PARAM_FISCAL
            LEFT JOIN TPO_MOVIMENTACAO TM WITH (NOLOCK) ON TM.COD_MOVTO = PF.COD_MOVTO
            LEFT JOIN CONTRATO C WITH (NOLOCK)
                ON C.COD_EMPRESA = NE.COD_EMPRESA AND C.COD_FILIAL = NE.COD_FILIAL AND C.COD_CTR = NE.COD_CTR
            OUTER APPLY (
                SELECT TOP 1
                    CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FORNECEDOR, FG.NOM_FANTASIA))) AS NVARCHAR(250)) AS NOM_PARCEIRO,
                    CAST(RTRIM(LTRIM(ISNULL(NULLIF(FG.CNPF_CNPJ, ''), ISNULL(FG.CPF, '')))) AS NVARCHAR(40)) AS DOC_PARCEIRO
                FROM FORNECEDORES_GERAL FG WITH (NOLOCK)
                WHERE FG.COD_EMPRESA = NE.COD_EMPRESA
                  AND FG.COD_FILIAL = NE.COD_FILIAL
                  AND FG.COD_FORNECEDOR = NE.COD_FORNECEDOR
                  AND (NE.COD_GRP_FORNECEDOR IS NULL OR FG.COD_GRP_FORNECEDOR = NE.COD_GRP_FORNECEDOR)
            ) F
            OUTER APPLY (
                SELECT
                    SUM(ISNULL(INF.QTD_ITENS, 0)) AS qtd_exemplares,
                    COUNT(DISTINCT INF.COD_ITEM) AS qtd_skus,
                    SUM(ISNULL(INF.VLR_BRUTO_ITEM, ISNULL(INF.VLR_LIQUIDO_ITEM, 0)) * ISNULL(INF.QTD_ITENS, 0)) AS valor_bruto
                FROM ITENS_NOTAS_FISCAIS INF WITH (NOLOCK)
                WHERE INF.COD_EMPRESA = NE.COD_EMPRESA
                  AND INF.COD_FILIAL = NE.COD_FILIAL
                  AND INF.COD_NF_ENTRADA = NE.COD_NF_ENTRADA
            ) IT
            OUTER APPLY (
                SELECT
                    COUNT(*) AS qtd_titulos,
                    SUM(CASE WHEN LP.STA_LANCTO_CPAGAR = 'PG' THEN 1 ELSE 0 END) AS qtd_pagos,
                    SUM(CASE WHEN LP.STA_LANCTO_CPAGAR = 'AB' AND LP.DAT_VENC_CPAGAR < CAST(GETDATE() AS DATE) THEN 1 ELSE 0 END) AS qtd_vencidos,
                    SUM(CASE WHEN LP.STA_LANCTO_CPAGAR = 'PG'
                        THEN ISNULL(LP.VLR_LANCTO_PAGO, ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)))
                        ELSE ISNULL(LP.VLR_LANCTO_PAGO, 0) END) AS vlr_pago,
                    SUM(CASE WHEN LP.STA_LANCTO_CPAGAR = 'AB' THEN
                        CASE WHEN ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(LP.VLR_LANCTO_PAGO, 0) > 0
                             THEN ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(LP.VLR_LANCTO_PAGO, 0)
                             ELSE ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) END
                        ELSE 0 END) AS vlr_aberto,
                    SUM(CASE WHEN LP.STA_LANCTO_CPAGAR = 'AB' AND LP.DAT_VENC_CPAGAR < CAST(GETDATE() AS DATE) THEN
                        CASE WHEN ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(LP.VLR_LANCTO_PAGO, 0) > 0
                             THEN ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(LP.VLR_LANCTO_PAGO, 0)
                             ELSE ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) END
                        ELSE 0 END) AS vlr_vencido
                FROM LANCTOS_CPAGAR_GERAL LP WITH (NOLOCK)
                WHERE LP.COD_EMPRESA = NE.COD_EMPRESA
                  AND LP.COD_FILIAL = NE.COD_FILIAL
                  AND LP.COD_NF_ENTRADA = NE.COD_NF_ENTRADA
                  AND ISNULL(LP.STA_LANCTO_CPAGAR, '') NOT IN ('C', 'CA', 'CAN')
            ) CP
            WHERE {where_pairs_ne}
              AND ISNULL(NE.SIT_NF, '') = 'FE'
              AND RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'ECOMPRA'
              AND (ISNULL(NE.COD_CTR, 0) > 0 OR ISNULL(TM.MOV_ESTOQUE, 'S') = 'N')
              AND (C.STA_TIPO_CONTRATO IS NULL OR RTRIM(LTRIM(C.STA_TIPO_CONTRATO)) = 'C')
              AND COALESCE(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) >= CONVERT(DATETIME, %s, 120)
              AND COALESCE(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) <= CONVERT(DATETIME, %s, 120)
              {nf_extra_sql}
            ORDER BY COALESCE(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) DESC, NE.COD_NF_ENTRADA DESC
        """

        # Ranking dos Itens Mais Acertados em Consignação (Compra)
        it_extra: List[str] = []
        it_params: List[Any] = [dt_from, dt_to]
        if partner_cod and partner_cod > 0:
            it_extra.append("ISNULL(NE.COD_FORNECEDOR, 0) = %s")
            it_params.append(int(partner_cod))
        if p_clean:
            it_extra.append("UPPER(ISNULL(F.NOM_PARCEIRO, '')) LIKE UPPER(%s)")
            it_params.append(f"%{p_clean}%")
        if ed_clean:
            it_extra.append("UPPER(ISNULL(NULLIF(ED.NOM_FANTASIA, ''), ISNULL(ED.NOM_EDITORA, ''))) LIKE UPPER(%s)")
            it_params.append(f"%{ed_clean}%")
        if gen_clean:
            it_extra.append("UPPER(ISNULL(GN.NOM_GENERO, '')) LIKE UPPER(%s)")
            it_params.append(f"%{gen_clean}%")
        if iq_clean:
            like_iq = f"%{iq_clean}%"
            if iq_clean.isdigit():
                it_extra.append("(I.COD_BARRA_ITEM LIKE %s OR I.COD_ISBN_ITEM LIKE %s OR CAST(INF.COD_ITEM AS VARCHAR(30)) = %s)")
                it_params.extend([like_iq, like_iq, iq_clean])
            else:
                it_extra.append("(I.COD_BARRA_ITEM LIKE %s OR UPPER(ISNULL(I.NOM_ITEM, '')) LIKE UPPER(%s))")
                it_params.extend([like_iq, like_iq])
        it_extra_sql = (" AND " + " AND ".join(it_extra)) if it_extra else ""

        sql_items = f"""
            SELECT TOP ({int(top_limit)})
                INF.COD_ITEM AS cod_item,
                MAX(CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100))) AS isbn,
                MAX(CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(320))) AS titulo,
                MAX(CAST(RTRIM(LTRIM(ISNULL(NULLIF(ED.NOM_FANTASIA, ''), ISNULL(NULLIF(ED.NOM_EDITORA, ''), N'(SEM EDITORA)')))) AS NVARCHAR(200))) AS editora,
                MAX(CAST(RTRIM(LTRIM(ISNULL(NULLIF(GN.NOM_GENERO, ''), N'(SEM ASSUNTO)'))) AS NVARCHAR(180))) AS genero,
                MAX(CAST(RTRIM(LTRIM(ISNULL(F.NOM_PARCEIRO, ''))) AS NVARCHAR(250))) AS parceiro_principal,
                COUNT(DISTINCT NE.COD_NF_ENTRADA) AS qtd_acertos,
                COUNT(DISTINCT NE.COD_FORNECEDOR) AS qtd_parceiros,
                SUM(CAST(ISNULL(INF.QTD_ITENS, 0) AS FLOAT)) AS qtd_acertada,
                SUM(CAST(ISNULL(INF.VLR_BRUTO_ITEM, ISNULL(INF.VLR_LIQUIDO_ITEM, 0)) * ISNULL(INF.QTD_ITENS, 0) AS FLOAT)) AS valor_bruto,
                SUM(CAST(ISNULL(INF.VLR_LIQUIDO_ITEM, 0) * ISNULL(INF.QTD_ITENS, 0) AS FLOAT)) AS valor_acertado
            FROM ITENS_NOTAS_FISCAIS INF WITH (NOLOCK)
            INNER JOIN NF_ENTRADA NE WITH (NOLOCK)
                ON NE.COD_EMPRESA = INF.COD_EMPRESA AND NE.COD_FILIAL = INF.COD_FILIAL AND NE.COD_NF_ENTRADA = INF.COD_NF_ENTRADA
            INNER JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
                ON PF.COD_EMPRESA = NE.COD_EMPRESA AND PF.COD_FILIAL = NE.COD_FILIAL AND PF.COD_PARAM_FISCAL = NE.COD_PARAM_FISCAL
            LEFT JOIN TPO_MOVIMENTACAO TM WITH (NOLOCK) ON TM.COD_MOVTO = PF.COD_MOVTO
            LEFT JOIN CONTRATO C WITH (NOLOCK)
                ON C.COD_EMPRESA = NE.COD_EMPRESA AND C.COD_FILIAL = NE.COD_FILIAL AND C.COD_CTR = NE.COD_CTR
            LEFT JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK) ON I.COD_ITEM = INF.COD_ITEM
            LEFT JOIN EDITORA ED WITH (NOLOCK) ON ED.COD_EDITORA = I.COD_EDITORA
            LEFT JOIN TABELA_GENERO GN WITH (NOLOCK) ON GN.COD_GENERO = I.COD_GENERO
            OUTER APPLY (
                SELECT TOP 1 CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FORNECEDOR, FG.NOM_FANTASIA))) AS NVARCHAR(250)) AS NOM_PARCEIRO
                FROM FORNECEDORES_GERAL FG WITH (NOLOCK)
                WHERE FG.COD_EMPRESA = NE.COD_EMPRESA AND FG.COD_FILIAL = NE.COD_FILIAL AND FG.COD_FORNECEDOR = NE.COD_FORNECEDOR
                  AND (NE.COD_GRP_FORNECEDOR IS NULL OR FG.COD_GRP_FORNECEDOR = NE.COD_GRP_FORNECEDOR)
            ) F
            WHERE {where_pairs_ne}
              AND ISNULL(NE.SIT_NF, '') = 'FE'
              AND RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'ECOMPRA'
              AND (ISNULL(NE.COD_CTR, 0) > 0 OR ISNULL(TM.MOV_ESTOQUE, 'S') = 'N')
              AND (C.STA_TIPO_CONTRATO IS NULL OR RTRIM(LTRIM(C.STA_TIPO_CONTRATO)) = 'C')
              AND COALESCE(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) >= CONVERT(DATETIME, %s, 120)
              AND COALESCE(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) <= CONVERT(DATETIME, %s, 120)
              {it_extra_sql}
            GROUP BY INF.COD_ITEM
            ORDER BY {c_item_order_sql}
        """

        # Contratos ativos de compra ('C') por Fornecedor (Saldo Consignado em Aberto + Taxa de Giro)
        ctr_extra = ""
        ctr_params: List[Any] = []
        if partner_cod and partner_cod > 0:
            ctr_extra = " AND ISNULL(C.COD_FORNECEDOR, 0) = %s"
            ctr_params.append(int(partner_cod))

        sql_open_contracts = f"""
            SELECT
                ISNULL(C.COD_FORNECEDOR, 0) AS cod_parceiro,
                MAX(CAST(RTRIM(LTRIM(ISNULL(NULLIF(F.NOM_PARCEIRO, ''), N'Fornecedor #' + CAST(ISNULL(C.COD_FORNECEDOR, 0) AS NVARCHAR(20))))) AS NVARCHAR(250))) AS parceiro_nome,
                MAX(CAST(RTRIM(LTRIM(ISNULL(F.DOC_PARCEIRO, ''))) AS NVARCHAR(40))) AS parceiro_doc,
                COUNT(DISTINCT C.COD_CTR) AS qtd_contratos_ativos,
                SUM(CAST(ISNULL(IC.QTD_ATENDIDA, 0) AS FLOAT)) AS qtd_atendida,
                SUM(CAST(ISNULL(IC.QTD_VENDIDA, 0) AS FLOAT)) AS qtd_vendida_ctr,
                SUM(CAST(ISNULL(IC.QTD_DEVOLVIDA, 0) AS FLOAT)) AS qtd_devolvida_ctr,
                SUM(CAST(CASE WHEN (ISNULL(IC.QTD_ATENDIDA, 0) - ISNULL(IC.QTD_VENDIDA, 0) - ISNULL(IC.QTD_DEVOLVIDA, 0)) > 0
                         THEN (ISNULL(IC.QTD_ATENDIDA, 0) - ISNULL(IC.QTD_VENDIDA, 0) - ISNULL(IC.QTD_DEVOLVIDA, 0))
                         ELSE 0 END AS FLOAT)) AS saldo_aberto_qtd,
                SUM(CAST(CASE WHEN (ISNULL(IC.QTD_ATENDIDA, 0) - ISNULL(IC.QTD_VENDIDA, 0) - ISNULL(IC.QTD_DEVOLVIDA, 0)) > 0
                         THEN (ISNULL(IC.QTD_ATENDIDA, 0) - ISNULL(IC.QTD_VENDIDA, 0) - ISNULL(IC.QTD_DEVOLVIDA, 0)) * ISNULL(IC.VLR_LIQUIDO, ISNULL(IC.VLR_PRECO, 0))
                         ELSE 0 END AS FLOAT)) AS saldo_aberto_valor
            FROM CONTRATO C WITH (NOLOCK)
            INNER JOIN ITENS_CONTRATO IC WITH (NOLOCK)
                ON IC.COD_EMPRESA = C.COD_EMPRESA AND IC.COD_FILIAL = C.COD_FILIAL AND IC.COD_CTR = C.COD_CTR
            OUTER APPLY (
                SELECT TOP 1
                    CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FORNECEDOR, FG.NOM_FANTASIA))) AS NVARCHAR(250)) AS NOM_PARCEIRO,
                    CAST(RTRIM(LTRIM(ISNULL(NULLIF(FG.CNPF_CNPJ, ''), ISNULL(FG.CPF, '')))) AS NVARCHAR(40)) AS DOC_PARCEIRO
                FROM FORNECEDORES_GERAL FG WITH (NOLOCK)
                WHERE FG.COD_EMPRESA = C.COD_EMPRESA AND FG.COD_FILIAL = C.COD_FILIAL AND FG.COD_FORNECEDOR = C.COD_FORNECEDOR
                  AND (C.COD_GRP_FORNECEDOR IS NULL OR FG.COD_GRP_FORNECEDOR = C.COD_GRP_FORNECEDOR)
            ) F
            WHERE {where_pairs_c}
              AND RTRIM(LTRIM(ISNULL(C.STA_TIPO_CONTRATO, ''))) = 'C'
              AND ISNULL(C.STA_CTR, 'B') <> 'E'
              {ctr_extra}
            GROUP BY ISNULL(C.COD_FORNECEDOR, 0)
        """

        sql_last_settlement = f"""
            SELECT
                ISNULL(NE.COD_FORNECEDOR, 0) AS cod_parceiro,
                MAX(CAST(COALESCE(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) AS DATE)) AS ultimo_acerto
            FROM NF_ENTRADA NE WITH (NOLOCK)
            INNER JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
                ON PF.COD_EMPRESA = NE.COD_EMPRESA AND PF.COD_FILIAL = NE.COD_FILIAL AND PF.COD_PARAM_FISCAL = NE.COD_PARAM_FISCAL
            LEFT JOIN TPO_MOVIMENTACAO TM WITH (NOLOCK) ON TM.COD_MOVTO = PF.COD_MOVTO
            WHERE {where_pairs_ne}
              AND ISNULL(NE.SIT_NF, '') = 'FE'
              AND RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'ECOMPRA'
              AND (ISNULL(NE.COD_CTR, 0) > 0 OR ISNULL(TM.MOV_ESTOQUE, 'S') = 'N')
            GROUP BY ISNULL(NE.COD_FORNECEDOR, 0)
        """

        return {
            "sql_settlements": sql_settlements,
            "nf_params": nf_params,
            "sql_items": sql_items,
            "it_params": it_params,
            "sql_open_contracts": sql_open_contracts,
            "ctr_params": ctr_params,
            "sql_last_settlement": sql_last_settlement,
            "is_receivable": False,
        }

    # ── Lado Venda (Clientes 'V') ou Exposição (Feiras & Eventos 'E') ────────
    where_pairs_nf = _format_branch_pairs_where(target_branches, "NF")
    where_pairs_c = _format_branch_pairs_where(target_branches, "C")
    ctr_type_clause = (
        "RTRIM(LTRIM(ISNULL(C.STA_TIPO_CONTRATO, ''))) = 'E'"
        if contract_type == "E"
        else "(C.STA_TIPO_CONTRATO IS NULL OR RTRIM(LTRIM(C.STA_TIPO_CONTRATO)) = 'V')"
    )

    nf_extra = []
    nf_params = [dt_from, dt_to]
    if partner_cod and partner_cod > 0:
        nf_extra.append("ISNULL(NF.COD_CLI, 0) = %s")
        nf_params.append(int(partner_cod))
    if p_clean:
        nf_extra.append("(UPPER(ISNULL(CLI.NOM_CLI, '')) LIKE UPPER(%s) OR UPPER(ISNULL(C.DESC_COD_CTR, '')) LIKE UPPER(%s))")
        nf_params.extend([f"%{p_clean}%", f"%{p_clean}%"])
    if ed_clean or gen_clean or iq_clean:
        sub_parts = []
        if ed_clean:
            sub_parts.append("UPPER(ISNULL(NULLIF(EDX.NOM_FANTASIA, ''), ISNULL(EDX.NOM_EDITORA, ''))) LIKE UPPER(%s)")
            nf_params.append(f"%{ed_clean}%")
        if gen_clean:
            sub_parts.append("UPPER(ISNULL(GNX.NOM_GENERO, '')) LIKE UPPER(%s)")
            nf_params.append(f"%{gen_clean}%")
        if iq_clean:
            like_iq = f"%{iq_clean}%"
            if iq_clean.isdigit():
                sub_parts.append("(IX.COD_BARRA_ITEM LIKE %s OR IX.COD_ISBN_ITEM LIKE %s OR CAST(NFIX.COD_ITEM AS VARCHAR(30)) = %s)")
                nf_params.extend([like_iq, like_iq, iq_clean])
            else:
                sub_parts.append("(IX.COD_BARRA_ITEM LIKE %s OR UPPER(ISNULL(IX.NOM_ITEM, '')) LIKE UPPER(%s))")
                nf_params.extend([like_iq, like_iq])
        nf_extra.append(
            "EXISTS (SELECT 1 FROM NF_ITENS NFIX WITH (NOLOCK) "
            "LEFT JOIN ITENS_ESTOQUE_GERAL IX WITH (NOLOCK) ON IX.COD_ITEM = NFIX.COD_ITEM "
            "LEFT JOIN EDITORA EDX WITH (NOLOCK) ON EDX.COD_EDITORA = IX.COD_EDITORA "
            "LEFT JOIN TABELA_GENERO GNX WITH (NOLOCK) ON GNX.COD_GENERO = IX.COD_GENERO "
            "WHERE NFIX.COD_EMPRESA = NF.COD_EMPRESA AND NFIX.COD_FILIAL = NF.COD_FILIAL "
            f"AND NFIX.COD_NF = NF.COD_NF AND {' AND '.join(sub_parts)})"
        )
    nf_extra_sql = (" AND " + " AND ".join(nf_extra)) if nf_extra else ""

    sql_settlements = f"""
        SELECT
            NF.COD_EMPRESA AS cod_empresa,
            NF.COD_FILIAL AS cod_filial,
            NF.COD_NF AS cod_nf,
            CAST(RTRIM(LTRIM(ISNULL(CAST(NF.NRO_NOTA_FISCAL AS VARCHAR(40)), CAST(NF.COD_NF AS VARCHAR(40))))) AS NVARCHAR(40)) AS nro_nf,
            CAST(NF.DAT_EMISSAO_NF AS DATE) AS data_acerto,
            ISNULL(NF.COD_CLI, 0) AS cod_parceiro,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(CLI.NOM_CLI, ''), N'Cliente #' + CAST(ISNULL(NF.COD_CLI, 0) AS NVARCHAR(20))))) AS NVARCHAR(250)) AS parceiro_nome,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(CLI.CNPJ, ''), ISNULL(CLI.CPF, '')))) AS NVARCHAR(40)) AS parceiro_doc,
            COALESCE(NULLIF(NF.COD_CTR, 0), NULLIF(PV.cod_ctr, 0), 0) AS cod_ctr,
            CAST(RTRIM(LTRIM(ISNULL(C.DESC_COD_CTR, ''))) AS NVARCHAR(160)) AS desc_ctr,
            CAST(RTRIM(LTRIM(ISNULL(PF.DESC_PARAM_FISCAL, ''))) AS NVARCHAR(160)) AS desc_operacao,
            CAST(ISNULL(NF.VLR_LIQUIDO_NF, 0) AS FLOAT) AS valor_nf,
            CAST(ISNULL(IT.valor_bruto, ISNULL(NF.VLR_LIQUIDO_NF, 0)) AS FLOAT) AS valor_bruto,
            CAST(ISNULL(IT.qtd_exemplares, 0) AS FLOAT) AS qtd_exemplares,
            ISNULL(IT.qtd_skus, 0) AS qtd_skus,
            ISNULL(CR.qtd_titulos, 0) AS qtd_titulos,
            ISNULL(CR.qtd_pagos, 0) AS qtd_pagos,
            ISNULL(CR.qtd_vencidos, 0) AS qtd_vencidos,
            CAST(ISNULL(CR.vlr_pago, 0) AS FLOAT) AS vlr_pago,
            CAST(ISNULL(CR.vlr_aberto, 0) AS FLOAT) AS vlr_aberto,
            CAST(ISNULL(CR.vlr_vencido, 0) AS FLOAT) AS vlr_vencido
        FROM NF_MESTRE NF WITH (NOLOCK)
        INNER JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
            ON PF.COD_EMPRESA = NF.COD_EMPRESA AND PF.COD_FILIAL = NF.COD_FILIAL AND PF.COD_PARAM_FISCAL = NF.COD_PARAM_FISCAL
        LEFT JOIN TPO_MOVIMENTACAO TM WITH (NOLOCK) ON TM.COD_MOVTO = PF.COD_MOVTO
        LEFT JOIN PEDIDOS_VENDA PV WITH (NOLOCK)
            ON PV.COD_EMPRESA = NF.COD_EMPRESA AND PV.COD_FILIAL = NF.COD_FILIAL AND PV.COD_CLI = NF.COD_CLI AND PV.COD_PED_VENDA = NF.COD_PED_VENDA
        LEFT JOIN CONTRATO C WITH (NOLOCK)
            ON C.COD_EMPRESA = NF.COD_EMPRESA AND C.COD_FILIAL = NF.COD_FILIAL AND C.COD_CTR = COALESCE(NULLIF(NF.COD_CTR, 0), NULLIF(PV.cod_ctr, 0))
        LEFT JOIN CLIENTES CLI WITH (NOLOCK) ON CLI.COD_CLI = NF.COD_CLI
        OUTER APPLY (
            SELECT
                SUM(ISNULL(NFI.QTD_ITENS, 0)) AS qtd_exemplares,
                COUNT(DISTINCT NFI.COD_ITEM) AS qtd_skus,
                SUM(ISNULL(NFI.VLR_BRUTO_ITEM, ISNULL(NFI.VLR_LIQUIDO_ITEM, 0)) * ISNULL(NFI.QTD_ITENS, 0)) AS valor_bruto
            FROM NF_ITENS NFI WITH (NOLOCK)
            WHERE NFI.COD_EMPRESA = NF.COD_EMPRESA AND NFI.COD_FILIAL = NF.COD_FILIAL AND NFI.COD_NF = NF.COD_NF
        ) IT
        OUTER APPLY (
            SELECT
                COUNT(*) AS qtd_titulos,
                SUM(CASE WHEN LR.STA_LANCTO_CRECEBER = 'PG' THEN 1 ELSE 0 END) AS qtd_pagos,
                SUM(CASE WHEN LR.STA_LANCTO_CRECEBER = 'AB' AND LR.DAT_VENC_CRECEBER < CAST(GETDATE() AS DATE) THEN 1 ELSE 0 END) AS qtd_vencidos,
                SUM(CASE WHEN LR.STA_LANCTO_CRECEBER = 'PG'
                    THEN ISNULL(LR.VLR_LANCTO_PAGO, ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)))
                    ELSE ISNULL(LR.VLR_LANCTO_PAGO, 0) END) AS vlr_pago,
                SUM(CASE WHEN LR.STA_LANCTO_CRECEBER = 'AB' THEN
                    CASE WHEN ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) - ISNULL(LR.VLR_LANCTO_PAGO, 0) > 0
                         THEN ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) - ISNULL(LR.VLR_LANCTO_PAGO, 0)
                         ELSE ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) END
                    ELSE 0 END) AS vlr_aberto,
                SUM(CASE WHEN LR.STA_LANCTO_CRECEBER = 'AB' AND LR.DAT_VENC_CRECEBER < CAST(GETDATE() AS DATE) THEN
                    CASE WHEN ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) - ISNULL(LR.VLR_LANCTO_PAGO, 0) > 0
                         THEN ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) - ISNULL(LR.VLR_LANCTO_PAGO, 0)
                         ELSE ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) END
                    ELSE 0 END) AS vlr_vencido
            FROM LANCTOS_CRECEBER LR WITH (NOLOCK)
            WHERE LR.COD_EMPRESA = NF.COD_EMPRESA
              AND LR.COD_FILIAL = NF.COD_FILIAL
              AND LR.COD_CLI = NF.COD_CLI
              AND LR.COD_NF = NF.COD_NF
              AND ISNULL(LR.STA_LANCTO_CRECEBER, '') NOT IN ('C', 'CA', 'CAN')
        ) CR
        WHERE {where_pairs_nf}
          AND ISNULL(NF.SIT_NF, '') NOT IN ('C', 'CAN')
          AND RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'SVENDA'
          AND (COALESCE(NULLIF(NF.COD_CTR, 0), NULLIF(PV.cod_ctr, 0), 0) > 0 OR ISNULL(TM.MOV_ESTOQUE, 'S') = 'N')
          AND {ctr_type_clause}
          AND NF.DAT_EMISSAO_NF >= CONVERT(DATETIME, %s, 120)
          AND NF.DAT_EMISSAO_NF <= CONVERT(DATETIME, %s, 120)
          {nf_extra_sql}
        ORDER BY NF.DAT_EMISSAO_NF DESC, NF.COD_NF DESC
    """

    it_extra = []
    it_params = [dt_from, dt_to]
    if partner_cod and partner_cod > 0:
        it_extra.append("ISNULL(NF.COD_CLI, 0) = %s")
        it_params.append(int(partner_cod))
    if p_clean:
        it_extra.append("(UPPER(ISNULL(CLI.NOM_CLI, '')) LIKE UPPER(%s) OR UPPER(ISNULL(C.DESC_COD_CTR, '')) LIKE UPPER(%s))")
        it_params.extend([f"%{p_clean}%", f"%{p_clean}%"])
    if ed_clean:
        it_extra.append("UPPER(ISNULL(NULLIF(ED.NOM_FANTASIA, ''), ISNULL(ED.NOM_EDITORA, ''))) LIKE UPPER(%s)")
        it_params.append(f"%{ed_clean}%")
    if gen_clean:
        it_extra.append("UPPER(ISNULL(GN.NOM_GENERO, '')) LIKE UPPER(%s)")
        it_params.append(f"%{gen_clean}%")
    if iq_clean:
        like_iq = f"%{iq_clean}%"
        if iq_clean.isdigit():
            it_extra.append("(I.COD_BARRA_ITEM LIKE %s OR I.COD_ISBN_ITEM LIKE %s OR CAST(NFI.COD_ITEM AS VARCHAR(30)) = %s)")
            it_params.extend([like_iq, like_iq, iq_clean])
        else:
            it_extra.append("(I.COD_BARRA_ITEM LIKE %s OR UPPER(ISNULL(I.NOM_ITEM, '')) LIKE UPPER(%s))")
            it_params.extend([like_iq, like_iq])
    it_extra_sql = (" AND " + " AND ".join(it_extra)) if it_extra else ""

    sql_items = f"""
        SELECT TOP ({int(top_limit)})
            NFI.COD_ITEM AS cod_item,
            MAX(CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100))) AS isbn,
            MAX(CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(320))) AS titulo,
            MAX(CAST(RTRIM(LTRIM(ISNULL(NULLIF(ED.NOM_FANTASIA, ''), ISNULL(NULLIF(ED.NOM_EDITORA, ''), N'(SEM EDITORA)')))) AS NVARCHAR(200))) AS editora,
            MAX(CAST(RTRIM(LTRIM(ISNULL(NULLIF(GN.NOM_GENERO, ''), N'(SEM ASSUNTO)'))) AS NVARCHAR(180))) AS genero,
            MAX(CAST(RTRIM(LTRIM(ISNULL(CLI.NOM_CLI, ''))) AS NVARCHAR(250))) AS parceiro_principal,
            COUNT(DISTINCT NF.COD_NF) AS qtd_acertos,
            COUNT(DISTINCT NF.COD_CLI) AS qtd_parceiros,
            SUM(CAST(ISNULL(NFI.QTD_ITENS, 0) AS FLOAT)) AS qtd_acertada,
            SUM(CAST(ISNULL(NFI.VLR_BRUTO_ITEM, ISNULL(NFI.VLR_LIQUIDO_ITEM, 0)) * ISNULL(NFI.QTD_ITENS, 0) AS FLOAT)) AS valor_bruto,
            SUM(CAST(ISNULL(NFI.VLR_LIQUIDO_ITEM, 0) * ISNULL(NFI.QTD_ITENS, 0) AS FLOAT)) AS valor_acertado
        FROM NF_ITENS NFI WITH (NOLOCK)
        INNER JOIN NF_MESTRE NF WITH (NOLOCK)
            ON NF.COD_EMPRESA = NFI.COD_EMPRESA AND NF.COD_FILIAL = NFI.COD_FILIAL AND NF.COD_NF = NFI.COD_NF
        INNER JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
            ON PF.COD_EMPRESA = NF.COD_EMPRESA AND PF.COD_FILIAL = NF.COD_FILIAL AND PF.COD_PARAM_FISCAL = NF.COD_PARAM_FISCAL
        LEFT JOIN TPO_MOVIMENTACAO TM WITH (NOLOCK) ON TM.COD_MOVTO = PF.COD_MOVTO
        LEFT JOIN PEDIDOS_VENDA PV WITH (NOLOCK)
            ON PV.COD_EMPRESA = NF.COD_EMPRESA AND PV.COD_FILIAL = NF.COD_FILIAL AND PV.COD_CLI = NF.COD_CLI AND PV.COD_PED_VENDA = NF.COD_PED_VENDA
        LEFT JOIN CONTRATO C WITH (NOLOCK)
            ON C.COD_EMPRESA = NF.COD_EMPRESA AND C.COD_FILIAL = NF.COD_FILIAL AND C.COD_CTR = COALESCE(NULLIF(NF.COD_CTR, 0), NULLIF(PV.cod_ctr, 0))
        LEFT JOIN CLIENTES CLI WITH (NOLOCK) ON CLI.COD_CLI = NF.COD_CLI
        LEFT JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK) ON I.COD_ITEM = NFI.COD_ITEM
        LEFT JOIN EDITORA ED WITH (NOLOCK) ON ED.COD_EDITORA = I.COD_EDITORA
        LEFT JOIN TABELA_GENERO GN WITH (NOLOCK) ON GN.COD_GENERO = I.COD_GENERO
        WHERE {where_pairs_nf}
          AND ISNULL(NF.SIT_NF, '') NOT IN ('C', 'CAN')
          AND RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'SVENDA'
          AND (COALESCE(NULLIF(NF.COD_CTR, 0), NULLIF(PV.cod_ctr, 0), 0) > 0 OR ISNULL(TM.MOV_ESTOQUE, 'S') = 'N')
          AND {ctr_type_clause}
          AND NF.DAT_EMISSAO_NF >= CONVERT(DATETIME, %s, 120)
          AND NF.DAT_EMISSAO_NF <= CONVERT(DATETIME, %s, 120)
          {it_extra_sql}
        GROUP BY NFI.COD_ITEM
        ORDER BY {v_item_order_sql}
    """

    ctr_extra = ""
    ctr_params = [contract_type]
    if partner_cod and partner_cod > 0:
        ctr_extra = " AND ISNULL(C.COD_CLI, 0) = %s"
        ctr_params.append(int(partner_cod))

    sql_open_contracts = f"""
        SELECT
            ISNULL(C.COD_CLI, 0) AS cod_parceiro,
            MAX(CAST(RTRIM(LTRIM(ISNULL(NULLIF(CLI.NOM_CLI, ''), N'Cliente #' + CAST(ISNULL(C.COD_CLI, 0) AS NVARCHAR(20))))) AS NVARCHAR(250))) AS parceiro_nome,
            MAX(CAST(RTRIM(LTRIM(ISNULL(NULLIF(CLI.CNPJ, ''), ISNULL(CLI.CPF, '')))) AS NVARCHAR(40))) AS parceiro_doc,
            COUNT(DISTINCT C.COD_CTR) AS qtd_contratos_ativos,
            SUM(CAST(ISNULL(IC.QTD_ATENDIDA, 0) AS FLOAT)) AS qtd_atendida,
            SUM(CAST(ISNULL(IC.QTD_VENDIDA, 0) AS FLOAT)) AS qtd_vendida_ctr,
            SUM(CAST(ISNULL(IC.QTD_DEVOLVIDA, 0) AS FLOAT)) AS qtd_devolvida_ctr,
            SUM(CAST(CASE WHEN (ISNULL(IC.QTD_ATENDIDA, 0) - ISNULL(IC.QTD_VENDIDA, 0) - ISNULL(IC.QTD_DEVOLVIDA, 0)) > 0
                     THEN (ISNULL(IC.QTD_ATENDIDA, 0) - ISNULL(IC.QTD_VENDIDA, 0) - ISNULL(IC.QTD_DEVOLVIDA, 0))
                     ELSE 0 END AS FLOAT)) AS saldo_aberto_qtd,
            SUM(CAST(CASE WHEN (ISNULL(IC.QTD_ATENDIDA, 0) - ISNULL(IC.QTD_VENDIDA, 0) - ISNULL(IC.QTD_DEVOLVIDA, 0)) > 0
                     THEN (ISNULL(IC.QTD_ATENDIDA, 0) - ISNULL(IC.QTD_VENDIDA, 0) - ISNULL(IC.QTD_DEVOLVIDA, 0)) * ISNULL(IC.VLR_LIQUIDO, ISNULL(IC.VLR_PRECO, 0))
                     ELSE 0 END AS FLOAT)) AS saldo_aberto_valor
        FROM CONTRATO C WITH (NOLOCK)
        INNER JOIN ITENS_CONTRATO IC WITH (NOLOCK)
            ON IC.COD_EMPRESA = C.COD_EMPRESA AND IC.COD_FILIAL = C.COD_FILIAL AND IC.COD_CTR = C.COD_CTR
        LEFT JOIN CLIENTES CLI WITH (NOLOCK) ON CLI.COD_CLI = C.COD_CLI
        WHERE {where_pairs_c}
          AND RTRIM(LTRIM(ISNULL(C.STA_TIPO_CONTRATO, ''))) = %s
          AND ISNULL(C.STA_CTR, 'B') <> 'E'
          {ctr_extra}
        GROUP BY ISNULL(C.COD_CLI, 0)
    """

    sql_last_settlement = f"""
        SELECT
            ISNULL(NF.COD_CLI, 0) AS cod_parceiro,
            MAX(CAST(NF.DAT_EMISSAO_NF AS DATE)) AS ultimo_acerto
        FROM NF_MESTRE NF WITH (NOLOCK)
        INNER JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
            ON PF.COD_EMPRESA = NF.COD_EMPRESA AND PF.COD_FILIAL = NF.COD_FILIAL AND PF.COD_PARAM_FISCAL = NF.COD_PARAM_FISCAL
        LEFT JOIN TPO_MOVIMENTACAO TM WITH (NOLOCK) ON TM.COD_MOVTO = PF.COD_MOVTO
        LEFT JOIN PEDIDOS_VENDA PV WITH (NOLOCK)
            ON PV.COD_EMPRESA = NF.COD_EMPRESA AND PV.COD_FILIAL = NF.COD_FILIAL AND PV.COD_CLI = NF.COD_CLI AND PV.COD_PED_VENDA = NF.COD_PED_VENDA
        LEFT JOIN CONTRATO C WITH (NOLOCK)
            ON C.COD_EMPRESA = NF.COD_EMPRESA AND C.COD_FILIAL = NF.COD_FILIAL AND C.COD_CTR = COALESCE(NULLIF(NF.COD_CTR, 0), NULLIF(PV.cod_ctr, 0))
        WHERE {where_pairs_nf}
          AND ISNULL(NF.SIT_NF, '') NOT IN ('C', 'CAN')
          AND RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'SVENDA'
          AND (COALESCE(NULLIF(NF.COD_CTR, 0), NULLIF(PV.cod_ctr, 0), 0) > 0 OR ISNULL(TM.MOV_ESTOQUE, 'S') = 'N')
          AND {ctr_type_clause}
        GROUP BY ISNULL(NF.COD_CLI, 0)
    """

    return {
        "sql_settlements": sql_settlements,
        "nf_params": nf_params,
        "sql_items": sql_items,
        "it_params": it_params,
        "sql_open_contracts": sql_open_contracts,
        "ctr_params": ctr_params,
        "sql_last_settlement": sql_last_settlement,
        "is_receivable": True,
    }


@router.get("/consignment-overview")
def get_consignment_dashboard_overview(
    contract_type: Literal["C", "V", "E"] = Query("C", description="C=Fornecedores (Compra), V=Clientes (Venda), E=Exposição (Feiras/Eventos)"),
    company_id: Optional[int] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    branch_ids: Optional[str] = Query(None),
    partner_cod: Optional[int] = Query(None),
    partner_query: Optional[str] = Query(None),
    editora: Optional[str] = Query(None),
    genero: Optional[str] = Query(None),
    item_query: Optional[str] = Query(None),
    sort_by: Literal["value", "quantity"] = Query("value"),
    top_limit: int = Query(60, ge=10, le=200),
    force_refresh: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Visão Dashboard de Acertos de Consignação Horus Direct:
      - Tipo 'C' (Compra / Fornecedores — visão da Livraria)
      - Tipo 'V' (Venda / Clientes)
      - Tipo 'E' (Exposição / Feiras & Eventos)
    Respeita estritamente as habilitações por empresa e por login.
    """
    t0 = time.time()
    profile = _extract_user_profile(current_user)
    cid = _resolve_company_id(profile, company_id)
    settings = _assert_feature_access(db, cid, profile["is_master"])
    consign_perms = _resolve_consignment_permissions(db, cid, settings, current_user, profile["is_master"])

    if contract_type == "C" and not consign_perms["can_fornecedores"]:
        raise HTTPException(
            status_code=403,
            detail="A visão de Consignação com Fornecedores (Compra) não está habilitada para este usuário/empresa.",
        )
    if contract_type == "V" and not consign_perms["can_clientes"]:
        raise HTTPException(
            status_code=403,
            detail="A visão de Consignação com Clientes (Venda) não está habilitada para este usuário/empresa.",
        )
    if contract_type == "E" and not consign_perms["can_exposicao"]:
        raise HTTPException(
            status_code=403,
            detail="A visão de Consignação de Feiras & Eventos (Exposição) não está habilitada para este usuário/empresa.",
        )

    today = _today_brt()
    default_from = today - timedelta(days=89)
    d_from = _parse_iso_date(date_from, default_from, "date_from")
    d_to = _parse_iso_date(date_to, today, "date_to")
    if d_from > d_to:
        raise HTTPException(status_code=422, detail="A data inicial não pode ser maior que a data final.")
    if (d_to - d_from).days > 731:
        raise HTTPException(status_code=422, detail="O intervalo máximo permitido para consignação é de 24 meses.")

    allowed_branches = _load_company_branches(db, cid, settings, current_user)
    if not allowed_branches:
        raise HTTPException(status_code=400, detail="Nenhuma filial ativa liberada para este usuário.")

    req_branch_ids = _parse_int_csv(branch_ids)
    target_branches = resolve_target_branches_for_user(allowed_branches, req_branch_ids, current_user) or allowed_branches

    cache_raw = json.dumps(
        {
            "ct": contract_type,
            "df": d_from.isoformat(),
            "dt": d_to.isoformat(),
            "b": [b["id"] for b in target_branches],
            "pc": partner_cod,
            "pq": (partner_query or "").strip(),
            "ed": (editora or "").strip(),
            "gen": (genero or "").strip(),
            "iq": (item_query or "").strip(),
            "sb": sort_by,
            "tl": top_limit,
        },
        sort_keys=True,
    )
    cache_key = f"{cid}:cg:{hashlib.md5(cache_raw.encode()).hexdigest()}"
    now_ts = time.time()
    if not force_refresh and cache_key in _CONSIGN_CACHE:
        ts, cached_resp = _CONSIGN_CACHE[cache_key]
        if (now_ts - ts) < _OVERVIEW_TTL_SECONDS:
            return {
                **cached_resp,
                "meta": {
                    **cached_resp.get("meta", {}),
                    "from_cache": True,
                    "cache_age_seconds": int(now_ts - ts),
                },
            }

    try:
        sql_client = HorusSQLClient(db, cid)
    except HorusSQLConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    pack = _build_consignment_sql_pack(
        contract_type=contract_type,
        target_branches=target_branches,
        dt_from_iso=d_from.isoformat(),
        dt_to_iso=d_to.isoformat(),
        partner_cod=partner_cod,
        partner_query=partner_query,
        editora_filter=editora,
        item_query=item_query,
        top_limit=top_limit,
        sort_by=sort_by,
        genero_filter=genero,
    )

    branch_name_by_pair = {
        (int(b["cod_empresa"]), int(b["cod_filial"])): b["nome"] for b in target_branches
    }

    try:
        settlement_rows = sql_client.query(
            pack["sql_settlements"], params=tuple(pack["nf_params"]), max_rows=5000
        ) or []
        item_rows = sql_client.query(
            pack["sql_items"], params=tuple(pack["it_params"]), max_rows=top_limit
        ) or []
        open_ctr_rows = sql_client.query(
            pack["sql_open_contracts"],
            params=tuple(pack["ctr_params"]) if pack["ctr_params"] else None,
            max_rows=2000,
        ) or []
        last_set_rows = sql_client.query(pack["sql_last_settlement"], max_rows=3000) or []

        # Saldo consignado atual em aberto para os Top Itens acertados
        item_open_balance: Dict[int, int] = {}
        top_cod_items = [_safe_int(r.get("cod_item")) for r in item_rows if _safe_int(r.get("cod_item")) > 0]
        if top_cod_items:
            cods_in = ", ".join(str(c) for c in top_cod_items)
            where_pairs_c = _format_branch_pairs_where(target_branches, "C")
            sql_it_bal = f"""
                SELECT
                    IC.COD_ITEM AS cod_item,
                    SUM(CASE WHEN (ISNULL(IC.QTD_ATENDIDA, 0) - ISNULL(IC.QTD_VENDIDA, 0) - ISNULL(IC.QTD_DEVOLVIDA, 0)) > 0
                        THEN (ISNULL(IC.QTD_ATENDIDA, 0) - ISNULL(IC.QTD_VENDIDA, 0) - ISNULL(IC.QTD_DEVOLVIDA, 0))
                        ELSE 0 END) AS saldo_aberto
                FROM CONTRATO C WITH (NOLOCK)
                INNER JOIN ITENS_CONTRATO IC WITH (NOLOCK)
                    ON IC.COD_EMPRESA = C.COD_EMPRESA AND IC.COD_FILIAL = C.COD_FILIAL AND IC.COD_CTR = C.COD_CTR
                WHERE {where_pairs_c}
                  AND RTRIM(LTRIM(ISNULL(C.STA_TIPO_CONTRATO, ''))) = %s
                  AND ISNULL(C.STA_CTR, 'B') <> 'E'
                  AND IC.COD_ITEM IN ({cods_in})
                GROUP BY IC.COD_ITEM
            """
            try:
                for br in sql_client.query(sql_it_bal, params=(contract_type,), max_rows=len(top_cod_items) + 10) or []:
                    item_open_balance[_safe_int(br.get("cod_item"))] = _safe_int(br.get("saldo_aberto"))
            except Exception as exc:
                logger.warning("[HorusSalesDashboard] Aviso saldo aberto por item consignado: %s", exc)
    except HorusSQLConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("[HorusSalesDashboard] Erro SQL Consignação company=%s tipo=%s", cid, contract_type)
        raise HTTPException(
            status_code=502,
            detail=f"Erro ao consultar acertos de consignação no Horus SQL Server: {exc}",
        )

    is_receivable = bool(pack["is_receivable"])

    # Mapa de último acerto histórico por parceiro
    last_settlement_map: Dict[int, str] = {}
    for lr in last_set_rows:
        cp = _safe_int(lr.get("cod_parceiro"))
        dt_r = lr.get("ultimo_acerto")
        if cp > 0 and dt_r:
            last_settlement_map[cp] = dt_r.isoformat()[:10] if hasattr(dt_r, "isoformat") else str(dt_r)[:10]

    # Mapa de contratos em aberto por parceiro
    open_by_partner: Dict[int, Dict[str, Any]] = {}
    tot_open_qtd = 0.0
    tot_open_val = 0.0
    tot_ctr_atendida = 0.0
    tot_ctr_vendida = 0.0
    tot_contratos_ativos = 0

    for oc in open_ctr_rows:
        cp = _safe_int(oc.get("cod_parceiro"))
        s_qtd = _safe_float(oc.get("saldo_aberto_qtd"))
        s_val = _safe_float(oc.get("saldo_aberto_valor"))
        q_at = _safe_float(oc.get("qtd_atendida"))
        q_vd = _safe_float(oc.get("qtd_vendida_ctr"))
        q_ct = _safe_int(oc.get("qtd_contratos_ativos"))
        tot_open_qtd += s_qtd
        tot_open_val += s_val
        tot_ctr_atendida += q_at
        tot_ctr_vendida += q_vd
        tot_contratos_ativos += q_ct
        open_by_partner[cp] = {
            "cod_parceiro": cp,
            "nome": str(oc.get("parceiro_nome") or f"Parceiro #{cp}").strip(),
            "doc": str(oc.get("parceiro_doc") or "").strip(),
            "qtd_contratos_ativos": q_ct,
            "qtd_atendida": int(round(q_at)),
            "qtd_vendida_ctr": int(round(q_vd)),
            "saldo_aberto_qtd": int(round(s_qtd)),
            "saldo_aberto_valor": round(s_val, 2),
            "taxa_giro_pct": round((q_vd / q_at) * 100.0, 1) if q_at > 0 else None,
        }

    # Agrega acertos por parceiro, por mês e monta lista de últimos acertos
    tot_valor_acertado = 0.0
    tot_valor_bruto = 0.0
    tot_exemplares = 0.0
    tot_acertos = 0
    tot_fin_pago = 0.0
    tot_fin_aberto = 0.0
    tot_fin_vencido = 0.0

    partner_acc: Dict[int, Dict[str, Any]] = {}
    monthly_acc: Dict[str, Dict[str, Any]] = {}
    recent_settlements: List[Dict[str, Any]] = []

    for r in settlement_rows:
        emp = _safe_int(r.get("cod_empresa"))
        fil = _safe_int(r.get("cod_filial"))
        cod_p = _safe_int(r.get("cod_parceiro"))
        nome_p = str(r.get("parceiro_nome") or f"Parceiro #{cod_p}").strip()
        doc_p = str(r.get("parceiro_doc") or "").strip()
        dt_raw = r.get("data_acerto")
        dt_iso = dt_raw.isoformat()[:10] if hasattr(dt_raw, "isoformat") else str(dt_raw or "")[:10]
        ym = dt_iso[:7] if len(dt_iso) >= 7 else ""

        v_nf = round(_safe_float(r.get("valor_nf")), 2)
        v_bruto = round(_safe_float(r.get("valor_bruto")), 2)
        q_ex = _safe_float(r.get("qtd_exemplares"))
        q_skus = _safe_int(r.get("qtd_skus"))
        v_pago = round(max(0.0, _safe_float(r.get("vlr_pago"))), 2)
        v_ab = round(max(0.0, _safe_float(r.get("vlr_aberto"))), 2)
        v_venc = round(max(0.0, _safe_float(r.get("vlr_vencido"))), 2)
        f_status, f_label = _classify_fin_status(
            _safe_int(r.get("qtd_titulos")),
            _safe_int(r.get("qtd_pagos")),
            _safe_int(r.get("qtd_vencidos")),
            v_pago,
            v_ab,
            v_venc,
            is_receivable=is_receivable,
        )

        tot_valor_acertado += v_nf
        tot_valor_bruto += v_bruto
        tot_exemplares += q_ex
        tot_acertos += 1
        tot_fin_pago += v_pago
        tot_fin_aberto += v_ab
        tot_fin_vencido += v_venc

        if ym:
            m_ent = monthly_acc.setdefault(
                ym,
                {"year_month": ym, "label": f"{ym[5:7]}/{ym[2:4]}", "valor_acertado": 0.0, "qtd_acertos": 0, "qtd_exemplares": 0},
            )
            m_ent["valor_acertado"] = round(m_ent["valor_acertado"] + v_nf, 2)
            m_ent["qtd_acertos"] += 1
            m_ent["qtd_exemplares"] += int(round(q_ex))

        p_ent = partner_acc.setdefault(
            cod_p,
            {
                "cod_parceiro": cod_p,
                "nome": nome_p,
                "documento": doc_p,
                "valor_acertado": 0.0,
                "valor_bruto": 0.0,
                "qtd_acertos": 0,
                "qtd_exemplares": 0.0,
                "ultimo_acerto_periodo": dt_iso,
                "valor_pago_recebido": 0.0,
                "valor_aberto": 0.0,
                "valor_vencido": 0.0,
            },
        )
        p_ent["valor_acertado"] += v_nf
        p_ent["valor_bruto"] += v_bruto
        p_ent["qtd_acertos"] += 1
        p_ent["qtd_exemplares"] += q_ex
        p_ent["valor_pago_recebido"] += v_pago
        p_ent["valor_aberto"] += v_ab
        p_ent["valor_vencido"] += v_venc
        if dt_iso and (not p_ent["ultimo_acerto_periodo"] or dt_iso > p_ent["ultimo_acerto_periodo"]):
            p_ent["ultimo_acerto_periodo"] = dt_iso

        if len(recent_settlements) < 60:
            recent_settlements.append({
                "cod_nf": _safe_int(r.get("cod_nf")),
                "nro_nf": str(r.get("nro_nf") or "").strip(),
                "data_acerto": dt_iso,
                "cod_ctr": _safe_int(r.get("cod_ctr")),
                "desc_ctr": str(r.get("desc_ctr") or "").strip(),
                "filial_nome": branch_name_by_pair.get((emp, fil), f"Filial {emp}/{fil}"),
                "cod_parceiro": cod_p,
                "parceiro_nome": nome_p,
                "qtd_exemplares": int(round(q_ex)),
                "qtd_skus": q_skus,
                "valor_nf": v_nf,
                "desc_operacao": str(r.get("desc_operacao") or "").strip(),
                "status_financeiro": f_status,
                "status_financeiro_label": f_label,
                "valor_pago_recebido": v_pago,
                "valor_aberto": v_ab,
                "valor_vencido": v_venc,
            })

    # Inclui parceiros com saldo consignado ativo (mesmo se não acertaram neste período — ajuda a cobrar parados!)
    if not (editora and editora.strip()) and not (item_query and item_query.strip()):
        p_q_low = (partner_query or "").strip().lower()
        for cp, oc in open_by_partner.items():
            if cp not in partner_acc and oc["saldo_aberto_qtd"] > 0:
                if p_q_low and p_q_low not in oc["nome"].lower():
                    continue
                partner_acc[cp] = {
                    "cod_parceiro": cp,
                    "nome": oc["nome"],
                    "documento": oc["doc"],
                    "valor_acertado": 0.0,
                    "valor_bruto": 0.0,
                    "qtd_acertos": 0,
                    "qtd_exemplares": 0.0,
                    "ultimo_acerto_periodo": None,
                    "valor_pago_recebido": 0.0,
                    "valor_aberto": 0.0,
                    "valor_vencido": 0.0,
                }

    by_partner: List[Dict[str, Any]] = []
    for cp, p_ent in partner_acc.items():
        v_ac = round(p_ent["valor_acertado"], 2)
        v_br = round(p_ent["valor_bruto"], 2)
        q_ac = p_ent["qtd_acertos"]
        q_ex = int(round(p_ent["qtd_exemplares"]))
        oc = open_by_partner.get(cp)
        ult_dt = p_ent["ultimo_acerto_periodo"] or last_settlement_map.get(cp)
        dias_sem = None
        if ult_dt:
            try:
                dias_sem = max(0, (today - datetime.strptime(ult_dt, "%Y-%m-%d").date()).days)
            except Exception:
                dias_sem = None

        by_partner.append({
            "cod_parceiro": cp,
            "nome": p_ent["nome"],
            "documento": p_ent["documento"],
            "valor_acertado": v_ac,
            "share_pct": round((v_ac / tot_valor_acertado) * 100.0, 2) if tot_valor_acertado > 0 else 0.0,
            "qtd_acertos": q_ac,
            "qtd_exemplares": q_ex,
            "ticket_medio_acerto": round(v_ac / q_ac, 2) if q_ac > 0 else 0.0,
            "desconto_medio_pct": round(((v_br - v_ac) / v_br) * 100.0, 1) if v_br > 0 else 0.0,
            "ultimo_acerto_data": ult_dt,
            "dias_sem_acerto": dias_sem,
            "qtd_contratos_ativos": oc["qtd_contratos_ativos"] if oc else 0,
            "saldo_consignado_aberto_qtd": oc["saldo_aberto_qtd"] if oc else 0,
            "saldo_consignado_aberto_valor": oc["saldo_aberto_valor"] if oc else 0.0,
            "taxa_giro_pct": oc["taxa_giro_pct"] if oc else None,
            "valor_pago_recebido": round(p_ent["valor_pago_recebido"], 2),
            "valor_aberto": round(p_ent["valor_aberto"], 2),
            "valor_vencido": round(p_ent["valor_vencido"], 2),
        })

    if sort_by == "quantity":
        by_partner.sort(key=lambda x: (-x["qtd_exemplares"], -x["valor_acertado"], x["nome"]))
    else:
        by_partner.sort(key=lambda x: (-x["valor_acertado"], -x["saldo_consignado_aberto_valor"], x["nome"]))

    by_item: List[Dict[str, Any]] = []
    for ir in item_rows:
        ci = _safe_int(ir.get("cod_item"))
        q_ac = _safe_int(ir.get("qtd_acertada"))
        v_br = round(_safe_float(ir.get("valor_bruto")), 2)
        v_ac = round(_safe_float(ir.get("valor_acertado")), 2)
        by_item.append({
            "cod_item": ci,
            "isbn": str(ir.get("isbn") or "").strip(),
            "titulo": str(ir.get("titulo") or f"Item #{ci}").strip(),
            "editora": str(ir.get("editora") or "(SEM EDITORA)").strip(),
            "genero": str(ir.get("genero") or "(SEM ASSUNTO)").strip(),
            "parceiro_principal": str(ir.get("parceiro_principal") or "").strip(),
            "qtd_acertos": _safe_int(ir.get("qtd_acertos")),
            "qtd_parceiros": _safe_int(ir.get("qtd_parceiros")),
            "qtd_acertada": q_ac,
            "valor_acertado": v_ac,
            "share_pct": round((v_ac / tot_valor_acertado) * 100.0, 2) if tot_valor_acertado > 0 else 0.0,
            "preco_medio": round(v_ac / q_ac, 2) if q_ac > 0 else 0.0,
            "desconto_pct": round(((v_br - v_ac) / v_br) * 100.0, 1) if v_br > 0 else 0.0,
            "saldo_consignado_aberto": item_open_balance.get(ci, 0),
        })

    monthly_series = [monthly_acc[k] for k in sorted(monthly_acc.keys())]

    best_partner = None
    partners_with_sales = [p for p in by_partner if p["valor_acertado"] > 0]
    if partners_with_sales:
        bp = partners_with_sales[0]
        best_partner = {
            "cod_parceiro": bp["cod_parceiro"],
            "nome": bp["nome"],
            "valor_acertado": bp["valor_acertado"],
            "share_pct": bp["share_pct"],
            "qtd_acertos": bp["qtd_acertos"],
            "qtd_exemplares": bp["qtd_exemplares"],
            "ultimo_acerto_data": bp["ultimo_acerto_data"],
            "taxa_giro_pct": bp["taxa_giro_pct"],
        }

    contract_meta = {
        "C": {"label": "Fornecedores (Compra)", "partner_label": "Fornecedor", "partners_plural": "Fornecedores", "fin_label": "Pago"},
        "V": {"label": "Clientes (Venda)", "partner_label": "Cliente", "partners_plural": "Clientes", "fin_label": "Recebido"},
        "E": {"label": "Feiras & Eventos (Exposição)", "partner_label": "Evento / Cliente", "partners_plural": "Eventos / Clientes", "fin_label": "Recebido"},
    }[contract_type]

    response = {
        "contract_type": contract_type,
        "contract_label": contract_meta["label"],
        "partner_label": contract_meta["partner_label"],
        "partners_plural": contract_meta["partners_plural"],
        "fin_paid_label": contract_meta["fin_label"],
        "period": {
            "date_from": d_from.isoformat(),
            "date_to": d_to.isoformat(),
            "period_days": max(1, (d_to - d_from).days + 1),
        },
        "kpis": {
            "valor_acertado": round(tot_valor_acertado, 2),
            "qtd_acertos": tot_acertos,
            "qtd_exemplares": int(round(tot_exemplares)),
            "qtd_parceiros_acertados": len(partners_with_sales),
            "qtd_contratos_ativos": tot_contratos_ativos,
            "ticket_medio_acerto": round(tot_valor_acertado / tot_acertos, 2) if tot_acertos > 0 else 0.0,
            "desconto_medio_pct": round(((tot_valor_bruto - tot_valor_acertado) / tot_valor_bruto) * 100.0, 1) if tot_valor_bruto > 0 else 0.0,
            "saldo_aberto_qtd": int(round(tot_open_qtd)),
            "saldo_aberto_valor": round(tot_open_val, 2),
            "taxa_giro_pct": round((tot_ctr_vendida / tot_ctr_atendida) * 100.0, 1) if tot_ctr_atendida > 0 else None,
            "financeiro": {
                "valor_pago_recebido": round(tot_fin_pago, 2),
                "valor_aberto": round(tot_fin_aberto, 2),
                "valor_vencido": round(tot_fin_vencido, 2),
            },
            "melhor_parceiro": best_partner,
        },
        "monthly_series": monthly_series,
        "by_partner": by_partner,
        "recent_settlements": recent_settlements,
        "by_item": by_item,
        "meta": {
            "elapsed_ms": int((time.time() - t0) * 1000),
            "from_cache": False,
            "cache_age_seconds": 0,
            "branches_count": len(target_branches),
            "generated_at": _now_brt().isoformat(),
        },
    }

    _CONSIGN_CACHE[cache_key] = (now_ts, response)
    _prune_cache(_CONSIGN_CACHE, _OVERVIEW_TTL_SECONDS)
    return response
