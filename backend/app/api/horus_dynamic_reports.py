"""
horus_dynamic_reports.py
------------------------
API do Módulo "Relatórios Dinâmicos Horus Direct + Copiloto IA (Gemini API)".

Características Arquiteturais:
- 100% isolado das rotas DBM (/dbm/*, /proposals/desk) e Análise de Itens (/horus-direct/analise-itens).
- Habilitado no Painel Master por seller com Horus SQL ativo (`horus_sql_feature_relatorios_dinamicos`).
- Compilador T-SQL determinístico READ-ONLY (`SELECT` + `WITH (NOLOCK)` + parâmetros `%s`),
  respeitando `/logistics/branches` (Empresa/Filial/Local) e `horus_legacy_pagination`.
- Copiloto Híbrido: Gemini API (chave global + cota diária com alerta 80% e trava 100%) +
  Motor de Perguntas Guiadas Local (0 tokens) + Fallback Semântico Local.
- Exportação Excel (.xlsx) em modo streaming (`openpyxl write_only=True`) e fuso `America/Sao_Paulo`.
"""

from __future__ import annotations

import io
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.horus_semantic_catalog import (
    DEFAULT_COLUMNS_BY_GROUP,
    FIELD_CATALOG,
    FILTER_OPERATORS,
    GROUP_MODES,
    SYSTEM_PRESETS,
    ReportFilter,
    ReportSpec,
    _parse_local_report_intent,
    apply_quick_answer,
    build_next_guided_question,
    call_gemini_report_planner,
    get_ai_quota_status,
    get_gemini_config,
)
from app.db.session import get_db
from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError
from app.models.company_settings import CompanySettings
from app.models.horus_dynamic_report import HorusReportRun, HorusReportTemplate
from app.models.seller_branch import SellerBranch

logger = logging.getLogger("cronuz.horus_dynamic_reports")

router = APIRouter(prefix="/horus-direct/reports", tags=["horus-dynamic-reports"])

BRT_TZ = timezone(timedelta(hours=-3))
MAX_EXPORT_ROWS = 50000


# ── Helpers de Autenticação, Permissão e Filiais ─────────────────────────────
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
    raise HTTPException(status_code=400, detail="Empresa (Seller) não identificada para executar relatórios.")


def _assert_feature_access(db: Session, company_id: int, is_master: bool) -> CompanySettings:
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    if not settings:
        raise HTTPException(status_code=404, detail="Configurações da empresa não encontradas.")
    if not is_master and not getattr(settings, "horus_sql_feature_relatorios_dinamicos", False):
        raise HTTPException(
            status_code=403,
            detail="O módulo 'Relatórios Dinâmicos Horus Direct' não está habilitado para esta empresa. Solicite a ativação no Painel Master.",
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


def _extract_branch_locais(branch: SellerBranch) -> List[int]:
    locais: List[int] = []
    if branch.cod_local and str(branch.cod_local).strip().isdigit():
        locais.append(int(str(branch.cod_local).strip()))
    if isinstance(branch.cod_local_estoque, list):
        for raw_l in branch.cod_local_estoque:
            s_l = str(raw_l or "").strip()
            if s_l.isdigit():
                val_l = int(s_l)
                if val_l not in locais:
                    locais.append(val_l)
    return locais


def _load_seller_branches(db: Session, company_id: int, settings: CompanySettings) -> List[Dict[str, Any]]:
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
        locais = _extract_branch_locais(b)
        loc_label = f" • Local {', '.join(str(x) for x in locais)}" if locais else ""
        nome_clean = (b.nome or f"Filial {fil}").strip()
        branches.append(
            {
                "id": int(b.id),
                "nome": nome_clean,
                "cnpj": b.cnpj or "",
                "cod_empresa": emp,
                "cod_filial": fil,
                "locais": locais,
                "label": f"{nome_clean} (Emp {emp} • Fil {fil}{loc_label})",
            }
        )

    if not branches:
        emp = 1
        fil = 1
        locais: List[int] = []
        for cand_e in (settings.horus_sql_cod_empresa, settings.horus_company):
            if cand_e and str(cand_e).strip().isdigit():
                emp = int(str(cand_e).strip())
                break
        for cand_f in (settings.horus_sql_cod_filial, settings.horus_branch):
            if cand_f and str(cand_f).strip().isdigit():
                fil = int(str(cand_f).strip())
                break
        if settings.horus_stock_local and str(settings.horus_stock_local).strip().isdigit():
            locais.append(int(str(settings.horus_stock_local).strip()))
        loc_label = f" • Local {locais[0]}" if locais else ""
        branches.append(
            {
                "id": 0,
                "nome": f"Filial Principal ({emp}/{fil})",
                "cnpj": "",
                "cod_empresa": emp,
                "cod_filial": fil,
                "locais": locais,
                "label": f"Filial Principal (Emp {emp} • Fil {fil}{loc_label})",
            }
        )
    return branches


# ── Schemas de Request ───────────────────────────────────────────────────────
class QuickAnswerPayload(BaseModel):
    step: Literal["branches", "stock_scope", "grouping", "publisher_scope"]
    value: Any


class AssistantRequest(BaseModel):
    message: Optional[str] = None
    current_spec: Optional[ReportSpec] = None
    answered_steps: List[str] = Field(default_factory=list)
    quick_answer: Optional[QuickAnswerPayload] = None
    company_id: Optional[int] = None


class ExecuteReportRequest(BaseModel):
    spec: ReportSpec
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=100, ge=10, le=200)
    template_id: Optional[int] = None
    company_id: Optional[int] = None


class TemplateCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    description: Optional[str] = None
    spec: ReportSpec
    is_shared: bool = True
    company_id: Optional[int] = None


class TemplateUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=160)
    description: Optional[str] = None
    spec: Optional[ReportSpec] = None
    is_shared: Optional[bool] = None


# ── Compilador T-SQL Determinístico (READ-ONLY + WITH (NOLOCK)) ──────────────
def _sql_escape_nstr(text: str) -> str:
    return (text or "").replace("'", "''")


