"""
horus_dynamic_reports.py
------------------------
API do Módulo "Relatórios Dinâmicos Horus Direct + Copiloto IA (Gemini API)" — V3 Multi-Domínio:
  - Estoque, Preços & Custos Multi-Filial
  - Vendas Faturadas (Parâmetros Fiscais, Financeiro, Local de Estoque, Produto, Editora, Cliente, Filial)
  - Notas Fiscais (Emitidas & Recebidas com Drill-Down de Itens e Financeiro)
  - Fornecedores Cadastrados (CNPJ, Grupos, Prazos, Editoras)
  - Clientes & CNPJs (+ CNPJs das Filiais)
  - Contas a Receber (Clientes, Forma de Recebimento & Origem)
  - Contas a Pagar (Fornecedores, 4 Vínculos de Despesas & Origem)
  - Fluxo de Caixa (A Receber × A Pagar, Recebido × Pago, Projeção / Venda / Compra / Manual + Gráfico)

Características Arquiteturais:
- 100% isolado das rotas DBM (/dbm/*, /proposals/desk) e Análise de Itens (/horus-direct/analise-itens).
- Habilitado no Painel Master por seller com Horus SQL ativo (`horus_sql_feature_relatorios_dinamicos`).
- Compilador T-SQL determinístico READ-ONLY (`SELECT` + `WITH (NOLOCK)` + parâmetros `%s`),
  respeitando `/logistics/branches`, `horus_legacy_pagination` e `sales_cfops`.
- Exportação Streaming sem limite de 50k: Excel `.xlsx` até 300.000 linhas (cursor `fetchmany(2000)`
  + arquivo temporário) e CSV padrão Excel Brasil integral sem limite.
- Transparência por Perfil (Regra 12): Seller vê interface limpa (sem códigos técnicos de filial nem
  mensagens de `GEMINI_API_KEY`); Master vê diagnóstico técnico completo e SQL compilado.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import shutil
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.core.dependencies import get_current_user
from app.core.user_scope import (
    assert_report_topic_allowed,
    filter_branches_for_user,
    get_user_allowed_report_topics,
    resolve_target_branches_for_user,
)
from app.core.horus_report_compilers import (
    MAX_EXPORT_XLSX_ROWS,
    _sql_identificador_entrada_expr,
    _sql_identificador_saida_expr,
    _sql_operacao_entrada_expr,
    _sql_operacao_saida_expr,
    compile_report_sql,
    serialize_report_row,
)
from app.core.horus_semantic_catalog import (
    DATASETS,
    FILTER_OPERATORS,
    ReportFilter,
    ReportSpec,
    _parse_local_report_intent,
    apply_quick_answer,
    build_next_guided_question,
    call_gemini_report_planner,
    get_ai_quota_status,
    get_dataset_meta,
    get_gemini_config,
    get_system_presets,
    make_default_spec_for_dataset,
)
from app.db.session import SessionLocal, get_db
from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError
from app.models.company_settings import CompanySettings
from app.models.horus_dynamic_report import HorusReportRun, HorusReportTemplate
from app.models.seller_branch import SellerBranch

logger = logging.getLogger("cronuz.horus_dynamic_reports")

router = APIRouter(prefix="/horus-direct/reports", tags=["horus-dynamic-reports"])

BRT_TZ = timezone(timedelta(hours=-3))
EXPORT_FETCH_CHUNK = 2000
EXPORT_JOBS_ROOT = os.path.join(tempfile.gettempdir(), "cronuz_horus_report_exports")
EXPORT_JOB_TTL_SECONDS = 1800  # 30 minutos


def _safe_unlink(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.unlink(path)
    except Exception:
        pass


def _build_friendly_horus_error(
    exc: Any,
    context: Literal["consulta", "exportacao_xlsx", "exportacao_csv"] = "consulta",
    is_master: bool = False,
) -> Dict[str, Any]:
    """
    Regra 19 (AGENTS.md): Traduz qualquer falha técnica em uma mensagem clara
    a nível de usuário, explicando possíveis causas e passos práticos de ajuste.
    """
    raw = str(exc or "").strip()
    low = raw.lower()

    if context == "exportacao_xlsx":
        title = "Não foi possível concluir a exportação da planilha Excel (.xlsx)"
    elif context == "exportacao_csv":
        title = "Não foi possível concluir a exportação da planilha CSV"
    else:
        title = "Não foi possível gerar o relatório no momento"

    if isinstance(exc, HorusSQLConfigError) or "configuração horus sql" in low or "horus sql direct" in low:
        guide = {
            "title": "Integração Horus Direct não configurada ou incompleta",
            "message": "Os dados de acesso ao servidor do Horus ERP precisam ser revisados antes de executar o relatório.",
            "possible_causes": [
                "O acesso Horus SQL Direct está desativado ou faltam credenciais (servidor, porta, banco ou usuário).",
            ],
            "suggested_actions": [
                "Verifique em Configurações / Painel Master se o Horus Direct está ativo e com teste de conexão aprovado.",
                "Se você não tem acesso às configurações, acione o administrador do sistema.",
            ],
        }
    elif any(k in low for k in ("timeout", "timed out", "expired", "tempo limite", "deadlock")):
        guide = {
            "title": title,
            "message": "A consulta demorou mais do que o tempo limite permitido pelo servidor do Horus.",
            "possible_causes": [
                "Volume muito grande de registros sem filtro (ex.: estoque total com itens zerados ou período muito longo).",
                "O servidor do Horus ERP está com alta carga de acessos simultâneos neste instante.",
                "Oscilação temporária de rede entre o Cronuz e o servidor do Horus.",
            ],
            "suggested_actions": [
                "Aplique filtros para reduzir o volume (ex.: Saldo > 0, uma filial específica, uma editora ou um período menor).",
                "Para planilhas com mais de 100.000 linhas, utilize 'CSV Rápido (Excel Brasil)' — gera até 10× mais rápido e abre direto no Excel.",
                "Aguarde alguns segundos e clique em Tentar Novamente.",
            ],
        }
    elif any(k in low for k in ("connection", "refused", "unreachable", "reset", "broken pipe", "login failed", "socket", "econn", "eof")):
        guide = {
            "title": "Conexão com o servidor do Horus indisponível no momento",
            "message": "Não conseguimos manter comunicação estável com o banco de dados do Horus ERP.",
            "possible_causes": [
                "Instabilidade momentânea na internet ou no link do servidor onde o Horus está hospedado.",
                "O servidor do Horus ERP pode estar em manutenção ou reiniciando.",
                "A senha/usuário de leitura do Horus foi alterada recentemente.",
            ],
            "suggested_actions": [
                "Aguarde cerca de 30 segundos e tente novamente.",
                "Se o problema persistir por mais de 5 minutos, verifique se o Horus ERP está operando normalmente e avise o suporte.",
            ],
        }
    elif any(k in low for k in ("memory", "oom", "no space", "disk")):
        guide = {
            "title": "Volume de dados excedeu a capacidade da planilha Excel (.xlsx)",
            "message": "A quantidade de linhas/colunas selecionada gerou um arquivo muito grande para o formato .xlsx.",
            "possible_causes": [
                "O relatório possui centenas de milhares de registros sem filtros restritivos.",
            ],
            "suggested_actions": [
                "Utilize a opção 'CSV Rápido (Excel Brasil)' — ela usa baixíssima memória e suporta volumes ilimitados.",
                "Ou filtre por Filial, Editora, Gênero ou Saldo > 0 antes de exportar em Excel (.xlsx).",
            ],
        }
    else:
        guide = {
            "title": title,
            "message": "Ocorreu uma instabilidade ao processar os dados solicitados no Horus Direct.",
            "possible_causes": [
                "Algum filtro digitado pode estar fora do formato esperado (ex.: data inválida ou texto em campo numérico).",
                "Oscilação momentânea na consulta ao banco do Horus ou alto volume de linhas.",
                "A filial selecionada pode estar com código desatualizado em Logística Horus → Filiais.",
            ],
            "suggested_actions": [
                "Revise os filtros ativos e o período selecionado na aba 'Colunas & Filtros (Alt+2)'.",
                "Se estiver exportando um volume muito alto (ex.: > 100.000 linhas), prefira 'CSV Rápido (Excel Brasil)'.",
                "Tente executar novamente; caso persista, informe o suporte com o horário da tentativa.",
            ],
        }

    if is_master and raw:
        guide["technical_detail"] = raw[:600]
    return guide


def _format_friendly_error_text(guide: Dict[str, Any]) -> str:
    causes = " • ".join(guide.get("possible_causes") or [])
    actions = " • ".join(guide.get("suggested_actions") or [])
    parts = [guide.get("message") or guide.get("title") or "Erro ao processar solicitação."]
    if causes:
        parts.append(f"Possíveis causas: {causes}")
    if actions:
        parts.append(f"Como ajustar: {actions}")
    return " ".join(parts)


def _export_job_dir(job_id: str) -> str:
    safe_id = "".join(ch for ch in str(job_id or "") if ch.isalnum())
    return os.path.join(EXPORT_JOBS_ROOT, safe_id)


def _write_export_job_status(job_id: str, data: Dict[str, Any]) -> None:
    jdir = _export_job_dir(job_id)
    os.makedirs(jdir, exist_ok=True)
    status_path = os.path.join(jdir, "status.json")
    tmp_path = os.path.join(jdir, f"status.{os.getpid()}.{threading.get_ident()}.tmp")
    data["updated_at_ts"] = time.time()
    if data.get("started_at_ts"):
        data["elapsed_seconds"] = round(max(0.0, data["updated_at_ts"] - float(data["started_at_ts"])), 1)
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp_path, status_path)


def _read_export_job_status(job_id: str) -> Optional[Dict[str, Any]]:
    status_path = os.path.join(_export_job_dir(job_id), "status.json")
    if not os.path.exists(status_path):
        return None
    try:
        with open(status_path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def _is_export_job_cancelled(job_id: str) -> bool:
    return os.path.exists(os.path.join(_export_job_dir(job_id), "cancel.flag"))


def _cleanup_expired_export_jobs() -> None:
    try:
        if not os.path.isdir(EXPORT_JOBS_ROOT):
            return
        now = time.time()
        for entry in os.listdir(EXPORT_JOBS_ROOT):
            full = os.path.join(EXPORT_JOBS_ROOT, entry)
            try:
                if os.path.isdir(full) and (now - os.path.getmtime(full)) > EXPORT_JOB_TTL_SECONDS:
                    shutil.rmtree(full, ignore_errors=True)
            except Exception:
                pass
    except Exception:
        pass


def _sanitize_quota_for_role(quota: Dict[str, Any], is_master: bool) -> Optional[Dict[str, Any]]:
    return quota if is_master else None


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


def _load_seller_branches(
    db: Session,
    company_id: int,
    settings: CompanySettings,
    is_master: bool = False,
    current_user: Any = None,
) -> List[Dict[str, Any]]:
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
        locais = _extract_branch_locais(b)
        loc_label = f" • Local {', '.join(str(x) for x in locais)}" if locais else ""
        nome_clean = (b.nome or f"Filial {fil}").strip()
        tech_label = f"{nome_clean} (Emp {emp} • Fil {fil}{loc_label})"
        branches.append(
            {
                "id": int(b.id),
                "nome": nome_clean,
                "cnpj": b.cnpj or "",
                "cod_empresa": emp,
                "cod_filial": fil,
                "locais": locais,
                # Para Seller, mostra apenas o nome amigável da filial (sem parte técnica)
                "label": tech_label if is_master else nome_clean,
                "technical_label": tech_label,
            }
        )

    if not branches and not had_company_rows:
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
        nome_clean = "Filial Principal"
        tech_label = f"Filial Principal (Emp {emp} • Fil {fil}{loc_label})"
        branches.append(
            {
                "id": 0,
                "nome": nome_clean,
                "cnpj": "",
                "cod_empresa": emp,
                "cod_filial": fil,
                "locais": locais,
                "label": tech_label if is_master else nome_clean,
                "technical_label": tech_label,
            }
        )
    return branches


def _build_kpi_cards(dataset_id: str, summary_row: Dict[str, Any]) -> List[Dict[str, Any]]:
    ds = get_dataset_meta(dataset_id)
    raw = {
        "total_rows": int(summary_row.get("total_rows") or 0),
        "total_skus": int(round(float(summary_row.get("total_skus") or 0))),
        "metric_1": int(round(float(summary_row.get("metric_1") or 0))),
        "metric_1_money": round(float(summary_row.get("metric_1") or 0.0), 2),
        "metric_2": int(round(float(summary_row.get("metric_2") or 0))),
        "metric_2_pct": round(float(summary_row.get("metric_2") or 0.0), 2),
        "metric_2_money": round(float(summary_row.get("metric_2") or 0.0), 2),
        "metric_3": round(float(summary_row.get("metric_3") or 0.0), 2),
        "metric_4": round(float(summary_row.get("metric_4") or 0.0), 2),
        "saldo_previsto": round(float(summary_row.get("saldo_previsto") or 0.0), 2),
        "saldo_realizado": round(float(summary_row.get("saldo_realizado") or 0.0), 2),
        "saldo_geral": round(float(summary_row.get("saldo_geral") or 0.0), 2),
        "qtd_devolvida": int(round(float(summary_row.get("qtd_devolvida") or 0))),
        "valor_devolvido": round(float(summary_row.get("valor_devolvido") or 0.0), 2),
        "venda_liquida_real": round(float(summary_row.get("venda_liquida_real") or 0.0), 2),
    }
    cards: List[Dict[str, Any]] = []
    for title, val_key, val_type, sub_label, sub_key in ds["kpi_labels"]:
        sub_val = raw.get(sub_key) if sub_key else None
        if sub_key == "metric_2_pct":
            sub_type = "percent"
        elif sub_key in ("metric_2_money", "metric_4", "saldo_geral", "valor_devolvido"):
            sub_type = "currency"
        else:
            sub_type = "integer"
        cards.append(
            {
                "title": title,
                "value": raw.get(val_key, 0),
                "type": val_type,
                "sub_label": sub_label,
                "sub_value": sub_val,
                "sub_type": sub_type if sub_key else None,
            }
        )
    return cards


# ── Schemas de Request ───────────────────────────────────────────────────────
class QuickAnswerPayload(BaseModel):
    step: Literal[
        "branches",
        "stock_scope",
        "grouping",
        "publisher_scope",
        "genre_scope",
        "sorting",
        "date_range",
        "fiscal_scope",
        "invoice_direction",
        "invoice_operation",
        "invoice_search",
        "client_scope",
        "fin_status",
        "cashflow_origin",
        "entity_filter",
    ]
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


class ExportJobCreateRequest(BaseModel):
    spec: ReportSpec
    format: Literal["xlsx", "csv"] = "xlsx"
    template_id: Optional[int] = None
    estimated_total_rows: Optional[int] = Field(default=None, ge=0)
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

    branches = _load_seller_branches(db, cid, settings, is_master=is_master, current_user=current_user)
    allowed_topics = get_user_allowed_report_topics(current_user)
    quota_status = get_ai_quota_status(db, cid)

    saved_rows = (
        db.query(HorusReportTemplate)
        .filter(HorusReportTemplate.company_id == cid)
        .order_by(HorusReportTemplate.updated_at.desc(), HorusReportTemplate.id.desc())
        .all()
    )
    if allowed_topics is not None:
        saved_rows = [t for t in saved_rows if t.dataset_id in allowed_topics]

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

    full_dataset_order = [
        "estoque_produtos",
        "vendas_faturamento",
        "notas_fiscais",
        "fornecedores_cadastro",
        "clientes_cnpj",
        "financeiro_receber",
        "financeiro_pagar",
        "fluxo_caixa",
    ]
    effective_dataset_order = (
        [d for d in full_dataset_order if d in allowed_topics]
        if allowed_topics is not None
        else full_dataset_order
    )

    datasets_payload: Dict[str, Any] = {}
    for ds_id in effective_dataset_order:
        ds = DATASETS.get(ds_id)
        if not ds:
            continue
        datasets_payload[ds_id] = {
            "id": ds["id"],
            "label": ds["label"],
            "short_label": ds["short_label"],
            "description": ds["description"],
            "requires_date_range": ds["requires_date_range"],
            "supports_date_range": ds["supports_date_range"],
            "supports_branches": ds["supports_branches"],
            "supports_drilldown": bool(ds.get("supports_drilldown", False)),
            "supports_chart": bool(ds.get("supports_chart", False)),
            "default_group_by": ds["default_group_by"],
            "default_spec": make_default_spec_for_dataset(ds_id).model_dump(),
            "fields": list(ds["fields"].values()),
            "group_modes": ds["group_modes"],
            "default_columns_by_group": ds["default_columns_by_group"],
        }

    all_presets = get_system_presets()
    filtered_presets = (
        [p for p in all_presets if p.get("dataset_id") in allowed_topics]
        if allowed_topics is not None
        else all_presets
    )

    return {
        "company_id": cid,
        "is_master": is_master,
        "horus_sql_enabled": bool(settings.horus_sql_enabled),
        "horus_legacy_pagination": bool(getattr(settings, "horus_legacy_pagination", False)),
        "branches": [
            {
                "id": b["id"],
                "nome": b["nome"],
                "cnpj": b["cnpj"],
                "label": b["label"],
                **({"cod_empresa": b["cod_empresa"], "cod_filial": b["cod_filial"], "locais": b["locais"]} if is_master else {}),
            }
            for b in branches
        ],
        "catalog": {
            "datasets": datasets_payload,
            "dataset_order": effective_dataset_order,
            "operators": FILTER_OPERATORS,
            "system_presets": filtered_presets,
        },
        "templates": templates,
        "quota": _sanitize_quota_for_role(quota_status, is_master),
        "roadmap_note": "Domínios ativos: Estoque, Vendas (Parâmetros Fiscais + Local de Estoque), Notas Fiscais (Emitidas & Recebidas com Itens), Fornecedores, Clientes/CNPJs, Contas a Receber, Contas a Pagar (4 Classificações de Despesas) e Fluxo de Caixa (com Gráfico).",
    }


@router.post("/assistant")
async def assistant_plan_report(
    payload: AssistantRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    user_id, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, payload.company_id)
    settings = _assert_feature_access(db, cid, is_master)
    branches = _load_seller_branches(db, cid, settings, is_master=is_master, current_user=current_user)
    allowed_topics = get_user_allowed_report_topics(current_user)
    default_ds = (allowed_topics[0] if allowed_topics and allowed_topics[0] in DATASETS else "estoque_produtos")

    base_spec = (payload.current_spec or make_default_spec_for_dataset(default_ds)).sanitize()
    if allowed_topics is not None and base_spec.dataset_id not in allowed_topics:
        base_spec = make_default_spec_for_dataset(default_ds).sanitize()
    answered_steps = list(payload.answered_steps or [])

    # 1. Clique em opção guiada (0 chamadas na IA!)
    if payload.quick_answer is not None:
        new_spec, new_steps, ack = apply_quick_answer(
            base_spec,
            answered_steps,
            payload.quick_answer.step,
            payload.quick_answer.value,
        )
        assert_report_topic_allowed(new_spec.dataset_id, current_user)
        valid_b_ids = {int(b["id"]) for b in branches}
        new_spec.branch_ids = [bid for bid in new_spec.branch_ids if int(bid) in valid_b_ids]
        next_q, ready = build_next_guided_question(new_spec, branches, new_steps, is_master=is_master)
        if ready:
            ack = f"{ack} Tudo pronto! Clique em Executar (F2) para gerar a planilha."
        return {
            "spec": new_spec.model_dump(),
            "answered_steps": new_steps,
            "assistant_message": ack,
            "next_question": next_q,
            "ready_to_run": ready,
            "used_ai_provider": "LOCAL_GUIDED",
            "ai_notice": None,
            "quota": _sanitize_quota_for_role(get_ai_quota_status(db, cid), is_master),
        }

    # 2. Texto livre do usuário
    user_msg = (payload.message or "").strip()
    if not user_msg:
        next_q, ready = build_next_guided_question(base_spec, branches, answered_steps, is_master=is_master)
        return {
            "spec": base_spec.model_dump(),
            "answered_steps": answered_steps,
            "assistant_message": "Olá! Peça relatórios de Estoque, Vendas, Notas Fiscais, Fornecedores, Clientes/CNPJs, Contas a Receber, Contas a Pagar (com 4 classificações de despesas) ou Fluxo de Caixa — vou montar com você passo a passo.",
            "next_question": next_q,
            "ready_to_run": ready,
            "used_ai_provider": "LOCAL_GUIDED",
            "ai_notice": None,
            "quota": _sanitize_quota_for_role(get_ai_quota_status(db, cid), is_master),
        }

    quota = get_ai_quota_status(db, cid)
    cfg = get_gemini_config()
    used_provider = "LOCAL_FALLBACK"
    ai_notice: Optional[str] = None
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
                ds_id = parsed.get("dataset_id")
                if ds_id not in DATASETS:
                    ds_id = base_spec.dataset_id
                ds_meta = get_dataset_meta(ds_id)
                valid_branch_ids = {int(b["id"]) for b in branches}
                raw_b_ids = [
                    int(x) for x in (parsed.get("branch_ids") or [])
                    if str(x).lstrip("-").isdigit() and int(x) in valid_branch_ids
                ]
                raw_filters: List[ReportFilter] = []
                for rf in (parsed.get("filters") or []):
                    if isinstance(rf, dict) and rf.get("field") in ds_meta["fields"]:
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
                    dataset_id=ds_id,
                    group_by=str(parsed.get("group_by") or ds_meta["default_group_by"]),
                    branch_ids=raw_b_ids,
                    date_from=parsed.get("date_from") or (base_spec.date_from if ds_id == base_spec.dataset_id else None),
                    date_to=parsed.get("date_to") or (base_spec.date_to if ds_id == base_spec.dataset_id else None),
                    columns=[str(c) for c in (parsed.get("columns") or []) if str(c) in ds_meta["fields"]],
                    filters=raw_filters,
                    sort_by=str(parsed.get("sort_by") or ds_meta["default_sort_by"]),
                    sort_dir="ASC" if str(parsed.get("sort_dir") or "").upper() == "ASC" else "DESC",
                    limit=base_spec.limit,
                ).sanitize()

                new_spec = candidate
                new_steps = [] if ds_id != base_spec.dataset_id else list(answered_steps)
                for st in (parsed.get("detected_steps") or []):
                    if st not in new_steps:
                        new_steps.append(str(st))

                reply_text = str(parsed.get("assistant_reply") or f"Montei a base do relatório de {ds_meta['label']}.").strip()
                used_provider = "GEMINI"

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
                        dataset_id=new_spec.dataset_id,
                        spec_json=new_spec.model_dump(),
                        duration_ms=elapsed_ms,
                        status="SUCCESS",
                    )
                )
                db.commit()
            except Exception as parse_exc:
                logger.warning("[HorusDynamicReports] Falha ao validar JSON do Gemini: %s", parse_exc)
                err_msg = f"Resposta estruturada do Gemini inválida ({parse_exc})."

        if used_provider != "GEMINI":
            new_spec, new_steps, reply_text = _parse_local_report_intent(user_msg, base_spec, branches, answered_steps)
            ai_notice = err_msg or "Gemini indisponível — modo local aplicado."
            db.add(
                HorusReportRun(
                    company_id=cid,
                    user_id=user_id,
                    run_type="AI_PLAN",
                    ai_provider="LOCAL_FALLBACK",
                    ai_model=cfg["model"],
                    ai_prompt_text=user_msg[:1000],
                    dataset_id=new_spec.dataset_id,
                    spec_json=new_spec.model_dump(),
                    duration_ms=elapsed_ms,
                    status="ERROR" if err_msg else "QUOTA_BLOCKED",
                    error_detail=ai_notice,
                )
            )
            db.commit()
    else:
        new_spec, new_steps, reply_text = _parse_local_report_intent(user_msg, base_spec, branches, answered_steps)
        ai_notice = quota.get("status_message")
        db.add(
            HorusReportRun(
                company_id=cid,
                user_id=user_id,
                run_type="AI_PLAN",
                ai_provider="LOCAL_FALLBACK",
                ai_prompt_text=user_msg[:1000],
                dataset_id=new_spec.dataset_id,
                spec_json=new_spec.model_dump(),
                status="QUOTA_BLOCKED" if cfg["configured"] else "SUCCESS",
                error_detail=ai_notice,
            )
        )
        db.commit()

    if allowed_topics is not None and new_spec.dataset_id not in allowed_topics:
        allowed_labels = ", ".join(DATASETS[t]["short_label"] for t in allowed_topics if t in DATASETS)
        new_spec = base_spec
        new_steps = list(answered_steps)
        reply_text = (
            f"Seu login não possui permissão para consultar esse assunto. "
            f"Assuntos liberados para o seu perfil: {allowed_labels or 'nenhum'}."
        )
    valid_b_ids = {int(b["id"]) for b in branches}
    new_spec.branch_ids = [bid for bid in new_spec.branch_ids if int(bid) in valid_b_ids]

    next_q, ready = build_next_guided_question(new_spec, branches, new_steps, is_master=is_master)
    if ready and "Executar" not in reply_text:
        reply_text = f"{reply_text} Tudo pronto — clique em Executar (F2) para gerar a planilha."

    return {
        "spec": new_spec.model_dump(),
        "answered_steps": new_steps,
        "assistant_message": reply_text,
        "next_question": next_q,
        "ready_to_run": ready,
        "used_ai_provider": used_provider,
        "ai_notice": ai_notice if is_master else None,
        "quota": _sanitize_quota_for_role(get_ai_quota_status(db, cid), is_master),
    }


@router.post("/execute")
def execute_dynamic_report(
    payload: ExecuteReportRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    user_id, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, payload.company_id)
    settings = _assert_feature_access(db, cid, is_master)

    if not settings.horus_sql_enabled:
        raise HTTPException(
            status_code=400,
            detail="Conexão Horus SQL Direct não está ativa para esta empresa.",
        )

    branches = _load_seller_branches(db, cid, settings, is_master=is_master, current_user=current_user)
    spec = payload.spec.sanitize()
    assert_report_topic_allowed(spec.dataset_id, current_user)
    target_branches = resolve_target_branches_for_user(branches, spec.branch_ids, current_user)
    if not target_branches:
        raise HTTPException(status_code=400, detail="Nenhuma das filiais selecionadas foi encontrada ou está liberada para este usuário.")

    compiled = compile_report_sql(
        spec=spec,
        target_branches=target_branches,
        legacy_pagination=bool(getattr(settings, "horus_legacy_pagination", False)),
        page=payload.page,
        page_size=payload.page_size,
        for_export=False,
        sales_cfops_raw=getattr(settings, "sales_cfops", None),
    )

    started = time.perf_counter()
    try:
        sql_client = HorusSQLClient(db, cid, pool_slot="dynamic_reports")
        summary_rows = sql_client.query(compiled["summary_sql"], compiled["params"] or None, max_rows=1)
        data_rows = sql_client.query(compiled["data_sql"], compiled["params"] or None, max_rows=payload.page_size)
    except HorusSQLConfigError as cfg_err:
        guide = _build_friendly_horus_error(cfg_err, context="consulta", is_master=is_master)
        raise HTTPException(status_code=400, detail=_format_friendly_error_text(guide))
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        err_msg = f"Falha ao executar relatório no banco do Horus: {exc}"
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
        guide = _build_friendly_horus_error(exc, context="consulta", is_master=is_master)
        raise HTTPException(status_code=502, detail=_format_friendly_error_text(guide))

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    s0 = (summary_rows or [{}])[0]
    total_rows = int(s0.get("total_rows") or 0)
    ds_fields = get_dataset_meta(compiled["spec"].dataset_id)["fields"]
    cols_meta = [ds_fields[c] for c in compiled["spec"].columns]
    rows_clean = [serialize_report_row(r, compiled["spec"].dataset_id, compiled["spec"].columns) for r in (data_rows or [])]
    kpi_cards = _build_kpi_cards(compiled["spec"].dataset_id, s0)

    db.add(
        HorusReportRun(
            company_id=cid,
            user_id=user_id,
            template_id=payload.template_id,
            run_type="EXECUTE",
            ai_provider="NONE",
            dataset_id=compiled["spec"].dataset_id,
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
        "kpi_cards": kpi_cards,
        "applied_rule": {
            "duration_ms": elapsed_ms,
            "executed_at_brt": datetime.now(BRT_TZ).strftime("%d/%m/%Y %H:%M:%S"),
            "tables_used": compiled["tables_used"] if is_master else [],
            "branches_used": [b["label"] for b in target_branches],
            "uses_local_stock": compiled["uses_local_stock"],
            "pagination_mode": compiled["pagination_mode"] if is_master else None,
            "sql_preview": compiled["data_sql"] if is_master else None,
        },
    }


# ── Exportação Segura em Segundo Plano com Progresso Real (Multi-Worker Safe) ─
def _run_export_job_worker(
    job_id: str,
    cid: int,
    user_id: Optional[int],
    template_id: Optional[int],
    fmt: Literal["xlsx", "csv"],
    compiled: Dict[str, Any],
    target_branches: List[Dict[str, Any]],
    initial_state: Dict[str, Any],
) -> None:
    state = dict(initial_state)
    ds_id = compiled["spec"].dataset_id
    ds_meta = get_dataset_meta(ds_id)
    ds_fields = ds_meta["fields"]
    cols = compiled["spec"].columns
    jdir = _export_job_dir(job_id)
    out_path = os.path.join(jdir, f"output.{fmt}")
    started = time.perf_counter()

    db = SessionLocal()
    conn = None
    try:
        state["stage"] = "CONNECTING"
        state["stage_label"] = "Conectando ao Horus Direct em modo somente-leitura..."
        state["percent"] = 5
        _write_export_job_status(job_id, state)

        sql_client = HorusSQLClient(db, cid, pool_slot="dynamic_reports_export")

        # Se o total estimado não veio da tela, apura rapidamente para exibir percentual real
        total_est = int(state.get("total_rows") or 0)
        if total_est <= 0:
            state["stage"] = "COUNTING"
            state["stage_label"] = "Apurando volume total de registros no Horus..."
            state["percent"] = 8
            _write_export_job_status(job_id, state)
            try:
                s_rows = sql_client.query(compiled["summary_sql"], compiled["params"] or None, max_rows=1)
                total_est = int((s_rows or [{}])[0].get("total_rows") or 0)
                if fmt == "xlsx" and total_est > MAX_EXPORT_XLSX_ROWS:
                    total_est = MAX_EXPORT_XLSX_ROWS
                state["total_rows"] = total_est
            except Exception:
                total_est = 0

        if _is_export_job_cancelled(job_id):
            raise InterruptedError("CANCELLED_BY_USER")

        state["stage"] = "QUERYING_HORUS"
        state["stage_label"] = (
            f"Consultando {total_est:,} registros no Horus Direct...".replace(",", ".")
            if total_est > 0
            else "Consultando registros no Horus Direct..."
        )
        state["percent"] = 14
        _write_export_job_status(job_id, state)

        conn = sql_client.create_dedicated_connection(autocommit=True, timeout=600)
        total_written = 0

        if fmt == "csv":
            with conn.cursor() as cur, open(out_path, "w", encoding="utf-8-sig", newline="") as fh:
                writer = csv.writer(fh, delimiter=";", quoting=csv.QUOTE_MINIMAL)
                writer.writerow([ds_fields[c]["label"] for c in cols])

                if compiled["params"]:
                    cur.execute(compiled["data_sql"], compiled["params"])
                else:
                    cur.execute(compiled["data_sql"])

                state["stage"] = "WRITING_FILE"
                state["percent"] = 18
                state["stage_label"] = "Gravando planilha CSV (Excel Brasil)..."
                _write_export_job_status(job_id, state)

                while True:
                    if _is_export_job_cancelled(job_id):
                        raise InterruptedError("CANCELLED_BY_USER")
                    batch = cur.fetchmany(EXPORT_FETCH_CHUNK)
                    if not batch:
                        break
                    for raw in batch:
                        clean_row = serialize_report_row(raw, ds_id, cols)
                        out_vals = []
                        for c in cols:
                            val = clean_row[c]
                            if ds_fields[c]["type"] in ("currency", "percent", "decimal"):
                                out_vals.append(f"{float(val):.2f}".replace(".", ","))
                            else:
                                out_vals.append(val)
                        writer.writerow(out_vals)
                        total_written += 1

                    state["rows_processed"] = total_written
                    if total_est > 0:
                        pct = 18 + int(min(1.0, total_written / max(total_est, 1)) * 78)
                        state["percent"] = min(96, pct)
                        state["stage_label"] = (
                            f"Gravando CSV: {total_written:,} de {total_est:,} linhas...".replace(",", ".")
                        )
                    else:
                        state["percent"] = min(92, 18 + (total_written // 5000) * 2)
                        state["stage_label"] = f"Gravando CSV: {total_written:,} linhas processadas...".replace(",", ".")
                    _write_export_job_status(job_id, state)
        else:
            from openpyxl import Workbook

            wb = Workbook(write_only=True)
            ws = wb.create_sheet(title="Relatorio_Horus")
            ws.append([ds_fields[c]["label"] for c in cols])

            with conn.cursor() as cur:
                if compiled["params"]:
                    cur.execute(compiled["data_sql"], compiled["params"])
                else:
                    cur.execute(compiled["data_sql"])

                state["stage"] = "WRITING_FILE"
                state["percent"] = 18
                state["stage_label"] = "Montando planilha Excel (.xlsx) em lotes seguros..."
                _write_export_job_status(job_id, state)

                while True:
                    if _is_export_job_cancelled(job_id):
                        raise InterruptedError("CANCELLED_BY_USER")
                    batch = cur.fetchmany(EXPORT_FETCH_CHUNK)
                    if not batch:
                        break
                    for raw in batch:
                        clean_row = serialize_report_row(raw, ds_id, cols)
                        ws.append([clean_row[c] for c in cols])
                        total_written += 1

                    state["rows_processed"] = total_written
                    if total_est > 0:
                        pct = 18 + int(min(1.0, total_written / max(total_est, 1)) * 70)
                        state["percent"] = min(88, pct)
                        state["stage_label"] = (
                            f"Montando Excel (.xlsx): {total_written:,} de {total_est:,} linhas...".replace(",", ".")
                        )
                    else:
                        state["percent"] = min(85, 18 + (total_written // 5000) * 2)
                        state["stage_label"] = f"Montando Excel (.xlsx): {total_written:,} linhas...".replace(",", ".")
                    _write_export_job_status(job_id, state)

            if _is_export_job_cancelled(job_id):
                raise InterruptedError("CANCELLED_BY_USER")

            state["stage"] = "FINALIZING"
            state["percent"] = 93
            state["stage_label"] = "Compactando e validando integridade do arquivo Excel (.xlsx)..."
            _write_export_job_status(job_id, state)

            ws_meta = wb.create_sheet(title="Resumo_Relatorio")
            ws_meta.append(["Relatório", ds_meta["label"]])
            ws_meta.append(["Gerado em", datetime.now(BRT_TZ).strftime("%d/%m/%Y %H:%M:%S (Brasília)")])
            if compiled["spec"].date_from or compiled["spec"].date_to:
                ws_meta.append(["Período", f"{compiled['spec'].date_from or '—'} até {compiled['spec'].date_to or '—'}"])
            ws_meta.append(["Filiais Consideradas", " | ".join(b["nome"] for b in target_branches)])
            ws_meta.append(["Total de Linhas Exportadas", total_written])
            if total_written >= MAX_EXPORT_XLSX_ROWS:
                ws_meta.append([
                    "Observação",
                    f"Limite de {MAX_EXPORT_XLSX_ROWS:,} linhas do formato .xlsx atingido. Utilize Exportar CSV (Excel Brasil) para exportação sem limite.",
                ])

            wb.save(out_path)

        # Validação final obrigatória antes de marcar como 100% concluído com segurança (Regra 18)
        if not os.path.exists(out_path) or os.path.getsize(out_path) <= 0:
            raise RuntimeError("O arquivo final de exportação ficou vazio ou não pôde ser gravado em disco.")

        file_size = os.path.getsize(out_path)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        db.add(
            HorusReportRun(
                company_id=cid,
                user_id=user_id,
                template_id=template_id,
                run_type="EXPORT_CSV" if fmt == "csv" else "EXPORT_XLSX",
                ai_provider="NONE",
                dataset_id=ds_id,
                spec_json=compiled["spec"].model_dump(),
                row_count=total_written,
                duration_ms=elapsed_ms,
                status="SUCCESS",
            )
        )
        db.commit()

        state["status"] = "completed"
        state["stage"] = "DONE"
        state["percent"] = 100
        state["rows_processed"] = total_written
        state["total_rows"] = max(total_est, total_written)
        state["file_size_bytes"] = file_size
        state["completed_safely"] = True
        state["stage_label"] = (
            f"Exportação 100% concluída com segurança ({total_written:,} linhas)!".replace(",", ".")
        )
        _write_export_job_status(job_id, state)

    except InterruptedError:
        _safe_unlink(out_path)
        state["status"] = "cancelled"
        state["stage"] = "CANCELLED"
        state["completed_safely"] = False
        state["stage_label"] = "Exportação cancelada com segurança pelo usuário."
        _write_export_job_status(job_id, state)
    except Exception as exc:
        _safe_unlink(out_path)
        logger.error("[HorusDynamicReports] Erro no job de exportação %s (%s): %s", job_id, fmt, exc)
        ctx = "exportacao_csv" if fmt == "csv" else "exportacao_xlsx"
        guide = _build_friendly_horus_error(exc, context=ctx, is_master=True)
        try:
            db.add(
                HorusReportRun(
                    company_id=cid,
                    user_id=user_id,
                    template_id=template_id,
                    run_type="EXPORT_CSV" if fmt == "csv" else "EXPORT_XLSX",
                    ai_provider="NONE",
                    dataset_id=ds_id,
                    spec_json=compiled["spec"].model_dump(),
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    status="ERROR",
                    error_detail=str(exc)[:2000],
                )
            )
            db.commit()
        except Exception:
            pass
        state["status"] = "error"
        state["stage"] = "ERROR"
        state["completed_safely"] = False
        state["stage_label"] = guide["title"]
        state["error_message"] = guide["message"]
        state["error_guide"] = guide
        _write_export_job_status(job_id, state)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        try:
            db.close()
        except Exception:
            pass


@router.post("/export-jobs")
def start_export_job(
    payload: ExportJobCreateRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Inicia uma exportação segura em segundo plano (.xlsx ou .csv) com progresso real
    compartilhado entre todos os workers Gunicorn (elimina timeouts / Failed to fetch).
    """
    _cleanup_expired_export_jobs()

    user_id, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, payload.company_id)
    settings = _assert_feature_access(db, cid, is_master)

    if not settings.horus_sql_enabled:
        guide = _build_friendly_horus_error(
            HorusSQLConfigError("Horus SQL Direct não está habilitado para esta empresa."),
            context="exportacao_csv" if payload.format == "csv" else "exportacao_xlsx",
            is_master=is_master,
        )
        raise HTTPException(status_code=400, detail=_format_friendly_error_text(guide))

    branches = _load_seller_branches(db, cid, settings, is_master=is_master, current_user=current_user)
    spec = payload.spec.sanitize()
    assert_report_topic_allowed(spec.dataset_id, current_user)
    target_branches = resolve_target_branches_for_user(branches, spec.branch_ids, current_user)
    if not target_branches:
        raise HTTPException(
            status_code=400,
            detail="Nenhuma filial válida foi selecionada para exportação. Verifique as filiais selecionadas na aba Colunas & Filtros ou em Logística Horus → Filiais.",
        )

    export_limit = None if payload.format == "csv" else MAX_EXPORT_XLSX_ROWS
    compiled = compile_report_sql(
        spec=spec,
        target_branches=target_branches,
        legacy_pagination=bool(getattr(settings, "horus_legacy_pagination", False)),
        page=1,
        page_size=export_limit or 100,
        for_export=True,
        export_limit=export_limit,
        sales_cfops_raw=getattr(settings, "sales_cfops", None),
    )

    ds_meta = get_dataset_meta(compiled["spec"].dataset_id)
    job_id = uuid.uuid4().hex
    ts_file = datetime.now(BRT_TZ).strftime("%Y%m%d_%H%M%S")
    ext = "csv" if payload.format == "csv" else "xlsx"
    filename = f"relatorio_horus_{compiled['spec'].dataset_id}_{ts_file}.{ext}"

    est_total = int(payload.estimated_total_rows or 0)
    if ext == "xlsx" and est_total > MAX_EXPORT_XLSX_ROWS:
        est_total = MAX_EXPORT_XLSX_ROWS

    now_ts = time.time()
    initial_state: Dict[str, Any] = {
        "job_id": job_id,
        "company_id": cid,
        "user_id": user_id,
        "dataset_id": compiled["spec"].dataset_id,
        "dataset_label": ds_meta["label"],
        "format": ext,
        "status": "running",
        "stage": "PREPARING",
        "stage_label": "Iniciando exportação segura em segundo plano...",
        "percent": 2,
        "rows_processed": 0,
        "total_rows": est_total,
        "completed_safely": False,
        "filename": filename,
        "file_size_bytes": 0,
        "started_at_ts": now_ts,
        "updated_at_ts": now_ts,
        "elapsed_seconds": 0.0,
        "error_message": None,
        "error_guide": None,
    }
    _write_export_job_status(job_id, initial_state)

    worker = threading.Thread(
        target=_run_export_job_worker,
        args=(job_id, cid, user_id, payload.template_id, ext, compiled, target_branches, initial_state),
        daemon=True,
    )
    worker.start()

    return initial_state


