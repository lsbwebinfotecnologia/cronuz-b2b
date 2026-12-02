"""
horus_semantic_catalog.py
-------------------------
Catálogo Semântico oficial do Horus ERP (V1: Estoque, Produtos, Preços, Custos & Editoras Multi-Filial),
Motor de Perguntas Guiadas (0 tokens) e Copiloto Híbrido (Gemini API Free Tier + Controle de Cota + Fallback Local).

REGRA ARQUITETURAL:
- A IA NUNCA gera SQL livre. Ela recebe apenas nomes genéricos do catálogo + filiais do seller
  (ZERO dados reais de estoque/preço/cliente do Horus saem do servidor) e retorna um ReportSpec JSON validado.
- Cliques nas perguntas guiadas são processados 100% localmente pela aplicação (0 requisições à IA).
"""

from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

import httpx
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.horus_dynamic_report import HorusReportRun

logger = logging.getLogger("cronuz.horus_dynamic_reports")

BRT_TZ = timezone(timedelta(hours=-3))

# ── Configurações Globais da Gemini API (via .env) ───────────────────────────
def get_gemini_config() -> Dict[str, Any]:
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    model = (os.getenv("GEMINI_REPORT_MODEL") or "gemini-2.5-flash").strip()
    try:
        global_limit = max(1, int(os.getenv("GEMINI_GLOBAL_DAILY_LIMIT", "250")))
    except Exception:
        global_limit = 250
    try:
        seller_limit = max(1, int(os.getenv("GEMINI_SELLER_DAILY_LIMIT", "30")))
    except Exception:
        seller_limit = 30
    return {
        "api_key": api_key,
        "configured": bool(api_key),
        "model": model,
        "global_daily_limit": global_limit,
        "seller_daily_limit": seller_limit,
    }


# ── Definição do Catálogo Semântico V1 (estoque_produtos) ────────────────────
DATASET_ID_ESTOQUE = "estoque_produtos"

FIELD_CATALOG: Dict[str, Dict[str, Any]] = {
    "cod_item": {
        "key": "cod_item",
        "label": "Cód. Horus",
        "group": "Identificação",
        "type": "code",
        "align": "right",
        "filterable": True,
        "sortable": True,
        "default_visible": False,
        "modes": ["NONE", "ITEM"],
    },
    "isbn": {
        "key": "isbn",
        "label": "ISBN / EAN",
        "group": "Identificação",
        "type": "code",
        "align": "left",
        "filterable": True,
        "sortable": True,
        "default_visible": True,
        "modes": ["NONE", "ITEM"],
    },
    "titulo": {
        "key": "titulo",
        "label": "Título do Produto",
        "group": "Identificação",
        "type": "text",
        "align": "left",
        "filterable": True,
        "sortable": True,
        "default_visible": True,
        "modes": ["NONE", "ITEM"],
    },
    "editora": {
        "key": "editora",
        "label": "Editora / Selo",
        "group": "Classificação",
        "type": "text",
        "align": "left",
        "filterable": True,
        "sortable": True,
        "default_visible": True,
        "modes": ["NONE", "ITEM", "EDITORA"],
    },
    "assunto": {
        "key": "assunto",
        "label": "Assunto / Gênero",
        "group": "Classificação",
        "type": "text",
        "align": "left",
        "filterable": True,
        "sortable": True,
        "default_visible": False,
        "modes": ["NONE", "ITEM"],
    },
    "situacao": {
        "key": "situacao",
        "label": "Situação Horus",
        "group": "Classificação",
        "type": "text",
        "align": "center",
        "filterable": True,
        "sortable": True,
        "default_visible": False,
        "modes": ["NONE", "ITEM"],
    },
    "qtd_caixa": {
        "key": "qtd_caixa",
        "label": "Qtd/Caixa",
        "group": "Identificação",
        "type": "integer",
        "align": "right",
        "filterable": True,
        "sortable": True,
        "default_visible": False,
        "modes": ["NONE", "ITEM"],
    },
    "filial_nome": {
        "key": "filial_nome",
        "label": "Filial",
        "group": "Filial / Empresa",
        "type": "text",
        "align": "left",
        "filterable": False,
        "sortable": True,
        "default_visible": True,
        "modes": ["NONE", "FILIAL"],
    },
    "cod_empresa": {
        "key": "cod_empresa",
        "label": "Cód. Emp.",
        "group": "Filial / Empresa",
        "type": "code",
        "align": "right",
        "filterable": False,
        "sortable": True,
        "default_visible": False,
        "modes": ["NONE", "FILIAL"],
    },
    "cod_filial": {
        "key": "cod_filial",
        "label": "Cód. Fil.",
        "group": "Filial / Empresa",
        "type": "code",
        "align": "right",
        "filterable": False,
        "sortable": True,
        "default_visible": False,
        "modes": ["NONE", "FILIAL"],
    },
    "qtd_skus": {
        "key": "qtd_skus",
        "label": "Qtd. SKUs",
        "group": "Estoque",
        "type": "integer",
        "align": "right",
        "filterable": False,
        "sortable": True,
        "default_visible": False,
        "modes": ["EDITORA", "FILIAL"],
    },
    "saldo_disponivel": {
        "key": "saldo_disponivel",
        "label": "Saldo Disponível",
        "group": "Estoque",
        "type": "integer",
        "align": "right",
        "filterable": True,
        "sortable": True,
        "default_visible": True,
        "modes": ["NONE", "ITEM", "EDITORA", "FILIAL"],
    },
    "saldo_fisico": {
        "key": "saldo_fisico",
        "label": "Saldo Físico",
        "group": "Estoque",
        "type": "integer",
        "align": "right",
        "filterable": True,
        "sortable": True,
        "default_visible": False,
        "modes": ["NONE", "ITEM", "EDITORA", "FILIAL"],
    },
    "saldo_consignado_recebido": {
        "key": "saldo_consignado_recebido",
        "label": "Consig. Recebido (Ref.)",
        "group": "Estoque",
        "type": "integer",
        "align": "right",
        "filterable": True,
        "sortable": True,
        "default_visible": False,
        "modes": ["NONE", "ITEM", "EDITORA", "FILIAL"],
    },
    "saldo_consignado_enviado": {
        "key": "saldo_consignado_enviado",
        "label": "Consig. Enviado (Ref.)",
        "group": "Estoque",
        "type": "integer",
        "align": "right",
        "filterable": True,
        "sortable": True,
        "default_visible": False,
        "modes": ["NONE", "ITEM", "EDITORA", "FILIAL"],
    },
    "preco_capa": {
        "key": "preco_capa",
        "label": "Preço de Capa",
        "group": "Preços & Custos",
        "type": "currency",
        "align": "right",
        "filterable": True,
        "sortable": True,
        "default_visible": True,
        "modes": ["NONE", "ITEM", "EDITORA", "FILIAL"],
    },
    "custo_medio": {
        "key": "custo_medio",
        "label": "Custo Médio",
        "group": "Preços & Custos",
        "type": "currency",
        "align": "right",
        "filterable": True,
        "sortable": True,
        "default_visible": True,
        "modes": ["NONE", "ITEM", "EDITORA", "FILIAL"],
    },
    "valor_estoque_custo": {
        "key": "valor_estoque_custo",
        "label": "Valor Estoque (Custo)",
        "group": "Preços & Custos",
        "type": "currency",
        "align": "right",
        "filterable": True,
        "sortable": True,
        "default_visible": True,
        "modes": ["NONE", "ITEM", "EDITORA", "FILIAL"],
    },
    "valor_estoque_capa": {
        "key": "valor_estoque_capa",
        "label": "Valor Estoque (Capa)",
        "group": "Preços & Custos",
        "type": "currency",
        "align": "right",
        "filterable": True,
        "sortable": True,
        "default_visible": False,
        "modes": ["NONE", "ITEM", "EDITORA", "FILIAL"],
    },
    "margem_bruta_pct": {
        "key": "margem_bruta_pct",
        "label": "Margem Bruta %",
        "group": "Preços & Custos",
        "type": "percent",
        "align": "right",
        "filterable": True,
        "sortable": True,
        "default_visible": False,
        "modes": ["NONE", "ITEM", "EDITORA", "FILIAL"],
    },
}