def _compile_filter_clause(
    f: ReportFilter,
    col_sql_map: Dict[str, str],
) -> Tuple[Optional[str], List[Any]]:
    if f.field not in col_sql_map:
        return None, []
    expr = col_sql_map[f.field]
    ftype = FIELD_CATALOG[f.field]["type"]
    op = f.operator

    if ftype in ("text", "code"):
        val_str = str(f.value or "").strip()
        if not val_str:
            return None, []
        if op == "contains":
            return f"UPPER({expr}) LIKE UPPER(%s)", [f"%{val_str}%"]
        if op == "eq":
            if f.field in ("cod_item", "cod_empresa", "cod_filial") and val_str.lstrip("-").isdigit():
                return f"{expr} = %s", [int(val_str)]
            return f"UPPER({expr}) = UPPER(%s)", [val_str]
        if op == "neq":
            if f.field in ("cod_item", "cod_empresa", "cod_filial") and val_str.lstrip("-").isdigit():
                return f"{expr} <> %s", [int(val_str)]
            return f"UPPER({expr}) <> UPPER(%s)", [val_str]
        return f"UPPER({expr}) LIKE UPPER(%s)", [f"%{val_str}%"]

    # Numérico (integer, currency, percent)
    try:
        raw_num = str(f.value).replace("R$", "").replace("%", "").strip()
        if "," in raw_num and "." in raw_num:
            raw_num = raw_num.replace(".", "").replace(",", ".")
        elif "," in raw_num:
            raw_num = raw_num.replace(",", ".")
        num_val = float(raw_num)
    except Exception:
        return None, []

    op_sql = {
        "eq": "=",
        "neq": "<>",
        "gt": ">",
        "gte": ">=",
        "lt": "<",
        "lte": "<=",
    }.get(op, "=")
    return f"{expr} {op_sql} %s", [num_val]