@router.get("/export-jobs/{job_id}")
def get_export_job_status(
    job_id: str,
    company_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)

    state = _read_export_job_status(job_id)
    if not state or int(state.get("company_id") or 0) != cid:
        raise HTTPException(
            status_code=404,
            detail="Exportação não encontrada ou expirada. Clique em Exportar novamente para gerar uma nova planilha.",
        )

    out = dict(state)
    if out.get("status") == "running" and out.get("started_at_ts"):
        out["elapsed_seconds"] = round(max(0.0, time.time() - float(out["started_at_ts"])), 1)
    if not is_master and isinstance(out.get("error_guide"), dict):
        sanitized_guide = dict(out["error_guide"])
        sanitized_guide.pop("technical_detail", None)
        out["error_guide"] = sanitized_guide
    return out


@router.post("/export-jobs/{job_id}/cancel")
def cancel_export_job(
    job_id: str,
    company_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)

    state = _read_export_job_status(job_id)
    if not state or int(state.get("company_id") or 0) != cid:
        raise HTTPException(status_code=404, detail="Exportação não encontrada.")

    jdir = _export_job_dir(job_id)
    os.makedirs(jdir, exist_ok=True)
    with open(os.path.join(jdir, "cancel.flag"), "w", encoding="utf-8") as fh:
        fh.write("1")
    return {"status": "cancelling", "job_id": job_id}