GROUP_MODES: List[Dict[str, str]] = [
    {
        "id": "NONE",
        "label": "Analítico por Item e Filial",
        "description": "1 linha por produto em cada filial selecionada.",
    },
    {
        "id": "ITEM",
        "label": "Consolidado por Item (Soma Filiais)",
        "description": "Soma os saldos de todas as filiais selecionadas por produto.",
    },
    {
        "id": "EDITORA",
        "label": "Resumo por Editora",
        "description": "Agrupa SKUs, unidades em estoque e valorização por editora.",
    },
    {
        "id": "FILIAL",
        "label": "Resumo por Filial",
        "description": "Compara SKUs, unidades e valorização entre filiais.",
    },
]

FILTER_OPERATORS: List[Dict[str, Any]] = [
    {"id": "contains", "label": "Contém", "types": ["text", "code"]},
    {"id": "eq", "label": "Igual a (=)", "types": ["text", "code", "integer", "currency", "percent"]},
    {"id": "neq", "label": "Diferente de (!=)", "types": ["text", "code", "integer", "currency", "percent"]},
    {"id": "gt", "label": "Maior que (>)", "types": ["integer", "currency", "percent"]},
    {"id": "gte", "label": "Maior ou igual (>=)", "types": ["integer", "currency", "percent"]},
    {"id": "lt", "label": "Menor que (<)", "types": ["integer", "currency", "percent"]},
    {"id": "lte", "label": "Menor ou igual (<=)", "types": ["integer", "currency", "percent"]},
]

DEFAULT_COLUMNS_BY_GROUP: Dict[str, List[str]] = {
    "NONE": ["isbn", "titulo", "editora", "filial_nome", "saldo_disponivel", "preco_capa", "custo_medio", "valor_estoque_custo"],
    "ITEM": ["isbn", "titulo", "editora", "saldo_disponivel", "preco_capa", "custo_medio", "valor_estoque_custo"],
    "EDITORA": ["editora", "qtd_skus", "saldo_disponivel", "saldo_fisico", "valor_estoque_custo", "valor_estoque_capa", "margem_bruta_pct"],
    "FILIAL": ["filial_nome", "cod_empresa", "cod_filial", "qtd_skus", "saldo_disponivel", "saldo_fisico", "valor_estoque_custo", "valor_estoque_capa"],
}