def _compile_estoque_report_sql(
    spec: ReportSpec,
    target_branches: List[Dict[str, Any]],
    legacy_pagination: bool,
    page: int,
    page_size: int,
    for_export: bool = False,
) -> Dict[str, Any]:
    """
    Compila ReportSpec em T-SQL 100% seguro, somente leitura, com WITH (NOLOCK)
    e suporte exato a multi-filial + COD_LOCAL + horus_legacy_pagination.
    """
    clean_spec = spec.sanitize()

    # 1. CTE SelectedBranches (compatível com SQL Server 2008+)
    branch_selects: List[str] = []
    local_selects: List[str] = []
    for b in target_branches:
        bid = int(b["id"])
        emp = int(b["cod_empresa"])
        fil = int(b["cod_filial"])
        bname = _sql_escape_nstr(str(b["nome"])[:120])
        locais = [int(x) for x in (b.get("locais") or [])]
        use_local = 1 if locais else 0
        branch_selects.append(
            f"SELECT {bid} AS branch_id, N'{bname}' AS filial_nome, {emp} AS cod_empresa, {fil} AS cod_filial, {use_local} AS use_local"
        )
        for loc in locais:
            local_selects.append(
                f"SELECT {bid} AS branch_id, {emp} AS cod_empresa, {fil} AS cod_filial, {loc} AS cod_local"
            )

    cte_branches = "SelectedBranches AS (\n        " + "\n        UNION ALL\n        ".join(branch_selects) + "\n    )"

    has_locals = bool(local_selects)
    if has_locals:
        cte_locals = (
            ",\n    SelectedBranchLocals AS (\n        "
            + "\n        UNION ALL\n        ".join(local_selects)
            + "\n    ),\n    LocalBalances AS (\n"
            "        SELECT\n"
            "            SBL.branch_id,\n"
            "            TSI.COD_ITEM AS cod_item,\n"
            "            SUM(ISNULL(TSI.SALDO_TOTAL, 0)) AS saldo_local\n"
            "        FROM TABELA_SALDO_ITENS TSI WITH (NOLOCK)\n"
            "        INNER JOIN SelectedBranchLocals SBL\n"
            "            ON SBL.cod_empresa = TSI.COD_EMPRESA\n"
            "           AND SBL.cod_filial = TSI.COD_FILIAL\n"
            "           AND SBL.cod_local = TSI.COD_LOCAL\n"
            "        GROUP BY SBL.branch_id, TSI.COD_ITEM\n"
            "    )"
        )
        local_join_sql = "LEFT JOIN LocalBalances LB ON LB.branch_id = B.branch_id AND LB.cod_item = I.COD_ITEM"
        saldo_disp_expr = (
            "CASE WHEN B.use_local = 1 THEN CAST(ISNULL(LB.saldo_local, 0) AS FLOAT) "
            "ELSE CAST(ISNULL(TSG.SALDO_VENDAVEL, 0) - ISNULL(TSG.SALDO_RESERVADO_VENDA, 0) AS FLOAT) END"
        )
    else:
        cte_locals = ""
        local_join_sql = ""
        saldo_disp_expr = "CAST(ISNULL(TSG.SALDO_VENDAVEL, 0) - ISNULL(TSG.SALDO_RESERVADO_VENDA, 0) AS FLOAT)"

    # Separa filtros pré-agregação (dimensões de produto) e pós-agregação (métricas/saldos)
    pre_filter_fields = {"cod_item", "isbn", "titulo", "editora", "assunto", "situacao", "qtd_caixa"}
    post_filter_fields = {
        "saldo_disponivel",
        "saldo_fisico",
        "saldo_consignado_recebido",
        "saldo_consignado_enviado",
        "preco_capa",
        "custo_medio",
        "valor_estoque_custo",
        "valor_estoque_capa",
        "margem_bruta_pct",
    }

    pre_col_map = {
        "cod_item": "I.COD_ITEM",
        "isbn": "CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100))",
        "titulo": "CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(400))",
        "editora": "CAST(RTRIM(LTRIM(ISNULL(ED.NOM_FANTASIA, ISNULL(ED.NOM_EDITORA, '')))) AS NVARCHAR(250))",
        "assunto": "CAST(RTRIM(LTRIM(ISNULL(G.NOM_GENERO, ''))) AS NVARCHAR(250))",
        "situacao": "CAST(RTRIM(LTRIM(ISNULL(I.SITUACAO_ITEM, ''))) AS NVARCHAR(60))",
        "qtd_caixa": "ISNULL(I.QTD_ITENS_CAIXA, 0)",
    }

    pre_where_parts: List[str] = ["1 = 1"]
    pre_params: List[Any] = []
    post_where_parts: List[str] = ["1 = 1"]
    post_params: List[Any] = []

    post_col_map = {k: f"F.{k}" for k in post_filter_fields}

    for f in clean_spec.filters:
        if f.field in pre_filter_fields:
            clause, p = _compile_filter_clause(f, pre_col_map)
            if clause:
                pre_where_parts.append(clause)
                pre_params.extend(p)
        elif f.field in post_filter_fields:
            clause, p = _compile_filter_clause(f, post_col_map)
            if clause:
                post_where_parts.append(clause)
                post_params.extend(p)

    pre_where_sql = "\n          AND ".join(pre_where_parts)
    post_where_sql = "\n      AND ".join(post_where_parts)

    cte_base = f"""
    BaseRows AS (
        SELECT
            B.branch_id,
            B.filial_nome,
            B.cod_empresa,
            B.cod_filial,
            I.COD_ITEM AS cod_item,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100)) AS isbn,
            CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(400)) AS titulo,
            CAST(RTRIM(LTRIM(ISNULL(ED.NOM_FANTASIA, ISNULL(ED.NOM_EDITORA, '')))) AS NVARCHAR(250)) AS editora,
            CAST(RTRIM(LTRIM(ISNULL(G.NOM_GENERO, ''))) AS NVARCHAR(250)) AS assunto,
            ISNULL(I.QTD_ITENS_CAIXA, 0) AS qtd_caixa,
            CAST(RTRIM(LTRIM(ISNULL(I.SITUACAO_ITEM, ''))) AS NVARCHAR(60)) AS situacao,
            {saldo_disp_expr} AS saldo_disponivel,
            CAST(ISNULL(TSG.SALDO_ESTOQUE, 0) AS FLOAT) AS saldo_fisico,
            CAST(ISNULL(TSG.SALDO_CONSIGNADO_RECEBIDO, 0) AS FLOAT) AS saldo_consignado_recebido,
            CAST(ISNULL(TSG.SALDO_CONSIGNADO_ENVIADO, 0) AS FLOAT) AS saldo_consignado_enviado,
            CAST(ISNULL(PA.VLR_CAPA, ISNULL(I.VLR_CAPA, 0)) AS FLOAT) AS preco_capa,
            CAST(CASE
                WHEN ISNULL(TSG.CUSTO_MEDIO_ESTOQUE, 0) > 0 THEN TSG.CUSTO_MEDIO_ESTOQUE
                ELSE ISNULL(TSG.CUSTO_MEDIO_ESTOQUE_REAL, 0)
            END AS FLOAT) AS custo_medio
        FROM TABELA_SALDO_ITENS_GERAL TSG WITH (NOLOCK)
        INNER JOIN SelectedBranches B
            ON B.cod_empresa = TSG.COD_EMPRESA
           AND B.cod_filial = TSG.COD_FILIAL
        INNER JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK)
            ON I.COD_ITEM = TSG.COD_ITEM
        LEFT JOIN EDITORA ED WITH (NOLOCK)
            ON ED.COD_EDITORA = I.COD_EDITORA
        LEFT JOIN TABELA_GENERO G WITH (NOLOCK)
            ON G.COD_GENERO = I.COD_GENERO
        LEFT JOIN (
            SELECT COD_ITEM, MAX(VLR_CAPA) AS VLR_CAPA
            FROM ITENS_ESTPRECO_ATUAL WITH (NOLOCK)
            GROUP BY COD_ITEM
        ) PA ON PA.COD_ITEM = I.COD_ITEM
        {local_join_sql}
        WHERE {pre_where_sql}
    )"""

    # 2. CTE FinalSet (respeita o modo de agrupamento escolhido)
    if clean_spec.group_by == "NONE":
        cte_final = """
    FinalSet AS (
        SELECT
            cod_item,
            isbn,
            titulo,
            editora,
            assunto,
            situacao,
            qtd_caixa,
            filial_nome,
            cod_empresa,
            cod_filial,
            1 AS qtd_skus,
            saldo_disponivel,
            saldo_fisico,
            saldo_consignado_recebido,
            saldo_consignado_enviado,
            preco_capa,
            custo_medio,
            ROUND(saldo_disponivel * custo_medio, 2) AS valor_estoque_custo,
            ROUND(saldo_disponivel * preco_capa, 2) AS valor_estoque_capa,
            CASE
                WHEN preco_capa > 0 AND custo_medio > 0 THEN ROUND(((preco_capa - custo_medio) / preco_capa) * 100.0, 2)
                ELSE 0.0
            END AS margem_bruta_pct
        FROM BaseRows
    )"""
    elif clean_spec.group_by == "ITEM":
        cte_final = """
    FinalSet AS (
        SELECT
            cod_item,
            MAX(isbn) AS isbn,
            MAX(titulo) AS titulo,
            MAX(editora) AS editora,
            MAX(assunto) AS assunto,
            MAX(situacao) AS situacao,
            MAX(qtd_caixa) AS qtd_caixa,
            N'Consolidado' AS filial_nome,
            0 AS cod_empresa,
            0 AS cod_filial,
            1 AS qtd_skus,
            SUM(saldo_disponivel) AS saldo_disponivel,
            SUM(saldo_fisico) AS saldo_fisico,
            SUM(saldo_consignado_recebido) AS saldo_consignado_recebido,
            SUM(saldo_consignado_enviado) AS saldo_consignado_enviado,
            MAX(preco_capa) AS preco_capa,
            CASE
                WHEN SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END) > 0
                    THEN ROUND(
                        SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel * custo_medio ELSE 0 END)
                        / SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END), 2
                    )
                ELSE ROUND(AVG(custo_medio), 2)
            END AS custo_medio,
            ROUND(SUM(saldo_disponivel * custo_medio), 2) AS valor_estoque_custo,
            ROUND(SUM(saldo_disponivel * preco_capa), 2) AS valor_estoque_capa,
            CASE
                WHEN SUM(saldo_disponivel * preco_capa) > 0 AND SUM(saldo_disponivel * custo_medio) > 0
                    THEN ROUND(((SUM(saldo_disponivel * preco_capa) - SUM(saldo_disponivel * custo_medio)) / SUM(saldo_disponivel * preco_capa)) * 100.0, 2)
                WHEN MAX(preco_capa) > 0 AND AVG(custo_medio) > 0
                    THEN ROUND(((MAX(preco_capa) - AVG(custo_medio)) / MAX(preco_capa)) * 100.0, 2)
                ELSE 0.0
            END AS margem_bruta_pct
        FROM BaseRows
        GROUP BY cod_item
    )"""
    elif clean_spec.group_by == "EDITORA":
        cte_final = """
    FinalSet AS (
        SELECT
            0 AS cod_item,
            N'' AS isbn,
            N'' AS titulo,
            CASE WHEN RTRIM(LTRIM(ISNULL(editora, ''))) = '' THEN N'(SEM EDITORA)' ELSE editora END AS editora,
            N'' AS assunto,
            N'' AS situacao,
            0 AS qtd_caixa,
            N'Todas' AS filial_nome,
            0 AS cod_empresa,
            0 AS cod_filial,
            COUNT(DISTINCT CASE WHEN saldo_disponivel > 0 THEN cod_item ELSE NULL END) AS qtd_skus,
            SUM(saldo_disponivel) AS saldo_disponivel,
            SUM(saldo_fisico) AS saldo_fisico,
            SUM(saldo_consignado_recebido) AS saldo_consignado_recebido,
            SUM(saldo_consignado_enviado) AS saldo_consignado_enviado,
            ROUND(AVG(NULLIF(preco_capa, 0)), 2) AS preco_capa,
            CASE
                WHEN SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END) > 0
                    THEN ROUND(
                        SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel * custo_medio ELSE 0 END)
                        / SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END), 2
                    )
                ELSE ROUND(AVG(NULLIF(custo_medio, 0)), 2)
            END AS custo_medio,
            ROUND(SUM(saldo_disponivel * custo_medio), 2) AS valor_estoque_custo,
            ROUND(SUM(saldo_disponivel * preco_capa), 2) AS valor_estoque_capa,
            CASE
                WHEN SUM(saldo_disponivel * preco_capa) > 0
                    THEN ROUND(((SUM(saldo_disponivel * preco_capa) - SUM(saldo_disponivel * custo_medio)) / SUM(saldo_disponivel * preco_capa)) * 100.0, 2)
                ELSE 0.0
            END AS margem_bruta_pct
        FROM BaseRows
        GROUP BY CASE WHEN RTRIM(LTRIM(ISNULL(editora, ''))) = '' THEN N'(SEM EDITORA)' ELSE editora END
    )"""
    else:  # FILIAL
        cte_final = """
    FinalSet AS (
        SELECT
            0 AS cod_item,
            N'' AS isbn,
            N'' AS titulo,
            N'' AS editora,
            N'' AS assunto,
            N'' AS situacao,
            0 AS qtd_caixa,
            filial_nome,
            cod_empresa,
            cod_filial,
            COUNT(DISTINCT CASE WHEN saldo_disponivel > 0 THEN cod_item ELSE NULL END) AS qtd_skus,
            SUM(saldo_disponivel) AS saldo_disponivel,
            SUM(saldo_fisico) AS saldo_fisico,
            SUM(saldo_consignado_recebido) AS saldo_consignado_recebido,
            SUM(saldo_consignado_enviado) AS saldo_consignado_enviado,
            ROUND(AVG(NULLIF(preco_capa, 0)), 2) AS preco_capa,
            CASE
                WHEN SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END) > 0
                    THEN ROUND(
                        SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel * custo_medio ELSE 0 END)
                        / SUM(CASE WHEN saldo_disponivel > 0 THEN saldo_disponivel ELSE 0 END), 2
                    )
                ELSE ROUND(AVG(NULLIF(custo_medio, 0)), 2)
            END AS custo_medio,
            ROUND(SUM(saldo_disponivel * custo_medio), 2) AS valor_estoque_custo,
            ROUND(SUM(saldo_disponivel * preco_capa), 2) AS valor_estoque_capa,
            CASE
                WHEN SUM(saldo_disponivel * preco_capa) > 0
                    THEN ROUND(((SUM(saldo_disponivel * preco_capa) - SUM(saldo_disponivel * custo_medio)) / SUM(saldo_disponivel * preco_capa)) * 100.0, 2)
                ELSE 0.0
            END AS margem_bruta_pct
        FROM BaseRows
        GROUP BY branch_id, filial_nome, cod_empresa, cod_filial
    )"""

    # Se agrupado por EDITORA ou FILIAL e o filtro for saldo_disponivel > 0, também aplicamos pós-agregação
    # (ex.: remove editoras cujo total zerou). Em modos analíticos, filtra cada linha.
    cte_header = f";WITH {cte_branches}{cte_locals},{cte_base},{cte_final}"
    all_params = tuple(pre_params + post_params)

    select_cols_sql = ", ".join(f"F.{col}" for col in clean_spec.columns)
    order_col = clean_spec.sort_by
    order_dir = "ASC" if clean_spec.sort_dir == "ASC" else "DESC"
    tie_breaker = "F.cod_item ASC" if clean_spec.group_by in ("NONE", "ITEM") else (
        "F.editora ASC" if clean_spec.group_by == "EDITORA" else "F.filial_nome ASC"
    )
    order_clause = f"ORDER BY F.{order_col} {order_dir}, {tie_breaker}"

    # Query de Resumo Global (KPIs)
    summary_sql = f"""{cte_header}
    SELECT
        COUNT(*) AS total_rows,
        SUM(ISNULL(F.qtd_skus, 0)) AS total_skus,
        SUM(ISNULL(F.saldo_disponivel, 0)) AS total_units_available,
        SUM(ISNULL(F.saldo_fisico, 0)) AS total_units_physical,
        ROUND(SUM(ISNULL(F.valor_estoque_custo, 0)), 2) AS total_value_cost,
        ROUND(SUM(ISNULL(F.valor_estoque_capa, 0)), 2) AS total_value_cover
    FROM FinalSet F
    WHERE {post_where_sql}
    """

    # Query de Dados (respeitando horus_legacy_pagination!)
    if for_export:
        data_sql = f"""{cte_header}
    SELECT TOP ({MAX_EXPORT_ROWS})
        {select_cols_sql}
    FROM FinalSet F
    WHERE {post_where_sql}
    {order_clause}
    """
        pagination_mode = f"TOP ({MAX_EXPORT_ROWS}) — Exportação Streaming"
    else:
        offset = (page - 1) * page_size
        if legacy_pagination:
            # SQL Server 2008 / Legado — sem OFFSET/FETCH
            data_sql = f"""{cte_header},
    Paged AS (
        SELECT
            {select_cols_sql},
            ROW_NUMBER() OVER ({order_clause}) AS _rn
        FROM FinalSet F
        WHERE {post_where_sql}
    )
    SELECT {", ".join(clean_spec.columns)}
    FROM Paged
    WHERE _rn > {offset} AND _rn <= {offset + page_size}
    ORDER BY _rn ASC
    """
            pagination_mode = "ROW_NUMBER() (horus_legacy_pagination=True)"
        else:
            # SQL Server 2012+ — OFFSET/FETCH nativo
            data_sql = f"""{cte_header}
    SELECT
        {select_cols_sql}
    FROM FinalSet F
    WHERE {post_where_sql}
    {order_clause}
    OFFSET {offset} ROWS
    FETCH NEXT {page_size} ROWS ONLY
    """
            pagination_mode = "OFFSET/FETCH (SQL Server Moderno)"

    tables_used = [
        "TABELA_SALDO_ITENS_GERAL (NOLOCK)",
        "ITENS_ESTOQUE_GERAL (NOLOCK)",
        "EDITORA (NOLOCK)",
        "TABELA_GENERO (NOLOCK)",
        "ITENS_ESTPRECO_ATUAL (NOLOCK)",
    ]
    if has_locals:
        tables_used.append("TABELA_SALDO_ITENS (NOLOCK — por COD_LOCAL)")

    return {
        "spec": clean_spec,
        "summary_sql": summary_sql,
        "data_sql": data_sql,
        "params": all_params,
        "tables_used": tables_used,
        "pagination_mode": pagination_mode,
        "uses_local_stock": has_locals,
    }