@router.get("/export-jobs/{job_id}/download")
def download_export_job_file(
    job_id: str,
    company_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)

    state = _read_export_job_status(job_id)
    if not state or int(state.get("company_id") or 0) != cid:
        raise HTTPException(
            status_code=404,
            detail="Arquivo de exportação não encontrado ou expirado. Gere a exportação novamente.",
        )
    if state.get("status") != "completed" or not state.get("completed_safely"):
        raise HTTPException(
            status_code=409,
            detail="A exportação ainda não foi finalizada com segurança. Aguarde atingir 100%.",
        )

    ext = "csv" if state.get("format") == "csv" else "xlsx"
    out_path = os.path.join(_export_job_dir(job_id), f"output.{ext}")
    if not os.path.exists(out_path):
        raise HTTPException(
            status_code=404,
            detail="O arquivo temporário da exportação já expirou. Clique em Exportar para gerar novamente.",
        )

    media_type = (
        "text/csv; charset=utf-8"
        if ext == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return FileResponse(
        path=out_path,
        media_type=media_type,
        filename=str(state.get("filename") or f"relatorio_horus.{ext}"),
    )


@router.post("/export-xlsx")
def export_dynamic_report_xlsx(
    payload: ExecuteReportRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    from openpyxl import Workbook

    user_id, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, payload.company_id)
    settings = _assert_feature_access(db, cid, is_master)

    if not settings.horus_sql_enabled:
        raise HTTPException(status_code=400, detail="Horus SQL Direct não está habilitado para esta empresa.")

    branches = _load_seller_branches(db, cid, settings, is_master=is_master, current_user=current_user)
    spec = payload.spec.sanitize()
    assert_report_topic_allowed(spec.dataset_id, current_user)
    target_branches = resolve_target_branches_for_user(branches, spec.branch_ids, current_user)
    if not target_branches:
        raise HTTPException(status_code=400, detail="Nenhuma filial válida selecionada para exportação.")

    compiled = compile_report_sql(
        spec=spec,
        target_branches=target_branches,
        legacy_pagination=bool(getattr(settings, "horus_legacy_pagination", False)),
        page=1,
        page_size=MAX_EXPORT_XLSX_ROWS,
        for_export=True,
        export_limit=MAX_EXPORT_XLSX_ROWS,
        sales_cfops_raw=getattr(settings, "sales_cfops", None),
    )

    ds_meta = get_dataset_meta(compiled["spec"].dataset_id)
    ds_fields = ds_meta["fields"]
    cols = compiled["spec"].columns

    started = time.perf_counter()
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(title="Relatorio_Horus")
    ws.append([ds_fields[c]["label"] for c in cols])

    total_written = 0
    conn = None
    tmp_path = ""
    try:
        sql_client = HorusSQLClient(db, cid, pool_slot="dynamic_reports_export")
        conn = sql_client.create_dedicated_connection(autocommit=True, timeout=300)
        with conn.cursor() as cur:
            if compiled["params"]:
                cur.execute(compiled["data_sql"], compiled["params"])
            else:
                cur.execute(compiled["data_sql"])
            while True:
                batch = cur.fetchmany(EXPORT_FETCH_CHUNK)
                if not batch:
                    break
                for raw in batch:
                    clean_row = serialize_report_row(raw, compiled["spec"].dataset_id, cols)
                    ws.append([clean_row[c] for c in cols])
                    total_written += 1
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Falha ao coletar dados no Horus para exportação Excel: {exc}",
        )
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    ws_meta = wb.create_sheet(title="Resumo_Relatorio")
    ws_meta.append(["Relatório", ds_meta["label"]])
    ws_meta.append(["Gerado em", datetime.now(BRT_TZ).strftime("%d/%m/%Y %H:%M:%S (Brasília)")])
    if compiled["spec"].date_from or compiled["spec"].date_to:
        ws_meta.append(["Período", f"{compiled['spec'].date_from or '—'} até {compiled['spec'].date_to or '—'}"])
    ws_meta.append(["Filiais Consideradas", " | ".join(b["nome"] for b in target_branches)])
    ws_meta.append(["Total de Linhas Exportadas", total_written])
    if total_written >= MAX_EXPORT_XLSX_ROWS:
        ws_meta.append([
            "Observação",
            f"Limite de {MAX_EXPORT_XLSX_ROWS:,} linhas do formato .xlsx atingido. Utilize Exportar CSV (Excel) para exportação sem limite.",
        ])

    try:
        fd, tmp_path = tempfile.mkstemp(prefix="cronuz_horus_rel_", suffix=".xlsx")
        os.close(fd)
        wb.save(tmp_path)
    except Exception as save_exc:
        _safe_unlink(tmp_path)
        raise HTTPException(status_code=500, detail=f"Falha ao gravar arquivo Excel temporário: {save_exc}")

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    db.add(
        HorusReportRun(
            company_id=cid,
            user_id=user_id,
            template_id=payload.template_id,
            run_type="EXPORT_XLSX",
            ai_provider="NONE",
            dataset_id=compiled["spec"].dataset_id,
            spec_json=compiled["spec"].model_dump(),
            row_count=total_written,
            duration_ms=elapsed_ms,
            status="SUCCESS",
        )
    )
    db.commit()

    ts_file = datetime.now(BRT_TZ).strftime("%Y%m%d_%H%M%S")
    filename = f"relatorio_horus_{compiled['spec'].dataset_id}_{ts_file}.xlsx"
    return FileResponse(
        path=tmp_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=filename,
        background=BackgroundTask(_safe_unlink, tmp_path),
    )