SYSTEM_PRESETS: List[Dict[str, Any]] = [
    {
        "code": "estoque_capa_custo",
        "name": "Estoque Disponível com ISBN, Capa & Custo",
        "description": "Lista produtos com saldo disponível > 0 por filial, trazendo ISBN, título, editora, preço de capa, custo médio e valor total a custo.",
        "spec": {
            "dataset_id": DATASET_ID_ESTOQUE,
            "group_by": "NONE",
            "branch_ids": [],
            "columns": ["isbn", "titulo", "editora", "filial_nome", "saldo_disponivel", "preco_capa", "custo_medio", "valor_estoque_custo"],
            "filters": [{"field": "saldo_disponivel", "operator": "gt", "value": 0}],
            "sort_by": "saldo_disponivel",
            "sort_dir": "DESC",
            "limit": 100,
        },
    },
    {
        "code": "resumo_editoras",
        "name": "Valorização de Estoque por Editora",
        "description": "Agrupa o estoque positivo por editora com total de SKUs, unidades disponíveis, valor a custo, valor a preço de capa e margem estimada.",
        "spec": {
            "dataset_id": DATASET_ID_ESTOQUE,
            "group_by": "EDITORA",
            "branch_ids": [],
            "columns": ["editora", "qtd_skus", "saldo_disponivel", "valor_estoque_custo", "valor_estoque_capa", "margem_bruta_pct"],
            "filters": [{"field": "saldo_disponivel", "operator": "gt", "value": 0}],
            "sort_by": "valor_estoque_custo",
            "sort_dir": "DESC",
            "limit": 100,
        },
    },
    {
        "code": "comparativo_filiais",
        "name": "Comparativo de Estoque entre Filiais",
        "description": "Consolida SKUs ativos, saldo disponível, saldo físico e valorização a custo e a capa de cada filial configurada.",
        "spec": {
            "dataset_id": DATASET_ID_ESTOQUE,
            "group_by": "FILIAL",
            "branch_ids": [],
            "columns": ["filial_nome", "cod_empresa", "cod_filial", "qtd_skus", "saldo_disponivel", "saldo_fisico", "valor_estoque_custo", "valor_estoque_capa"],
            "filters": [{"field": "saldo_disponivel", "operator": "gt", "value": 0}],
            "sort_by": "valor_estoque_custo",
            "sort_dir": "DESC",
            "limit": 100,
        },
    },
    {
        "code": "consolidado_item",
        "name": "Estoque Consolidado por Produto (Soma Filiais)",
        "description": "Unifica o saldo de todas as filiais selecionadas em uma linha por ISBN, com preço de capa, custo médio e valor total.",
        "spec": {
            "dataset_id": DATASET_ID_ESTOQUE,
            "group_by": "ITEM",
            "branch_ids": [],
            "columns": ["isbn", "titulo", "editora", "saldo_disponivel", "saldo_fisico", "preco_capa", "custo_medio", "valor_estoque_custo"],
            "filters": [{"field": "saldo_disponivel", "operator": "gt", "value": 0}],
            "sort_by": "saldo_disponivel",
            "sort_dir": "DESC",
            "limit": 100,
        },
    },
    {
        "code": "itens_zerados",
        "name": "Itens Zerados no Estoque (= 0)",
        "description": "Identifica títulos cadastrados na filial sem saldo disponível no momento, úteis para conferência de catálogo e reposição.",
        "spec": {
            "dataset_id": DATASET_ID_ESTOQUE,
            "group_by": "NONE",
            "branch_ids": [],
            "columns": ["isbn", "titulo", "editora", "filial_nome", "saldo_disponivel", "preco_capa", "custo_medio"],
            "filters": [{"field": "saldo_disponivel", "operator": "lte", "value": 0}],
            "sort_by": "titulo",
            "sort_dir": "ASC",
            "limit": 100,
        },
    },
]


# ── Pydantic Models (ReportSpec Auditável) ───────────────────────────────────
class ReportFilter(BaseModel):
    field: str
    operator: Literal["contains", "eq", "neq", "gt", "gte", "lt", "lte"] = "contains"
    value: Any

    @field_validator("field")
    @classmethod
    def validate_field(cls, v: str) -> str:
        if v not in FIELD_CATALOG:
            raise ValueError(f"Campo de filtro inválido: '{v}'.")
        if not FIELD_CATALOG[v]["filterable"]:
            raise ValueError(f"O campo '{v}' não permite filtro direto.")
        return v