def _serialize_row(raw: Dict[str, Any], columns: List[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for col in columns:
        val = raw.get(col)
        ctype = FIELD_CATALOG[col]["type"]
        if ctype == "integer":
            out[col] = int(round(float(val or 0)))
        elif ctype in ("currency", "percent"):
            out[col] = round(float(val or 0.0), 2)
        elif val is None:
            out[col] = ""
        else:
            out[col] = str(val).strip()
    return out


# ── Endpoints REST ───────────────────────────────────────────────────────────
@router.get("/bootstrap")
def get_reports_bootstrap(
    company_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    settings = _assert_feature_access(db, cid, is_master)

    branches = _load_seller_branches(db, cid, settings)
    quota_status = get_ai_quota_status(db, cid)

    saved_rows = (
        db.query(HorusReportTemplate)
        .filter(HorusReportTemplate.company_id == cid)
        .order_by(HorusReportTemplate.updated_at.desc(), HorusReportTemplate.id.desc())
        .all()
    )
    templates = [
        {
            "id": t.id,
            "name": t.name,
            "description": t.description or "",
            "dataset_id": t.dataset_id,
            "spec": t.spec_json or {},
            "is_shared": bool(t.is_shared),
            "created_at": t.created_at.astimezone(BRT_TZ).strftime("%d/%m/%Y %H:%M") if t.created_at else None,
            "updated_at": t.updated_at.astimezone(BRT_TZ).strftime("%d/%m/%Y %H:%M") if t.updated_at else None,
        }
        for t in saved_rows
    ]

    return {
        "company_id": cid,
        "is_master": is_master,
        "horus_sql_enabled": bool(settings.horus_sql_enabled),
        "horus_legacy_pagination": bool(getattr(settings, "horus_legacy_pagination", False)),
        "branches": branches,
        "catalog": {
            "dataset_id": "estoque_produtos",
            "dataset_label": "Estoque, Produtos, Preços & Custos Multi-Filial (Horus ERP)",
            "fields": list(FIELD_CATALOG.values()),
            "group_modes": GROUP_MODES,
            "operators": FILTER_OPERATORS,
            "default_columns_by_group": DEFAULT_COLUMNS_BY_GROUP,
            "system_presets": SYSTEM_PRESETS,
        },
        "templates": templates,
        "quota": quota_status,
        "roadmap_note": "V1 homologada para Estoque, Produtos, Preços, Custos e Editoras Multi-Filial. Análises de Contratos de Consignação serão liberadas após mapeamento dedicado no SQL Server do Horus.",
    }


@router.post("/assistant")
async def assistant_plan_report(
    payload: AssistantRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Assistente Híbrido Guiado:
    - Se `quick_answer` for enviado (clique nos chips de perguntas guiadas): processa 100% local (0 tokens Gemini).
    - Se `message` em texto livre for enviada: tenta Gemini API (se configurado e dentro da cota diária),
      com fallback automático e transparente para o Interpretador Semântico Local.
    """
    user_id, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, payload.company_id)
    settings = _assert_feature_access(db, cid, is_master)
    branches = _load_seller_branches(db, cid, settings)

    base_spec = (payload.current_spec or ReportSpec()).sanitize()
    answered_steps = list(payload.answered_steps or [])

    # Caso 1: Clique em opção guiada (0 chamadas na IA!)
    if payload.quick_answer is not None:
        new_spec, new_steps, ack = apply_quick_answer(
            base_spec,
            answered_steps,
            payload.quick_answer.step,
            payload.quick_answer.value,
        )
        next_q, ready = build_next_guided_question(new_spec, branches, new_steps)
        if ready:
            ack = f"{ack} Tudo pronto! Revise o resumo ao lado e clique em Executar Relatório (F2)."
        return {
            "spec": new_spec.model_dump(),
            "answered_steps": new_steps,
            "assistant_message": ack,
            "next_question": next_q,
            "ready_to_run": ready,
            "used_ai_provider": "LOCAL_GUIDED",
            "ai_notice": None,
            "quota": get_ai_quota_status(db, cid),
        }

    # Caso 2: Texto livre do usuário
    user_msg = (payload.message or "").strip()
    if not user_msg:
        next_q, ready = build_next_guided_question(base_spec, branches, answered_steps)
        return {
            "spec": base_spec.model_dump(),
            "answered_steps": answered_steps,
            "assistant_message": "Olá! Descreva qual relatório de estoque do Horus você deseja montar ou responda às perguntas guiadas abaixo.",
            "next_question": next_q,
            "ready_to_run": ready,
            "used_ai_provider": "LOCAL_GUIDED",
            "ai_notice": None,
            "quota": get_ai_quota_status(db, cid),
        }

    quota = get_ai_quota_status(db, cid)
    cfg = get_gemini_config()
    used_provider = "LOCAL_FALLBACK"
    ai_notice: Optional[str] = None
    tokens_in = 0
    tokens_out = 0
    started = time.perf_counter()

    new_spec = base_spec
    new_steps = list(answered_steps)
    reply_text = ""

    if not quota["blocked"]:
        parsed, tokens_in, tokens_out, err_msg = await call_gemini_report_planner(
            user_msg, base_spec, branches, answered_steps
        )
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        if parsed is not None:
            try:
                valid_branch_ids = {int(b["id"]) for b in branches}
                raw_b_ids = [
                    int(x) for x in (parsed.get("branch_ids") or [])
                    if str(x).lstrip("-").isdigit() and int(x) in valid_branch_ids
                ]
                raw_filters: List[ReportFilter] = []
                for rf in (parsed.get("filters") or []):
                    if isinstance(rf, dict) and rf.get("field") in FIELD_CATALOG:
                        try:
                            raw_filters.append(
                                ReportFilter(
                                    field=rf["field"],
                                    operator=rf.get("operator", "contains"),
                                    value=rf.get("value"),
                                )
                            )
                        except Exception:
                            pass

                candidate = ReportSpec(
                    dataset_id="estoque_produtos",
                    group_by=parsed.get("group_by") if parsed.get("group_by") in ("NONE", "ITEM", "EDITORA", "FILIAL") else base_spec.group_by,
                    branch_ids=raw_b_ids,
                    columns=[str(c) for c in (parsed.get("columns") or base_spec.columns) if str(c) in FIELD_CATALOG],
                    filters=raw_filters,
                    sort_by=str(parsed.get("sort_by") or base_spec.sort_by),
                    sort_dir="ASC" if str(parsed.get("sort_dir") or "").upper() == "ASC" else "DESC",
                    limit=base_spec.limit,
                ).sanitize()

                new_spec = candidate
                for st in (parsed.get("detected_steps") or []):
                    if st in ("branches", "stock_scope", "grouping", "publisher_scope") and st not in new_steps:
                        new_steps.append(st)

                reply_text = str(parsed.get("assistant_reply") or "Montei a base do seu relatório conforme solicitado.").strip()
                used_provider = "GEMINI"

                # Registra consumo bem-sucedido na auditoria/cota
                db.add(
                    HorusReportRun(
                        company_id=cid,
                        user_id=user_id,
                        run_type="AI_PLAN",
                        ai_provider="GEMINI",
                        ai_model=cfg["model"],
                        ai_prompt_text=user_msg[:1000],
                        ai_tokens_in=tokens_in,
                        ai_tokens_out=tokens_out,
                        dataset_id="estoque_produtos",
                        spec_json=new_spec.model_dump(),
                        duration_ms=elapsed_ms,
                        status="SUCCESS",
                    )
                )
                db.commit()
            except Exception as parse_exc:
                logger.warning("[HorusDynamicReports] Falha ao validar JSON do Gemini: %s", parse_exc)
                err_msg = f"Resposta estruturada do Gemini inválida ({parse_exc}); aplicado interpretador local."

        if used_provider != "GEMINI":
            # Fallback local transparente
            new_spec, new_steps, reply_text = _parse_local_report_intent(user_msg, base_spec, branches, answered_steps)
            ai_notice = f"{err_msg or 'Gemini indisponível'} — Modo Inteligente Local aplicado automaticamente."
            db.add(
                HorusReportRun(
                    company_id=cid,
                    user_id=user_id,
                    run_type="AI_PLAN",
                    ai_provider="LOCAL_FALLBACK",
                    ai_model=cfg["model"],
                    ai_prompt_text=user_msg[:1000],
                    dataset_id="estoque_produtos",
                    spec_json=new_spec.model_dump(),
                    duration_ms=elapsed_ms,
                    status="ERROR" if err_msg else "QUOTA_BLOCKED",
                    error_detail=err_msg,
                )
            )
            db.commit()
    else:
        # Cota atingida ou sem chave — usa interpretador local sem falhar
        new_spec, new_steps, reply_text = _parse_local_report_intent(user_msg, base_spec, branches, answered_steps)
        ai_notice = quota.get("status_message")
        db.add(
            HorusReportRun(
                company_id=cid,
                user_id=user_id,
                run_type="AI_PLAN",
                ai_provider="LOCAL_FALLBACK",
                ai_prompt_text=user_msg[:1000],
                dataset_id="estoque_produtos",
                spec_json=new_spec.model_dump(),
                status="QUOTA_BLOCKED" if cfg["configured"] else "SUCCESS",
                error_detail=ai_notice,
            )
        )
        db.commit()

    next_q, ready = build_next_guided_question(new_spec, branches, new_steps)
    if ready and "Executar" not in reply_text:
        reply_text = f"{reply_text} Tudo pronto — você já pode clicar em Executar Relatório (F2) ou refinar os campos."

    return {
        "spec": new_spec.model_dump(),
        "answered_steps": new_steps,
        "assistant_message": reply_text,
        "next_question": next_q,
        "ready_to_run": ready,
        "used_ai_provider": used_provider,
        "ai_notice": ai_notice,
        "quota": get_ai_quota_status(db, cid),
    }


@router.post("/execute")
def execute_dynamic_report(
    payload: ExecuteReportRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Executa o ReportSpec compilado contra o SQL Server do Horus (READ-ONLY + WITH (NOLOCK))."""
    user_id, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, payload.company_id)
    settings = _assert_feature_access(db, cid, is_master)

    if not settings.horus_sql_enabled:
        raise HTTPException(
            status_code=400,
            detail="Conexão Horus SQL Direct não está ativa para esta empresa. Configure e ative em Configurações > Integrações > Horus SQL Direct.",
        )

    branches = _load_seller_branches(db, cid, settings)
    spec = payload.spec.sanitize()

    if spec.branch_ids:
        target_branches = [b for b in branches if int(b["id"]) in spec.branch_ids]
        if not target_branches:
            raise HTTPException(
                status_code=400,
                detail="Nenhuma das filiais selecionadas foi encontrada no cadastro ativo (/logistics/branches).",
            )
    else:
        target_branches = branches

    legacy_pag = bool(getattr(settings, "horus_legacy_pagination", False))
    compiled = _compile_estoque_report_sql(
        spec=spec,
        target_branches=target_branches,
        legacy_pagination=legacy_pag,
        page=payload.page,
        page_size=payload.page_size,
        for_export=False,
    )

    started = time.perf_counter()
    try:
        sql_client = HorusSQLClient(db, cid, pool_slot="dynamic_reports")
        summary_rows = sql_client.query(compiled["summary_sql"], compiled["params"] or None, max_rows=1)
        data_rows = sql_client.query(compiled["data_sql"], compiled["params"] or None, max_rows=payload.page_size)
    except HorusSQLConfigError as cfg_err:
        raise HTTPException(status_code=400, detail=f"Configuração Horus SQL Direct incompleta: {cfg_err}")
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        err_msg = f"Falha ao executar relatório no SQL Server Horus ({settings.horus_sql_host}/{settings.horus_sql_database}): {exc}"
        logger.error("[HorusDynamicReports] %s", err_msg)
        db.add(
            HorusReportRun(
                company_id=cid,
                user_id=user_id,
                template_id=payload.template_id,
                run_type="EXECUTE",
                ai_provider="NONE",
                dataset_id=spec.dataset_id,
                spec_json=spec.model_dump(),
                duration_ms=elapsed_ms,
                status="ERROR",
                error_detail=err_msg[:2000],
            )
        )
        db.commit()
        raise HTTPException(status_code=502, detail=err_msg)

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    s0 = (summary_rows or [{}])[0]
    total_rows = int(s0.get("total_rows") or 0)
    summary = {
        "total_rows": total_rows,
        "total_skus": int(round(float(s0.get("total_skus") or 0))),
        "total_units_available": int(round(float(s0.get("total_units_available") or 0))),
        "total_units_physical": int(round(float(s0.get("total_units_physical") or 0))),
        "total_value_cost": round(float(s0.get("total_value_cost") or 0.0), 2),
        "total_value_cover": round(float(s0.get("total_value_cover") or 0.0), 2),
    }

    cols_meta = [FIELD_CATALOG[c] for c in compiled["spec"].columns]
    rows_clean = [_serialize_row(r, compiled["spec"].columns) for r in (data_rows or [])]

    db.add(
        HorusReportRun(
            company_id=cid,
            user_id=user_id,
            template_id=payload.template_id,
            run_type="EXECUTE",
            ai_provider="NONE",
            dataset_id=spec.dataset_id,
            spec_json=compiled["spec"].model_dump(),
            row_count=total_rows,
            duration_ms=elapsed_ms,
            status="SUCCESS",
        )
    )
    db.commit()

    return {
        "spec": compiled["spec"].model_dump(),
        "columns": cols_meta,
        "rows": rows_clean,
        "page": payload.page,
        "page_size": payload.page_size,
        "total_rows": total_rows,
        "total_pages": max(1, (total_rows + payload.page_size - 1) // payload.page_size),
        "summary": summary,
        "applied_rule": {
            "duration_ms": elapsed_ms,
            "executed_at_brt": datetime.now(BRT_TZ).strftime("%d/%m/%Y %H:%M:%S"),
            "tables_used": compiled["tables_used"],
            "branches_used": [b["label"] for b in target_branches],
            "uses_local_stock": compiled["uses_local_stock"],
            "pagination_mode": compiled["pagination_mode"],
            "sql_preview": compiled["data_sql"] if is_master else None,
        },
    }


@router.post("/export-xlsx")
def export_dynamic_report_xlsx(
    payload: ExecuteReportRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Exporta até 50.000 linhas em Excel (.xlsx) usando openpyxl write_only=True (baixo uso de RAM)."""
    from openpyxl import Workbook

    user_id, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, payload.company_id)
    settings = _assert_feature_access(db, cid, is_master)

    if not settings.horus_sql_enabled:
        raise HTTPException(status_code=400, detail="Horus SQL Direct não está habilitado para esta empresa.")

    branches = _load_seller_branches(db, cid, settings)
    spec = payload.spec.sanitize()
    target_branches = [b for b in branches if int(b["id"]) in spec.branch_ids] if spec.branch_ids else branches
    if not target_branches:
        raise HTTPException(status_code=400, detail="Nenhuma filial válida selecionada para exportação.")

    compiled = _compile_estoque_report_sql(
        spec=spec,
        target_branches=target_branches,
        legacy_pagination=bool(getattr(settings, "horus_legacy_pagination", False)),
        page=1,
        page_size=MAX_EXPORT_ROWS,
        for_export=True,
    )

    started = time.perf_counter()
    try:
        sql_client = HorusSQLClient(db, cid, pool_slot="dynamic_reports")
        rows = sql_client.query(compiled["data_sql"], compiled["params"] or None, max_rows=MAX_EXPORT_ROWS) or []
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Falha ao coletar dados no Horus SQL Server para exportação Excel: {exc}",
        )

    wb = Workbook(write_only=True)
    ws = wb.create_sheet(title="Relatorio_Horus")

    cols = compiled["spec"].columns
    ws.append([FIELD_CATALOG[c]["label"] for c in cols])

    for raw in rows:
        clean_row = _serialize_row(raw, cols)
        ws.append([clean_row[c] for c in cols])

    # Aba de metadados/auditoria
    ws_meta = wb.create_sheet(title="Regra_Aplicada")
    now_str = datetime.now(BRT_TZ).strftime("%d/%m/%Y %H:%M:%S (Brasília)")
    ws_meta.append(["Gerado em", now_str])
    ws_meta.append(["Modo de Agrupamento", compiled["spec"].group_by])
    ws_meta.append(["Filiais Consideradas", " | ".join(b["label"] for b in target_branches)])
    ws_meta.append(["Tabelas Horus (Read-Only)", ", ".join(compiled["tables_used"])])
    ws_meta.append(["Total de Linhas Exportadas", len(rows)])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    db.add(
        HorusReportRun(
            company_id=cid,
            user_id=user_id,
            template_id=payload.template_id,
            run_type="EXPORT_XLSX",
            ai_provider="NONE",
            dataset_id=spec.dataset_id,
            spec_json=compiled["spec"].model_dump(),
            row_count=len(rows),
            duration_ms=elapsed_ms,
            status="SUCCESS",
        )
    )
    db.commit()

    ts_file = datetime.now(BRT_TZ).strftime("%Y%m%d_%H%M%S")
    filename = f"relatorio_horus_estoque_{ts_file}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/publishers")
def search_horus_publishers(
    q: str = Query(default="", max_length=80),
    company_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Autocomplete leve de editoras diretamente da tabela EDITORA do Horus (TOP 30 WITH (NOLOCK))."""
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    settings = _assert_feature_access(db, cid, is_master)

    if not settings.horus_sql_enabled:
        return {"publishers": []}

    term = (q or "").strip()
    try:
        sql_client = HorusSQLClient(db, cid, pool_slot="dynamic_reports")
        if term:
            sql = """
                SELECT TOP 30
                    COD_EDITORA AS cod_editora,
                    CAST(RTRIM(LTRIM(ISNULL(NOM_FANTASIA, ISNULL(NOM_EDITORA, '')))) AS NVARCHAR(200)) AS nome
                FROM EDITORA WITH (NOLOCK)
                WHERE UPPER(ISNULL(NOM_FANTASIA, '')) LIKE UPPER(%s)
                   OR UPPER(ISNULL(NOM_EDITORA, '')) LIKE UPPER(%s)
                ORDER BY ISNULL(NOM_FANTASIA, NOM_EDITORA) ASC
            """
            like_val = f"%{term}%"
            rows = sql_client.query(sql, (like_val, like_val), max_rows=30)
        else:
            sql = """
                SELECT TOP 30
                    COD_EDITORA AS cod_editora,
                    CAST(RTRIM(LTRIM(ISNULL(NOM_FANTASIA, ISNULL(NOM_EDITORA, '')))) AS NVARCHAR(200)) AS nome
                FROM EDITORA WITH (NOLOCK)
                WHERE RTRIM(LTRIM(ISNULL(NOM_FANTASIA, ISNULL(NOM_EDITORA, '')))) <> ''
                ORDER BY ISNULL(NOM_FANTASIA, NOM_EDITORA) ASC
            """
            rows = sql_client.query(sql, None, max_rows=30)
        pubs = [
            {"cod_editora": int(r["cod_editora"]), "nome": str(r.get("nome") or "").strip()}
            for r in (rows or [])
            if str(r.get("nome") or "").strip()
        ]
        return {"publishers": pubs}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao consultar editoras no Horus SQL Server: {exc}")


# ── CRUD de Modelos Salvos por Seller ────────────────────────────────────────
@router.get("/templates")
def list_report_templates(
    company_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)

    rows = (
        db.query(HorusReportTemplate)
        .filter(HorusReportTemplate.company_id == cid)
        .order_by(HorusReportTemplate.updated_at.desc(), HorusReportTemplate.id.desc())
        .all()
    )
    return {
        "templates": [
            {
                "id": t.id,
                "name": t.name,
                "description": t.description or "",
                "dataset_id": t.dataset_id,
                "spec": t.spec_json or {},
                "is_shared": bool(t.is_shared),
                "created_at": t.created_at.astimezone(BRT_TZ).strftime("%d/%m/%Y %H:%M") if t.created_at else None,
                "updated_at": t.updated_at.astimezone(BRT_TZ).strftime("%d/%m/%Y %H:%M") if t.updated_at else None,
            }
            for t in rows
        ]
    }


@router.post("/templates")
def create_report_template(
    payload: TemplateCreateRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    user_id, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, payload.company_id)
    _assert_feature_access(db, cid, is_master)

    clean_spec = payload.spec.sanitize()
    tpl = HorusReportTemplate(
        company_id=cid,
        created_by_user_id=user_id,
        name=payload.name.strip(),
        description=(payload.description or "").strip() or None,
        dataset_id=clean_spec.dataset_id,
        spec_json=clean_spec.model_dump(),
        is_shared=payload.is_shared,
        is_system_preset=False,
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return {
        "success": True,
        "template": {
            "id": tpl.id,
            "name": tpl.name,
            "description": tpl.description or "",
            "dataset_id": tpl.dataset_id,
            "spec": tpl.spec_json,
            "is_shared": bool(tpl.is_shared),
            "created_at": tpl.created_at.astimezone(BRT_TZ).strftime("%d/%m/%Y %H:%M") if tpl.created_at else None,
            "updated_at": tpl.updated_at.astimezone(BRT_TZ).strftime("%d/%m/%Y %H:%M") if tpl.updated_at else None,
        },
    }


@router.put("/templates/{template_id}")
def update_report_template(
    template_id: int,
    payload: TemplateUpdateRequest,
    company_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)

    tpl = (
        db.query(HorusReportTemplate)
        .filter(HorusReportTemplate.id == template_id, HorusReportTemplate.company_id == cid)
        .first()
    )
    if not tpl:
        raise HTTPException(status_code=404, detail="Modelo de relatório não encontrado.")

    if payload.name is not None:
        tpl.name = payload.name.strip()
    if payload.description is not None:
        tpl.description = payload.description.strip() or None
    if payload.spec is not None:
        clean_spec = payload.spec.sanitize()
        tpl.dataset_id = clean_spec.dataset_id
        tpl.spec_json = clean_spec.model_dump()
    if payload.is_shared is not None:
        tpl.is_shared = payload.is_shared

    db.commit()
    db.refresh(tpl)
    return {
        "success": True,
        "template": {
            "id": tpl.id,
            "name": tpl.name,
            "description": tpl.description or "",
            "dataset_id": tpl.dataset_id,
            "spec": tpl.spec_json,
            "is_shared": bool(tpl.is_shared),
            "updated_at": tpl.updated_at.astimezone(BRT_TZ).strftime("%d/%m/%Y %H:%M") if tpl.updated_at else None,
        },
    }


@router.delete("/templates/{template_id}")
def delete_report_template(
    template_id: int,
    company_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)

    tpl = (
        db.query(HorusReportTemplate)
        .filter(HorusReportTemplate.id == template_id, HorusReportTemplate.company_id == cid)
        .first()
    )
    if not tpl:
        raise HTTPException(status_code=404, detail="Modelo de relatório não encontrado.")

    db.delete(tpl)
    db.commit()
    return {"success": True, "deleted_id": template_id}