@router.post("/export-csv")
def export_dynamic_report_csv(
    payload: ExecuteReportRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    user_id, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, payload.company_id)
    settings = _assert_feature_access(db, cid, is_master)

    if not settings.horus_sql_enabled:
        raise HTTPException(status_code=400, detail="Horus SQL Direct não está habilitado para esta empresa.")

    branches = _load_seller_branches(db, cid, settings, is_master=is_master, current_user=current_user)
    spec = payload.spec.sanitize()
    assert_report_topic_allowed(spec.dataset_id, current_user)
    target_branches = resolve_target_branches_for_user(branches, spec.branch_ids, current_user)
    if not target_branches:
        raise HTTPException(status_code=400, detail="Nenhuma filial válida selecionada para exportação.")

    compiled = compile_report_sql(
        spec=spec,
        target_branches=target_branches,
        legacy_pagination=bool(getattr(settings, "horus_legacy_pagination", False)),
        page=1,
        page_size=100,
        for_export=True,
        export_limit=None,
        sales_cfops_raw=getattr(settings, "sales_cfops", None),
    )

    ds_id = compiled["spec"].dataset_id
    ds_fields = get_dataset_meta(ds_id)["fields"]
    cols = compiled["spec"].columns
    started = time.perf_counter()

    try:
        sql_client = HorusSQLClient(db, cid, pool_slot="dynamic_reports_export")
        conn = sql_client.create_dedicated_connection(autocommit=True, timeout=300)
        cur = conn.cursor()
        if compiled["params"]:
            cur.execute(compiled["data_sql"], compiled["params"])
        else:
            cur.execute(compiled["data_sql"])
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao iniciar exportação CSV no Horus: {exc}")

    def _csv_stream():
        total_rows = 0
        try:
            yield "\ufeff"
            header_buf = io.StringIO()
            csv.writer(header_buf, delimiter=";", quoting=csv.QUOTE_MINIMAL).writerow(
                [ds_fields[c]["label"] for c in cols]
            )
            yield header_buf.getvalue()

            while True:
                batch = cur.fetchmany(EXPORT_FETCH_CHUNK)
                if not batch:
                    break
                chunk_buf = io.StringIO()
                c_writer = csv.writer(chunk_buf, delimiter=";", quoting=csv.QUOTE_MINIMAL)
                for raw in batch:
                    clean_row = serialize_report_row(raw, ds_id, cols)
                    out_vals = []
                    for c in cols:
                        val = clean_row[c]
                        if ds_fields[c]["type"] in ("currency", "percent", "decimal"):
                            out_vals.append(f"{float(val):.2f}".replace(".", ","))
                        else:
                            out_vals.append(val)
                    c_writer.writerow(out_vals)
                    total_rows += 1
                yield chunk_buf.getvalue()
        finally:
            try:
                cur.close()
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
            try:
                from app.db.session import SessionLocal
                log_db = SessionLocal()
                try:
                    log_db.add(
                        HorusReportRun(
                            company_id=cid,
                            user_id=user_id,
                            template_id=payload.template_id,
                            run_type="EXPORT_CSV",
                            ai_provider="NONE",
                            dataset_id=ds_id,
                            spec_json=compiled["spec"].model_dump(),
                            row_count=total_rows,
                            duration_ms=int((time.perf_counter() - started) * 1000),
                            status="SUCCESS",
                        )
                    )
                    log_db.commit()
                finally:
                    log_db.close()
            except Exception:
                pass

    ts_file = datetime.now(BRT_TZ).strftime("%Y%m%d_%H%M%S")
    filename = f"relatorio_horus_{ds_id}_{ts_file}.csv"
    return StreamingResponse(
        _csv_stream(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _fmt_horus_date(val: Any) -> str:
    if val is None:
        return ""
    if hasattr(val, "strftime"):
        return val.strftime("%d/%m/%Y")
    s = str(val).strip()[:10]
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
    return s


@router.get("/invoice-details")
def get_horus_invoice_details(
    tipo: Literal["EMITIDA", "RECEBIDA"] = Query(...),
    cod_nf: int = Query(..., ge=1),
    cod_empresa: int = Query(..., ge=1),
    cod_filial: int = Query(..., ge=1),
    company_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Drill-down completo de uma Nota Fiscal (Emitida ou Recebida):
    - Cabeçalho geral (Operação Fiscal / Parâmetro Fiscal, Volumes, Peso, Chave NFe, Parceiro, Valores)
    - Títulos Financeiros gerados (Contas a Receber para Emitida | Contas a Pagar para Recebida)
    - Todos os Itens da Nota (ISBN, Título, Editora, CFOP, Quantidade, Preço Bruto/Líquido, Desconto %)
    """
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    settings = _assert_feature_access(db, cid, is_master)

    if not settings.horus_sql_enabled:
        raise HTTPException(status_code=400, detail="Horus SQL Direct não está habilitado para esta empresa.")

    allowed_topics = get_user_allowed_report_topics(current_user)
    if allowed_topics is not None and not ({"notas_fiscais", "vendas_faturamento"} & set(allowed_topics)):
        raise HTTPException(status_code=403, detail="Seu usuário não possui permissão para visualizar detalhes de notas fiscais.")

    branches = _load_seller_branches(db, cid, settings, is_master=is_master, current_user=current_user)
    branch_match = next(
        (b for b in branches if int(b["cod_empresa"]) == int(cod_empresa) and int(b["cod_filial"]) == int(cod_filial)),
        None,
    )
    if not branch_match:
        raise HTTPException(status_code=403, detail="Filial informada não está liberada para este usuário.")

    filial_nome = branch_match["nome"]
    sql_client = HorusSQLClient(db, cid, pool_slot="dynamic_reports")

    try:
        if tipo == "EMITIDA":
            id_expr = _sql_identificador_saida_expr("NF.COD_NATUREZA", "PF")
            op_expr = _sql_operacao_saida_expr("NF.COD_NATUREZA", "PF")
            header_sql = f"""
                SELECT TOP 1
                    NF.COD_NF AS cod_nf,
                    CAST(RTRIM(LTRIM(ISNULL(CAST(NF.NRO_NOTA_FISCAL AS VARCHAR(40)), CAST(NF.COD_NF AS VARCHAR(40))))) AS NVARCHAR(40)) AS nro_nf,
                    CAST(RTRIM(LTRIM(ISNULL(NF.SERIE_FISCAL, ''))) AS NVARCHAR(20)) AS serie,
                    CAST(NF.DAT_EMISSAO_NF AS DATE) AS data_emissao,
                    CAST(ISNULL(NF.DAT_SAIDA_NF, NF.DAT_EMISSAO_NF) AS DATE) AS data_recepcao,
                    CASE WHEN ISNULL(NF.SIT_NF, '') IN ('C', 'CAN') THEN N'CANCELADA' ELSE N'ATIVA' END AS situacao_nf,
                    {id_expr} AS identificador_fiscal,
                    {op_expr} AS operacao_fiscal,
                    CAST(RTRIM(LTRIM(ISNULL(PF.DESC_PARAM_FISCAL, ''))) AS NVARCHAR(160)) AS parametro_fiscal,
                    CAST(RTRIM(LTRIM(ISNULL(NF.COD_NATUREZA, ''))) AS NVARCHAR(20)) AS cfop,
                    CASE WHEN UPPER(ISNULL(NF.STA_CLI, 'C')) = 'F' THEN N'FORNECEDOR' ELSE N'CLIENTE' END AS tipo_parceiro,
                    ISNULL(NF.COD_CLI, 0) AS cod_parceiro,
                    CAST(RTRIM(LTRIM(CASE
                        WHEN UPPER(ISNULL(NF.STA_CLI, 'C')) = 'F' THEN ISNULL(F_OUT.NOM_FORNECEDOR, N'(FORNECEDOR NÃO IDENTIFICADO)')
                        ELSE ISNULL(C.NOM_CLI, N'(CONSUMIDOR / NÃO IDENTIFICADO)')
                    END)) AS NVARCHAR(255)) AS parceiro_nome,
                    CAST(RTRIM(LTRIM(CASE
                        WHEN UPPER(ISNULL(NF.STA_CLI, 'C')) = 'F' THEN ISNULL(NULLIF(F_OUT.CNPF_CNPJ, ''), ISNULL(F_OUT.CPF, ''))
                        ELSE ISNULL(NULLIF(C.CNPJ, ''), ISNULL(C.CPF, ''))
                    END)) AS NVARCHAR(40)) AS parceiro_documento,
                    ISNULL(CAST(NF.VOLUME_NF AS INT), 0) AS volume_nf,
                    CAST(ISNULL(NF.PES_VOLUME, ISNULL(NF.PESO_LIQUIDO, 0)) AS FLOAT) AS peso_bruto,
                    CAST(ISNULL(NF.VLR_BRUTO_NF, 0) AS FLOAT) AS valor_bruto,
                    CAST(ISNULL(NF.VLR_DESCONTO_NF, 0) AS FLOAT) AS valor_desconto,
                    CAST(ISNULL(NF.VLR_FRETE_NF, 0) AS FLOAT) AS valor_frete,
                    CAST(ISNULL(NF.VLR_LIQUIDO_NF, 0) AS FLOAT) AS valor_liquido,
                    ISNULL(NF.COD_PED_VENDA, 0) AS cod_pedido,
                    CAST(RTRIM(LTRIM(ISNULL(NF.CHAVE_ACESSO_NFE, ''))) AS NVARCHAR(60)) AS chave_nfe,
                    CAST(RTRIM(LTRIM(ISNULL(NF.DADOS_ADICIONAIS, ''))) AS NVARCHAR(500)) AS observacao
                FROM NF_MESTRE NF WITH (NOLOCK)
                LEFT JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
                    ON PF.COD_EMPRESA = NF.COD_EMPRESA AND PF.COD_FILIAL = NF.COD_FILIAL AND PF.COD_PARAM_FISCAL = NF.COD_PARAM_FISCAL
                LEFT JOIN CLIENTES C WITH (NOLOCK)
                    ON UPPER(ISNULL(NF.STA_CLI, 'C')) <> 'F' AND C.COD_CLI = NF.COD_CLI
                OUTER APPLY (
                    SELECT TOP 1 FG.NOM_FORNECEDOR, FG.CNPF_CNPJ, FG.CPF
                    FROM FORNECEDORES_GERAL FG WITH (NOLOCK)
                    WHERE UPPER(ISNULL(NF.STA_CLI, 'C')) = 'F'
                      AND FG.COD_EMPRESA = NF.COD_EMPRESA
                      AND FG.COD_FILIAL = NF.COD_FILIAL
                      AND FG.COD_FORNECEDOR = NF.COD_CLI
                ) F_OUT
                WHERE NF.COD_EMPRESA = %s AND NF.COD_FILIAL = %s AND NF.COD_NF = %s
            """
            h_rows = sql_client.query(header_sql, (cod_empresa, cod_filial, cod_nf), max_rows=1)
            if not h_rows:
                raise HTTPException(status_code=404, detail="Nota fiscal emitida não encontrada no Horus.")
            h = h_rows[0]
            cod_cli_v = int(h.get("cod_parceiro") or 0)

            fin_sql = """
                SELECT
                    LR.NRO_LANCTO_CRECEBER AS nro_lancamento,
                    CAST(ISNULL(CAST(LR.COD_PED_VENDA AS VARCHAR(40)), '') AS NVARCHAR(60)) AS parcela_doc,
                    CASE
                        WHEN LR.STA_LANCTO_CRECEBER = 'PG' THEN N'PAGO'
                        WHEN LR.STA_LANCTO_CRECEBER = 'AB' AND LR.DAT_VENC_CRECEBER < CAST(GETDATE() AS DATE) THEN N'VENCIDO'
                        WHEN LR.STA_LANCTO_CRECEBER = 'AB' THEN N'ABERTO'
                        ELSE CAST(ISNULL(LR.STA_LANCTO_CRECEBER, '') AS NVARCHAR(20))
                    END AS status_titulo,
                    CAST(LR.DAT_VENC_CRECEBER AS DATE) AS data_vencimento,
                    CAST(LR.DAT_PAGTO_CRECEBER AS DATE) AS data_pagamento,
                    CAST(ISNULL(LR.VLR_LANCTO_CRECEBER, 0) AS FLOAT) AS valor_original,
                    CAST(ISNULL(LR.VLR_LANCTO_TOTAL, ISNULL(LR.VLR_LANCTO_CRECEBER, 0)) AS FLOAT) AS valor_liquido,
                    CAST(ISNULL(LR.VLR_LANCTO_PAGO, 0) AS FLOAT) AS valor_pago,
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
                WHERE LR.COD_EMPRESA = %s
                  AND LR.COD_FILIAL = %s
                  AND LR.COD_CLI = %s
                  AND LR.COD_NF = %s
                  AND ISNULL(LR.STA_LANCTO_CRECEBER, '') NOT IN ('C', 'CA', 'CAN')
                ORDER BY LR.DAT_VENC_CRECEBER ASC, LR.NRO_LANCTO_CRECEBER ASC
            """
            fin_rows = sql_client.query(fin_sql, (cod_empresa, cod_filial, cod_cli_v, cod_nf), max_rows=200) or []

            items_sql = """
                SELECT
                    NFI.COD_ITEM AS cod_item,
                    CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100)) AS isbn,
                    CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(400)) AS titulo,
                    CAST(RTRIM(LTRIM(ISNULL(ED.NOM_FANTASIA, ISNULL(ED.NOM_EDITORA, '')))) AS NVARCHAR(250)) AS editora,
                    CAST(RTRIM(LTRIM(ISNULL(NFI.COD_NATUREZA, ''))) AS NVARCHAR(20)) AS cfop,
                    CAST(ISNULL(NFI.QTD_ITENS, 0) AS FLOAT) AS quantidade,
                    CAST(ISNULL(NFI.VLR_BRUTO_ITEM, ISNULL(NFI.VLR_LIQUIDO_ITEM, 0)) AS FLOAT) AS valor_bruto_unit,
                    CAST(ISNULL(NFI.VLR_LIQUIDO_ITEM, 0) AS FLOAT) AS valor_liquido_unit
                FROM NF_ITENS NFI WITH (NOLOCK)
                LEFT JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK) ON I.COD_ITEM = NFI.COD_ITEM
                LEFT JOIN EDITORA ED WITH (NOLOCK) ON ED.COD_EDITORA = I.COD_EDITORA
                WHERE NFI.COD_EMPRESA = %s AND NFI.COD_FILIAL = %s AND NFI.COD_NF = %s
                ORDER BY I.NOM_ITEM ASC, NFI.COD_ITEM ASC
            """
            item_rows = sql_client.query(items_sql, (cod_empresa, cod_filial, cod_nf), max_rows=2000) or []
            tipo_fin_label = "Contas a Receber"

        else:
            id_expr = _sql_identificador_entrada_expr("NE.COD_NATUREZA", "PF")
            op_expr = _sql_operacao_entrada_expr("NE.COD_NATUREZA", "PF")
            header_sql = f"""
                SELECT TOP 1
                    NE.COD_NF_ENTRADA AS cod_nf,
                    CAST(RTRIM(LTRIM(ISNULL(CAST(NE.NRO_NOTA_FISCAL AS VARCHAR(40)), CAST(NE.COD_NF_ENTRADA AS VARCHAR(40))))) AS NVARCHAR(40)) AS nro_nf,
                    CAST(RTRIM(LTRIM(ISNULL(NE.SERIE_FISCAL, ''))) AS NVARCHAR(20)) AS serie,
                    CAST(NE.DAT_EMISSAO_NF AS DATE) AS data_emissao,
                    CAST(ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) AS DATE) AS data_recepcao,
                    CASE WHEN ISNULL(NE.SIT_NF, '') IN ('C', 'CAN') THEN N'CANCELADA' ELSE N'ATIVA' END AS situacao_nf,
                    {id_expr} AS identificador_fiscal,
                    {op_expr} AS operacao_fiscal,
                    CAST(RTRIM(LTRIM(ISNULL(PF.DESC_PARAM_FISCAL, ''))) AS NVARCHAR(160)) AS parametro_fiscal,
                    CAST(RTRIM(LTRIM(ISNULL(NE.COD_NATUREZA, ''))) AS NVARCHAR(20)) AS cfop,
                    CASE WHEN ISNULL(NE.COD_FORNECEDOR, 0) > 0 THEN N'FORNECEDOR' ELSE N'CLIENTE' END AS tipo_parceiro,
                    CASE WHEN ISNULL(NE.COD_FORNECEDOR, 0) > 0 THEN ISNULL(NE.COD_FORNECEDOR, 0) ELSE ISNULL(NE.COD_CLI, 0) END AS cod_parceiro,
                    CAST(RTRIM(LTRIM(CASE
                        WHEN ISNULL(NE.COD_FORNECEDOR, 0) > 0 THEN ISNULL(F_IN.NOM_FORNECEDOR, N'(FORNECEDOR NÃO IDENTIFICADO)')
                        ELSE ISNULL(C_IN.NOM_CLI, N'(CLIENTE NÃO IDENTIFICADO)')
                    END)) AS NVARCHAR(255)) AS parceiro_nome,
                    CAST(RTRIM(LTRIM(CASE
                        WHEN ISNULL(NE.COD_FORNECEDOR, 0) > 0 THEN ISNULL(NULLIF(F_IN.CNPF_CNPJ, ''), ISNULL(F_IN.CPF, ''))
                        ELSE ISNULL(NULLIF(C_IN.CNPJ, ''), ISNULL(C_IN.CPF, ''))
                    END)) AS NVARCHAR(40)) AS parceiro_documento,
                    ISNULL(CAST(NE.VOLUME_NF AS INT), 0) AS volume_nf,
                    CAST(0.0 AS FLOAT) AS peso_bruto,
                    CAST(ISNULL(NE.VLR_BRUTO_NF, 0) AS FLOAT) AS valor_bruto,
                    CAST(ISNULL(NE.VLR_DESCONTO_NF, 0) AS FLOAT) AS valor_desconto,
                    CAST(ISNULL(NE.VLR_FRETE_NF, 0) AS FLOAT) AS valor_frete,
                    CAST(ISNULL(NE.VLR_LIQUIDO_NF, 0) AS FLOAT) AS valor_liquido,
                    ISNULL(NE.COD_PEDIDO, 0) AS cod_pedido,
                    CAST(RTRIM(LTRIM(ISNULL(NE.CHAVE_ACESSO_NFE, ''))) AS NVARCHAR(60)) AS chave_nfe,
                    CAST(RTRIM(LTRIM(ISNULL(NE.OBSERVACAO_NF, ''))) AS NVARCHAR(500)) AS observacao
                FROM NF_ENTRADA NE WITH (NOLOCK)
                LEFT JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
                    ON PF.COD_EMPRESA = NE.COD_EMPRESA AND PF.COD_FILIAL = NE.COD_FILIAL AND PF.COD_PARAM_FISCAL = NE.COD_PARAM_FISCAL
                OUTER APPLY (
                    SELECT TOP 1 FG.NOM_FORNECEDOR, FG.CNPF_CNPJ, FG.CPF
                    FROM FORNECEDORES_GERAL FG WITH (NOLOCK)
                    WHERE ISNULL(NE.COD_FORNECEDOR, 0) > 0
                      AND FG.COD_EMPRESA = NE.COD_EMPRESA
                      AND FG.COD_FILIAL = NE.COD_FILIAL
                      AND FG.COD_FORNECEDOR = NE.COD_FORNECEDOR
                      AND (NE.COD_GRP_FORNECEDOR IS NULL OR FG.COD_GRP_FORNECEDOR = NE.COD_GRP_FORNECEDOR)
                ) F_IN
                LEFT JOIN CLIENTES C_IN WITH (NOLOCK)
                    ON ISNULL(NE.COD_FORNECEDOR, 0) <= 0 AND ISNULL(NE.COD_CLI, 0) > 0 AND C_IN.COD_CLI = NE.COD_CLI
                WHERE NE.COD_EMPRESA = %s AND NE.COD_FILIAL = %s AND NE.COD_NF_ENTRADA = %s
            """
            h_rows = sql_client.query(header_sql, (cod_empresa, cod_filial, cod_nf), max_rows=1)
            if not h_rows:
                raise HTTPException(status_code=404, detail="Nota fiscal recebida não encontrada no Horus.")
            h = h_rows[0]

            fin_sql = """
                SELECT
                    LP.NRO_LANCTO_CPAGAR AS nro_lancamento,
                    CAST(RTRIM(LTRIM(ISNULL(LP.NRO_DUPLICATA, ''))) AS NVARCHAR(60)) AS parcela_doc,
                    CASE
                        WHEN LP.STA_LANCTO_CPAGAR = 'PG' THEN N'PAGO'
                        WHEN LP.STA_LANCTO_CPAGAR = 'AB' AND LP.DAT_VENC_CPAGAR < CAST(GETDATE() AS DATE) THEN N'VENCIDO'
                        WHEN LP.STA_LANCTO_CPAGAR = 'AB' THEN N'ABERTO'
                        ELSE CAST(ISNULL(LP.STA_LANCTO_CPAGAR, '') AS NVARCHAR(20))
                    END AS status_titulo,
                    CAST(LP.DAT_VENC_CPAGAR AS DATE) AS data_vencimento,
                    CAST(LP.DAT_PAGTO_CPAGAR AS DATE) AS data_pagamento,
                    CAST(ISNULL(LP.VLR_LANCTO_CPAGAR, 0) AS FLOAT) AS valor_original,
                    CAST(ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) AS FLOAT) AS valor_liquido,
                    CAST(ISNULL(LP.VLR_LANCTO_PAGO, 0) AS FLOAT) AS valor_pago,
                    CASE
                        WHEN LP.STA_LANCTO_CPAGAR = 'AB' THEN
                            CASE
                                WHEN ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(LP.VLR_LANCTO_PAGO, 0) > 0
                                    THEN CAST(ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(LP.VLR_LANCTO_PAGO, 0) AS FLOAT)
                                ELSE CAST(ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) AS FLOAT)
                            END
                        ELSE 0.0
                    END AS saldo_aberto
                FROM LANCTOS_CPAGAR_GERAL LP WITH (NOLOCK)
                WHERE LP.COD_EMPRESA = %s
                  AND LP.COD_FILIAL = %s
                  AND LP.COD_NF_ENTRADA = %s
                  AND ISNULL(LP.STA_LANCTO_CPAGAR, '') NOT IN ('C', 'CA', 'CAN')
                ORDER BY LP.DAT_VENC_CPAGAR ASC, LP.NRO_LANCTO_CPAGAR ASC
            """
            fin_rows = sql_client.query(fin_sql, (cod_empresa, cod_filial, cod_nf), max_rows=200) or []

            items_sql = """
                SELECT
                    INF.COD_ITEM AS cod_item,
                    CAST(RTRIM(LTRIM(ISNULL(NULLIF(I.COD_BARRA_ITEM, ''), ISNULL(I.COD_ISBN_ITEM, '')))) AS NVARCHAR(100)) AS isbn,
                    CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(400)) AS titulo,
                    CAST(RTRIM(LTRIM(ISNULL(ED.NOM_FANTASIA, ISNULL(ED.NOM_EDITORA, '')))) AS NVARCHAR(250)) AS editora,
                    CAST(RTRIM(LTRIM(ISNULL(INF.COD_NATUREZA, ''))) AS NVARCHAR(20)) AS cfop,
                    CAST(ISNULL(INF.QTD_ITENS, 0) AS FLOAT) AS quantidade,
                    CAST(ISNULL(INF.VLR_BRUTO_ITEM, ISNULL(INF.VLR_LIQUIDO_ITEM, 0)) AS FLOAT) AS valor_bruto_unit,
                    CAST(ISNULL(INF.VLR_LIQUIDO_ITEM, 0) AS FLOAT) AS valor_liquido_unit
                FROM ITENS_NOTAS_FISCAIS INF WITH (NOLOCK)
                LEFT JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK) ON I.COD_ITEM = INF.COD_ITEM
                LEFT JOIN EDITORA ED WITH (NOLOCK) ON ED.COD_EDITORA = I.COD_EDITORA
                WHERE INF.COD_EMPRESA = %s AND INF.COD_FILIAL = %s AND INF.COD_NF_ENTRADA = %s
                ORDER BY I.NOM_ITEM ASC, INF.COD_ITEM ASC
            """
            item_rows = sql_client.query(items_sql, (cod_empresa, cod_filial, cod_nf), max_rows=2000) or []
            tipo_fin_label = "Contas a Pagar"

        titles_clean = []
        fin_total = 0.0
        fin_pago = 0.0
        fin_aberto = 0.0
        for fr in fin_rows:
            vl_liq = round(float(fr.get("valor_liquido") or 0.0), 2)
            vl_pg = round(float(fr.get("valor_pago") or 0.0), 2)
            vl_ab = round(float(fr.get("saldo_aberto") or 0.0), 2)
            fin_total += vl_liq
            fin_pago += vl_pg
            fin_aberto += vl_ab
            titles_clean.append(
                {
                    "nro_lancamento": int(fr.get("nro_lancamento") or 0),
                    "parcela_doc": str(fr.get("parcela_doc") or "").strip(),
                    "status_titulo": str(fr.get("status_titulo") or "").strip(),
                    "data_vencimento": _fmt_horus_date(fr.get("data_vencimento")),
                    "data_pagamento": _fmt_horus_date(fr.get("data_pagamento")),
                    "valor_original": round(float(fr.get("valor_original") or 0.0), 2),
                    "valor_liquido": vl_liq,
                    "valor_pago": vl_pg,
                    "saldo_aberto": vl_ab,
                }
            )

        items_clean = []
        tot_exemplares = 0
        tot_bruto_items = 0.0
        tot_liq_items = 0.0
        for ir in item_rows:
            qty = int(round(float(ir.get("quantidade") or 0)))
            v_bruto_u = round(float(ir.get("valor_bruto_unit") or 0.0), 2)
            v_liq_u = round(float(ir.get("valor_liquido_unit") or 0.0), 2)
            t_bruto = round(v_bruto_u * qty, 2)
            t_liq = round(v_liq_u * qty, 2)
            desc_pct = round(((t_bruto - t_liq) / t_bruto) * 100.0, 2) if t_bruto > 0 else 0.0
            tot_exemplares += qty
            tot_bruto_items += t_bruto
            tot_liq_items += t_liq
            items_clean.append(
                {
                    "cod_item": int(ir.get("cod_item") or 0),
                    "isbn": str(ir.get("isbn") or "").strip(),
                    "titulo": str(ir.get("titulo") or "").strip(),
                    "editora": str(ir.get("editora") or "").strip(),
                    "cfop": str(ir.get("cfop") or "").strip(),
                    "quantidade": qty,
                    "valor_bruto_unit": v_bruto_u,
                    "valor_liquido_unit": v_liq_u,
                    "desconto_pct": desc_pct,
                    "valor_total_bruto": t_bruto,
                    "valor_total_liquido": t_liq,
                }
            )

        return {
            "header": {
                "tipo_nota": tipo,
                "cod_nf": int(h.get("cod_nf") or cod_nf),
                "nro_nf": str(h.get("nro_nf") or "").strip(),
                "serie": str(h.get("serie") or "").strip(),
                "filial_nome": filial_nome,
                "data_emissao": _fmt_horus_date(h.get("data_emissao")),
                "data_recepcao": _fmt_horus_date(h.get("data_recepcao")),
                "situacao_nf": str(h.get("situacao_nf") or "ATIVA").strip(),
                "identificador_fiscal": str(h.get("identificador_fiscal") or "").strip(),
                "operacao_fiscal": str(h.get("operacao_fiscal") or "").strip(),
                "parametro_fiscal": str(h.get("parametro_fiscal") or "").strip(),
                "cfop": str(h.get("cfop") or "").strip(),
                "tipo_parceiro": str(h.get("tipo_parceiro") or "").strip(),
                "cod_parceiro": int(h.get("cod_parceiro") or 0),
                "parceiro_nome": str(h.get("parceiro_nome") or "").strip(),
                "parceiro_documento": str(h.get("parceiro_documento") or "").strip(),
                "volume_nf": int(h.get("volume_nf") or 0),
                "peso_bruto": round(float(h.get("peso_bruto") or 0.0), 2),
                "valor_bruto": round(float(h.get("valor_bruto") or 0.0), 2),
                "valor_desconto": round(float(h.get("valor_desconto") or 0.0), 2),
                "valor_frete": round(float(h.get("valor_frete") or 0.0), 2),
                "valor_liquido": round(float(h.get("valor_liquido") or 0.0), 2),
                "cod_pedido": int(h.get("cod_pedido") or 0),
                "chave_nfe": str(h.get("chave_nfe") or "").strip(),
                "observacao": str(h.get("observacao") or "").strip(),
            },
            "financial": {
                "gerou_financeiro": len(titles_clean) > 0,
                "tipo_financeiro": tipo_fin_label,
                "qtd_titulos": len(titles_clean),
                "valor_total": round(fin_total, 2),
                "valor_pago": round(fin_pago, 2),
                "saldo_aberto": round(fin_aberto, 2),
                "titles": titles_clean,
            },
            "items": items_clean,
            "items_summary": {
                "qtd_skus": len(items_clean),
                "qtd_exemplares": tot_exemplares,
                "total_bruto": round(tot_bruto_items, 2),
                "total_liquido": round(tot_liq_items, 2),
            },
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao carregar detalhes da nota fiscal no Horus: {exc}")


@router.get("/stock-locations")
def search_horus_stock_locations(
    q: str = Query(default="", max_length=80),
    company_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Lista locais de estoque reais (LOCAL_ESTOQUE) das filiais do seller para autocomplete de filtros."""
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    settings = _assert_feature_access(db, cid, is_master)

    if not settings.horus_sql_enabled:
        return {"locations": []}

    branches = _load_seller_branches(db, cid, settings, is_master=is_master, current_user=current_user)
    if not branches:
        return {"locations": []}

    branch_filter = " OR ".join(
        f"(COD_EMPRESA = {int(b['cod_empresa'])} AND COD_FILIAL = {int(b['cod_filial'])})"
        for b in branches
    )
    term = (q or "").strip()
    try:
        sql_client = HorusSQLClient(db, cid, pool_slot="dynamic_reports")
        if term:
            sql = f"""
                SELECT TOP 50
                    COD_LOCAL AS cod_local,
                    MAX(CAST(RTRIM(LTRIM(ISNULL(NOM_LOCAL, ''))) AS NVARCHAR(160))) AS nome
                FROM LOCAL_ESTOQUE WITH (NOLOCK)
                WHERE ({branch_filter})
                  AND (UPPER(ISNULL(NOM_LOCAL, '')) LIKE UPPER(%s) OR CAST(COD_LOCAL AS VARCHAR(20)) LIKE %s)
                GROUP BY COD_LOCAL
                ORDER BY MAX(NOM_LOCAL) ASC, COD_LOCAL ASC
            """
            like_val = f"%{term}%"
            rows = sql_client.query(sql, (like_val, like_val), max_rows=50)
        else:
            sql = f"""
                SELECT TOP 80
                    COD_LOCAL AS cod_local,
                    MAX(CAST(RTRIM(LTRIM(ISNULL(NOM_LOCAL, ''))) AS NVARCHAR(160))) AS nome
                FROM LOCAL_ESTOQUE WITH (NOLOCK)
                WHERE ({branch_filter})
                  AND RTRIM(LTRIM(ISNULL(NOM_LOCAL, ''))) <> ''
                GROUP BY COD_LOCAL
                ORDER BY MAX(NOM_LOCAL) ASC, COD_LOCAL ASC
            """
            rows = sql_client.query(sql, None, max_rows=80)
        locs = [
            {"cod_local": int(r["cod_local"]), "nome": str(r.get("nome") or "").strip()}
            for r in (rows or [])
            if str(r.get("nome") or "").strip()
        ]
        return {"locations": locs}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao consultar locais de estoque no Horus: {exc}")