class ReportSpec(BaseModel):
    dataset_id: Literal["estoque_produtos"] = "estoque_produtos"
    group_by: Literal["NONE", "ITEM", "EDITORA", "FILIAL"] = "NONE"
    branch_ids: List[int] = Field(default_factory=list)  # [] = todas as filiais configuradas
    columns: List[str] = Field(default_factory=lambda: list(DEFAULT_COLUMNS_BY_GROUP["NONE"]))
    filters: List[ReportFilter] = Field(default_factory=list)
    sort_by: str = "saldo_disponivel"
    sort_dir: Literal["ASC", "DESC"] = "DESC"
    limit: int = Field(default=100, ge=10, le=200)

    def sanitize(self) -> "ReportSpec":
        """Garante que todas as colunas e sort_by pertencem ao modo de agrupamento atual."""
        allowed_for_mode = {
            k for k, meta in FIELD_CATALOG.items() if self.group_by in meta["modes"]
        }
        valid_cols: List[str] = []
        for c in self.columns:
            if c in allowed_for_mode and c not in valid_cols:
                valid_cols.append(c)
        if not valid_cols:
            valid_cols = list(DEFAULT_COLUMNS_BY_GROUP.get(self.group_by, DEFAULT_COLUMNS_BY_GROUP["NONE"]))

        # Garante coluna-chave no modo agrupado
        if self.group_by == "EDITORA" and "editora" not in valid_cols:
            valid_cols.insert(0, "editora")
        elif self.group_by == "FILIAL" and "filial_nome" not in valid_cols:
            valid_cols.insert(0, "filial_nome")

        sort_by = self.sort_by if self.sort_by in allowed_for_mode else valid_cols[0]

        clean_filters: List[ReportFilter] = []
        for f in self.filters:
            if f.field in FIELD_CATALOG and FIELD_CATALOG[f.field]["filterable"]:
                # Evita filtro textual vazio
                if FIELD_CATALOG[f.field]["type"] in ("text", "code") and (f.value is None or str(f.value).strip() == ""):
                    continue
                clean_filters.append(f)

        return ReportSpec(
            dataset_id=self.dataset_id,
            group_by=self.group_by,
            branch_ids=[int(b) for b in self.branch_ids if str(b).lstrip("-").isdigit()],
            columns=valid_cols,
            filters=clean_filters,
            sort_by=sort_by,
            sort_dir=self.sort_dir,
            limit=self.limit,
        )


# ── Controle de Cota Diária (Horário de Brasília UTC-3) ──────────────────────
def get_ai_quota_status(db: Session, company_id: int) -> Dict[str, Any]:
    cfg = get_gemini_config()
    now_brt = datetime.now(BRT_TZ)
    start_of_day_brt = now_brt.replace(hour=0, minute=0, second=0, microsecond=0)

    global_used = (
        db.query(func.count(HorusReportRun.id))
        .filter(
            HorusReportRun.run_type == "AI_PLAN",
            HorusReportRun.ai_provider == "GEMINI",
            HorusReportRun.status == "SUCCESS",
            HorusReportRun.created_at >= start_of_day_brt,
        )
        .scalar()
        or 0
    )

    seller_used = (
        db.query(func.count(HorusReportRun.id))
        .filter(
            HorusReportRun.company_id == company_id,
            HorusReportRun.run_type == "AI_PLAN",
            HorusReportRun.ai_provider == "GEMINI",
            HorusReportRun.status == "SUCCESS",
            HorusReportRun.created_at >= start_of_day_brt,
        )
        .scalar()
        or 0
    )

    global_limit = cfg["global_daily_limit"]
    seller_limit = cfg["seller_daily_limit"]

    global_pct = round((global_used / global_limit) * 100, 1) if global_limit else 100.0
    seller_pct = round((seller_used / seller_limit) * 100, 1) if seller_limit else 100.0
    eff_pct = max(global_pct, seller_pct)

    blocked = (not cfg["configured"]) or (global_used >= global_limit) or (seller_used >= seller_limit)
    warning_80 = (not blocked) and (eff_pct >= 80.0)

    reason = None
    if not cfg["configured"]:
        reason = "Chave GEMINI_API_KEY não configurada no servidor — operando no Modo Inteligente Local (sem custo)."
    elif global_used >= global_limit:
        reason = f"Cota diária global gratuita do Gemini atingida ({global_used}/{global_limit}) — renova às 00:00 (Brasília). Modo Guiado Local ativo."
    elif seller_used >= seller_limit:
        reason = f"Cota diária da empresa atingida ({seller_used}/{seller_limit}) — renova às 00:00 (Brasília). Modo Guiado Local ativo."
    elif warning_80:
        reason = f"Atenção: uso diário do Assistente Gemini em {eff_pct:.0f}% ({seller_used}/{seller_limit} na empresa). Quando atingir 100%, o Modo Guiado Local assume automaticamente."

    return {
        "gemini_configured": cfg["configured"],
        "model": cfg["model"],
        "global_used": int(global_used),
        "global_limit": int(global_limit),
        "seller_used": int(seller_used),
        "seller_limit": int(seller_limit),
        "usage_pct": eff_pct,
        "warning_80": warning_80,
        "blocked": blocked,
        "status_message": reason,
        "resets_at": "00:00 (Horário de Brasília)",
    }


# ── Normalização de Texto para Parser Local ──────────────────────────────────
def _norm_text(s: str) -> str:
    txt = unicodedata.normalize("NFKD", (s or "").lower())
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", txt).strip()


def _parse_local_report_intent(
    message: str,
    current_spec: ReportSpec,
    branches: List[Dict[str, Any]],
    answered_steps: List[str],
) -> Tuple[ReportSpec, List[str], str]:
    """
    Interpretador Semântico Local (0 tokens / 0 custo).
    Funciona como fallback automático quando a cota gratuita do Gemini acabar ou sem chave configurada,
    e também extrai intenções claras com alta precisão.
    """
    txt = _norm_text(message)
    spec = current_spec.model_copy(deep=True)
    steps = list(answered_steps)
    notes: List[str] = []

    # 1. Detectar agrupamento
    if any(k in txt for k in ("por editora", "resumo editora", "agrupar editora", "agrupado por editora", "editoras")):
        if any(k in txt for k in ("por editora", "resumo", "agrupar", "agrupado", "totais por editora", "total por editora")):
            spec.group_by = "EDITORA"
            spec.columns = list(DEFAULT_COLUMNS_BY_GROUP["EDITORA"])
            if "grouping" not in steps:
                steps.append("grouping")
            notes.append("agrupado por Editora")
    elif any(k in txt for k in ("por filial", "comparativo filial", "comparar filiais", "resumo filial", "agrupado por filial")):
        spec.group_by = "FILIAL"
        spec.columns = list(DEFAULT_COLUMNS_BY_GROUP["FILIAL"])
        if "grouping" not in steps:
            steps.append("grouping")
        notes.append("agrupado por Filial")
    elif any(k in txt for k in ("consolidado", "soma das filiais", "somar filiais", "unificado")):
        spec.group_by = "ITEM"
        spec.columns = list(DEFAULT_COLUMNS_BY_GROUP["ITEM"])
        if "grouping" not in steps:
            steps.append("grouping")
        notes.append("consolidado por Item")

    # 2. Detectar colunas mencionadas explicitamente
    explicit_cols: List[str] = []
    col_keywords = [
        ("cod_item", ("cod item", "codigo horus", "cod_item", "codigo do item")),
        ("isbn", ("isbn", "ean", "codigo de barras", "barras")),
        ("titulo", ("titulo", "nome do produto", "livro", "produtos", "itens", "descricao")),
        ("editora", ("editora", "selo")),
        ("assunto", ("assunto", "genero", "categoria")),
        ("situacao", ("situacao", "status")),
        ("qtd_caixa", ("caixa", "qtd caixa", "unidades por caixa")),
        ("filial_nome", ("filial", "loja", "empresa")),
        ("saldo_disponivel", ("saldo", "estoque", "disponivel", "quantidade")),
        ("saldo_fisico", ("fisico", "saldo fisico")),
        ("saldo_consignado_recebido", ("consignado recebido", "consig recebido")),
        ("saldo_consignado_enviado", ("consignado enviado", "consig enviado")),
        ("preco_capa", ("preco de capa", "preco capa", "capa", "valor de capa", "preco")),
        ("custo_medio", ("custo", "custo medio", "preco de custo")),
        ("valor_estoque_custo", ("valor estoque", "valor total", "valorizacao", "total custo")),
        ("valor_estoque_capa", ("valor capa", "total capa")),
        ("margem_bruta_pct", ("margem", "lucro", "markup")),
    ]
    for col_key, kws in col_keywords:
        if any(kw in txt for kw in kws):
            if col_key not in explicit_cols:
                explicit_cols.append(col_key)

    if len(explicit_cols) >= 2 and spec.group_by in ("NONE", "ITEM"):
        # Garante título se pediu ISBN ou estoque sem mencionar título
        if "isbn" in explicit_cols and "titulo" not in explicit_cols:
            explicit_cols.insert(explicit_cols.index("isbn") + 1, "titulo")
        if spec.group_by == "NONE" and "filial_nome" not in explicit_cols and len(branches) > 1:
            explicit_cols.append("filial_nome")
        spec.columns = explicit_cols
        notes.append(f"{len(explicit_cols)} colunas selecionadas")

    # 3. Detectar filiais mencionadas
    if any(k in txt for k in ("todas as filiais", "todas filiais", "todas as lojas", "todas lojas", "todas as empresas")):
        spec.branch_ids = []
        if "branches" not in steps:
            steps.append("branches")
        notes.append("todas as filiais")
    else:
        matched_branch_ids: List[int] = []
        for b in branches:
            b_name = _norm_text(b.get("nome") or "")
            fil_num = str(b.get("cod_filial") or "")
            if (b_name and len(b_name) >= 3 and b_name in txt) or (
                fil_num
                and re.search(rf"\bfilial\s*0*{re.escape(fil_num)}\b", txt)
            ):
                matched_branch_ids.append(int(b["id"]))
        if matched_branch_ids:
            spec.branch_ids = matched_branch_ids
            if "branches" not in steps:
                steps.append("branches")
            notes.append(f"{len(matched_branch_ids)} filial(is) identificada(s)")

    # 4. Detectar filtro de saldo
    if any(k in txt for k in ("zerado", "zerados", "sem estoque", "saldo 0", "saldo igual a 0", "estoque 0")):
        spec.filters = [f for f in spec.filters if f.field != "saldo_disponivel"]
        spec.filters.append(ReportFilter(field="saldo_disponivel", operator="lte", value=0))
        if "stock_scope" not in steps:
            steps.append("stock_scope")
        notes.append("apenas itens zerados")
    elif any(k in txt for k in ("saldo > 0", "saldo maior que 0", "com estoque", "com saldo", "em estoque", "positivo", "positivos")):
        spec.filters = [f for f in spec.filters if f.field != "saldo_disponivel"]
        spec.filters.append(ReportFilter(field="saldo_disponivel", operator="gt", value=0))
        if "stock_scope" not in steps:
            steps.append("stock_scope")
        notes.append("somente itens com saldo > 0")
    elif any(k in txt for k in ("todos os itens", "incluir zerados", "com e sem saldo")):
        spec.filters = [f for f in spec.filters if f.field != "saldo_disponivel"]
        if "stock_scope" not in steps:
            steps.append("stock_scope")
        notes.append("todos os itens (inclui zerados)")

    # 5. Detectar filtro de editora explícito ("editora X" ou "da editora X")
    m_ed = re.search(r"(?:da\s+|de\s+)?editora\s+([a-z0-9\s&\-\.]{2,40})", txt)
    if m_ed:
        raw_ed = m_ed.group(1).strip()
        # Corta preposições/conectores comuns ao final
        raw_ed = re.split(r"\b(?:com|da filial|na filial|filial|onde|que|saldo|preco|custo|ordenado|agrupado)\b", raw_ed)[0].strip()
        if raw_ed and raw_ed not in ("s", "todas", "especifica", "qualquer"):
            spec.filters = [f for f in spec.filters if f.field != "editora"]
            spec.filters.append(ReportFilter(field="editora", operator="contains", value=raw_ed.upper()))
            if "publisher_scope" not in steps:
                steps.append("publisher_scope")
            notes.append(f"editora contendo '{raw_ed.upper()}'")

    # 6. Detectar filtro numérico de preço de capa ("capa acima de 50" / "capa > 50")
    m_price = re.search(r"(?:capa|preco)\s*(?:acima de|maior que|>=|>)\s*(?:r\$\s*)?(\d+(?:[.,]\d+)?)", txt)
    if m_price:
        val = float(m_price.group(1).replace(",", "."))
        spec.filters = [f for f in spec.filters if f.field != "preco_capa"]
        spec.filters.append(ReportFilter(field="preco_capa", operator="gte", value=val))
        notes.append(f"preço de capa >= R$ {val:.2f}")

    spec = spec.sanitize()
    summary = (
        f"Entendi seu pedido e já pré-configurei o relatório ({', '.join(notes)})."
        if notes
        else "Preparei a estrutura base do relatório de Estoque & Produtos do Horus."
    )
    return spec, steps, summary