@router.get("/publishers")
def search_horus_publishers(
    q: str = Query(default="", max_length=80),
    company_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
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
        raise HTTPException(status_code=502, detail=f"Falha ao consultar editoras no Horus: {exc}")


@router.get("/genres")
def search_horus_genres(
    q: str = Query(default="", max_length=80),
    company_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    _, is_master, _ = _extract_user_info(current_user)
    cid = _resolve_company_id(current_user, company_id)
    settings = _assert_feature_access(db, cid, is_master)

    if not settings.horus_sql_enabled:
        return {"genres": []}

    term = (q or "").strip()
    try:
        sql_client = HorusSQLClient(db, cid, pool_slot="dynamic_reports")
        if term:
            sql = """
                SELECT TOP 40
                    COD_GENERO AS cod_genero,
                    CAST(RTRIM(LTRIM(ISNULL(NOM_GENERO, ''))) AS NVARCHAR(200)) AS nome
                FROM TABELA_GENERO WITH (NOLOCK)
                WHERE UPPER(ISNULL(NOM_GENERO, '')) LIKE UPPER(%s)
                ORDER BY NOM_GENERO ASC
            """
            rows = sql_client.query(sql, (f"%{term}%",), max_rows=40)
        else:
            sql = """
                SELECT TOP 40
                    COD_GENERO AS cod_genero,
                    CAST(RTRIM(LTRIM(ISNULL(NOM_GENERO, ''))) AS NVARCHAR(200)) AS nome
                FROM TABELA_GENERO WITH (NOLOCK)
                WHERE RTRIM(LTRIM(ISNULL(NOM_GENERO, ''))) <> ''
                ORDER BY NOM_GENERO ASC
            """
            rows = sql_client.query(sql, None, max_rows=40)
        genres = [
            {"cod_genero": int(r["cod_genero"]), "nome": str(r.get("nome") or "").strip()}
            for r in (rows or [])
            if str(r.get("nome") or "").strip()
        ]
        return {"genres": genres}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao consultar gêneros no Horus: {exc}")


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
    allowed_topics = get_user_allowed_report_topics(current_user)
    if allowed_topics is not None:
        rows = [t for t in rows if t.dataset_id in allowed_topics]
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
    assert_report_topic_allowed(clean_spec.dataset_id, current_user)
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
    assert_report_topic_allowed(tpl.dataset_id, current_user)

    if payload.name is not None:
        tpl.name = payload.name.strip()
    if payload.description is not None:
        tpl.description = payload.description.strip() or None
    if payload.spec is not None:
        clean_spec = payload.spec.sanitize()
        assert_report_topic_allowed(clean_spec.dataset_id, current_user)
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
    assert_report_topic_allowed(tpl.dataset_id, current_user)

    db.delete(tpl)
    db.commit()
    return {"success": True, "deleted_id": template_id}