# ── Motor de Perguntas Guiadas (100% Local — 0 Tokens) ───────────────────────
def build_next_guided_question(
    spec: ReportSpec,
    branches: List[Dict[str, Any]],
    answered_steps: List[str],
) -> Tuple[Optional[Dict[str, Any]], bool]:
    """
    Avalia o que ainda está em aberto no ReportSpec e retorna a próxima pergunta guiada
    com opções clicáveis. Quando tudo essencial estiver confirmado, retorna (None, True).
    """
    # Pergunta 1: Filiais (se o seller tiver mais de 1 filial configurada)
    if len(branches) > 1 and "branches" not in answered_steps:
        options = [
            {
                "id": "branches:ALL",
                "label": f"Todas as filiais ({len(branches)})",
                "badge": "Consolidado / Multi",
                "step": "branches",
                "value": "ALL",
            }
        ]
        for b in branches[:8]:
            loc_txt = f" • Local {','.join(str(x) for x in b.get('locais') or [])}" if b.get("locais") else ""
            options.append(
                {
                    "id": f"branches:{b['id']}",
                    "label": b["nome"],
                    "badge": f"Emp {b['cod_empresa']} • Fil {b['cod_filial']}{loc_txt}",
                    "step": "branches",
                    "value": [int(b["id"])],
                }
            )
        return (
            {
                "step": "branches",
                "question": "Você quer ver o estoque de todas as filiais ou de uma filial específica?",
                "helper": "Você também pode selecionar múltiplas filiais livremente na aba Colunas & Filtros (Alt+2).",
                "options": options,
            },
            False,
        )

    # Pergunta 2: Escopo de Saldo
    if "stock_scope" not in answered_steps:
        return (
            {
                "step": "stock_scope",
                "question": "Em relação ao saldo em estoque, quais produtos você deseja listar?",
                "helper": "Filtrar por saldo > 0 deixa a consulta mais rápida e focada no acervo disponível.",
                "options": [
                    {
                        "id": "stock_scope:POSITIVE",
                        "label": "Somente itens com saldo > 0",
                        "badge": "Recomendado",
                        "step": "stock_scope",
                        "value": "POSITIVE",
                    },
                    {
                        "id": "stock_scope:ALL",
                        "label": "Todos os itens (inclui zerados)",
                        "badge": "Catálogo completo",
                        "step": "stock_scope",
                        "value": "ALL",
                    },
                    {
                        "id": "stock_scope:ZERO",
                        "label": "Apenas itens zerados (saldo <= 0)",
                        "badge": "Ruptura / Zerados",
                        "step": "stock_scope",
                        "value": "ZERO",
                    },
                ],
            },
            False,
        )

    # Pergunta 3: Nível de visualização / agrupamento
    if "grouping" not in answered_steps:
        opts = [
            {
                "id": "grouping:NONE",
                "label": "Analítico por Item e Filial",
                "badge": "ISBN a ISBN",
                "step": "grouping",
                "value": "NONE",
            },
            {
                "id": "grouping:EDITORA",
                "label": "Resumo agrupado por Editora",
                "badge": "Totais / Valorização",
                "step": "grouping",
                "value": "EDITORA",
            },
        ]
        if len(branches) > 1 and (not spec.branch_ids or len(spec.branch_ids) > 1):
            opts.insert(
                1,
                {
                    "id": "grouping:ITEM",
                    "label": "Consolidado por Item (soma filiais)",
                    "badge": "1 linha por ISBN",
                    "step": "grouping",
                    "value": "ITEM",
                },
            )
            opts.append(
                {
                    "id": "grouping:FILIAL",
                    "label": "Comparativo por Filial",
                    "badge": "Visão Gerencial",
                    "step": "grouping",
                    "value": "FILIAL",
                }
            )
        return (
            {
                "step": "grouping",
                "question": "Como você prefere visualizar os resultados na planilha?",
                "helper": "Você pode alternar o agrupamento e escolher qualquer coluna extra a qualquer momento.",
                "options": opts,
            },
            False,
        )

    # Pergunta 4: Filtro de Editora
    has_editora_filter = any(f.field == "editora" for f in spec.filters)
    if "publisher_scope" not in answered_steps and not has_editora_filter and spec.group_by != "FILIAL":
        return (
            {
                "step": "publisher_scope",
                "question": "Deseja trazer todas as editoras ou filtrar por alguma editora específica?",
                "helper": "Para filtrar uma editora específica, digite o nome abaixo (ex.: 'Editora Record') ou clique em Todas.",
                "allow_text_input": True,
                "text_placeholder": "Digite o nome da editora (ex.: Companhia das Letras)...",
                "options": [
                    {
                        "id": "publisher_scope:ALL",
                        "label": "Todas as editoras",
                        "badge": "Sem filtro",
                        "step": "publisher_scope",
                        "value": "ALL",
                    },
                ],
            },
            False,
        )

    return None, True


def apply_quick_answer(
    spec: ReportSpec,
    answered_steps: List[str],
    step: str,
    value: Any,
) -> Tuple[ReportSpec, List[str], str]:
    """
    Aplica a resposta clicada pelo usuário no assistente guiado — 100% local (0 tokens Gemini).
    """
    new_spec = spec.model_copy(deep=True)
    steps = list(answered_steps)
    if step not in steps:
        steps.append(step)

    ack = "Configuração aplicada."

    if step == "branches":
        if value == "ALL" or not value:
            new_spec.branch_ids = []
            ack = "Ótimo! Vou considerar todas as filiais configuradas."
        elif isinstance(value, list):
            new_spec.branch_ids = [int(x) for x in value]
            ack = "Filial selecionada com sucesso."
        else:
            new_spec.branch_ids = [int(value)]
            ack = "Filial selecionada com sucesso."

    elif step == "stock_scope":
        new_spec.filters = [f for f in new_spec.filters if f.field != "saldo_disponivel"]
        if value == "POSITIVE":
            new_spec.filters.append(ReportFilter(field="saldo_disponivel", operator="gt", value=0))
            ack = "Filtro aplicado: somente itens com saldo disponível > 0."
        elif value == "ZERO":
            new_spec.filters.append(ReportFilter(field="saldo_disponivel", operator="lte", value=0))
            ack = "Filtro aplicado: apenas itens com saldo zerado (<= 0)."
        else:
            ack = "Perfeito! Vou incluir todos os itens (com e sem saldo)."

    elif step == "grouping":
        if value in ("NONE", "ITEM", "EDITORA", "FILIAL"):
            new_spec.group_by = value
            # Preserva colunas compatíveis ou carrega padrão do modo
            allowed = {k for k, m in FIELD_CATALOG.items() if value in m["modes"]}
            kept = [c for c in new_spec.columns if c in allowed]
            if value in ("EDITORA", "FILIAL"):
                new_spec.columns = list(DEFAULT_COLUMNS_BY_GROUP[value])
            elif len(kept) < 3:
                new_spec.columns = list(DEFAULT_COLUMNS_BY_GROUP[value])
            else:
                new_spec.columns = kept
            mode_lbl = next((m["label"] for m in GROUP_MODES if m["id"] == value), value)
            ack = f"Modo de visualização definido: {mode_lbl}."

    elif step == "publisher_scope":
        if value == "ALL" or not str(value or "").strip():
            new_spec.filters = [f for f in new_spec.filters if f.field != "editora"]
            ack = "Certo! Considerando todas as editoras."
        else:
            ed_val = str(value).strip().upper()
            new_spec.filters = [f for f in new_spec.filters if f.field != "editora"]
            new_spec.filters.append(ReportFilter(field="editora", operator="contains", value=ed_val))
            ack = f"Filtro de editora aplicado: contendo '{ed_val}'."

    return new_spec.sanitize(), steps, ack


# ── Chamada Estruturada à Gemini API (Free Tier / Global Key) ────────────────
async def call_gemini_report_planner(
    message: str,
    current_spec: ReportSpec,
    branches: List[Dict[str, Any]],
    answered_steps: List[str],
) -> Tuple[Optional[Dict[str, Any]], int, int, Optional[str]]:
    """
    Chama a Gemini API enviando APENAS o catálogo semântico genérico + nomes de filiais + frase do usuário.
    ZERO dados reais do Horus ERP são enviados.
    Retorna: (parsed_json, tokens_in, tokens_out, error_message)
    """
    cfg = get_gemini_config()
    if not cfg["configured"]:
        return None, 0, 0, "GEMINI_API_KEY não configurada"

    compact_fields = [
        {"key": k, "label": m["label"], "type": m["type"], "modes": m["modes"]}
        for k, m in FIELD_CATALOG.items()
    ]
    compact_branches = [
        {"id": b["id"], "nome": b["nome"], "cod_empresa": b["cod_empresa"], "cod_filial": b["cod_filial"]}
        for b in branches
    ]

    system_instruction = (
        "Você é o assistente planejador de relatórios do Cronuz B2B para o ERP Horus (Domínio V1: estoque_produtos). "
        "NUNCA escreva SQL. Retorne EXCLUSIVAMENTE um JSON válido conforme o formato abaixo.\n"
        "Regras:\n"
        "1. Use apenas chaves de colunas presentes em valid_fields e compatíveis com group_by.\n"
        "2. branch_ids deve conter IDs inteiros da lista available_branches, ou [] para todas as filiais.\n"
        "3. Se o usuário NÃO especificou qual filial (e houver mais de 1 filial), NÃO marque 'branches' em detected_steps.\n"
        "4. Se o usuário NÃO especificou se quer apenas saldo > 0 ou todos, NÃO marque 'stock_scope' em detected_steps.\n"
        "5. Se o usuário pediu explicitamente 'agrupar por editora' ou 'por filial' ou 'consolidado', defina group_by e marque 'grouping' em detected_steps.\n"
        "6. Se o usuário mencionou uma editora específica, adicione filtro {field:'editora', operator:'contains', value:'NOME'} e marque 'publisher_scope'.\n"
        "7. Seja objetivo e amigável em assistant_reply (pt-BR, 1 a 2 frases).\n"
        "Formato JSON obrigatório:\n"
        "{\n"
        '  "group_by": "NONE" | "ITEM" | "EDITORA" | "FILIAL",\n'
        '  "branch_ids": [int],\n'
        '  "columns": [string],\n'
        '  "filters": [{"field": string, "operator": "contains"|"eq"|"neq"|"gt"|"gte"|"lt"|"lte", "value": any}],\n'
        '  "sort_by": string,\n'
        '  "sort_dir": "ASC" | "DESC",\n'
        '  "detected_steps": ["branches"|"stock_scope"|"grouping"|"publisher_scope"],\n'
        '  "assistant_reply": string\n'
        "}"
    )

    user_payload = {
        "user_message": message,
        "current_spec": current_spec.model_dump(),
        "already_answered_steps": answered_steps,
        "available_branches": compact_branches,
        "valid_fields": compact_fields,
    }

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{cfg['model']}:generateContent"
    body = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(user_payload, ensure_ascii=False)}]}],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 900,
            "responseMimeType": "application/json",
        },
    }

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, params={"key": cfg["api_key"]}, json=body)
            if resp.status_code == 429:
                return None, 0, 0, "Limite de requisições do plano gratuito da Gemini API (HTTP 429) atingido momentaneamente."
            if resp.status_code != 200:
                err_txt = resp.text[:240]
                return None, 0, 0, f"Gemini API retornou HTTP {resp.status_code}: {err_txt}"

            data = resp.json()
            usage = data.get("usageMetadata") or {}
            tokens_in = int(usage.get("promptTokenCount") or 0)
            tokens_out = int(usage.get("candidatesTokenCount") or 0)

            candidates = data.get("candidates") or []
            if not candidates:
                return None, tokens_in, tokens_out, "Gemini API não retornou resposta estruturada."

            parts = (candidates[0].get("content") or {}).get("parts") or []
            raw_text = "".join(str(p.get("text") or "") for p in parts).strip()
            # Limpa eventuais cercas markdown
            if raw_text.startswith("```"):
                raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.DOTALL).strip()
            parsed = json.loads(raw_text)
            if not isinstance(parsed, dict):
                return None, tokens_in, tokens_out, "Resposta JSON da IA em formato inesperado."
            return parsed, tokens_in, tokens_out, None
    except httpx.TimeoutException:
        return None, 0, 0, "Timeout ao consultar Gemini API (20s)."
    except Exception as exc:
        logger.warning("[HorusDynamicReports] Erro ao chamar Gemini API: %s", exc)
        return None, 0, 0, f"Falha na comunicação com Gemini API: {exc}"
