"""
horus_dynamic_reports.py
------------------------
API do Módulo "Relatórios Dinâmicos Horus Direct + Copiloto IA (Gemini API)" — V2 Multi-Domínio:
  - Estoque, Preços & Custos Multi-Filial
  - Vendas Faturadas (Período, Produto, Editora, Cliente, Filial)
  - Fornecedores Cadastrados (CNPJ, Grupos, Prazos, Editoras)
  - Clientes & CNPJs (+ CNPJs das Filiais)
  - Contas a Receber (Saldo Devedor de Clientes)
  - Contas a Pagar (Saldo a Pagar a Fornecedores)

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
import logging
import os
import tempfile
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.core.dependencies import get_current_user
from app.core.horus_report_compilers import (
    MAX_EXPORT_XLSX_ROWS,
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
from app.db.session import get_db
from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError
from app.models.company_settings import CompanySettings
from app.models.horus_dynamic_report import HorusReportRun, HorusReportTemplate
from app.models.seller_branch import SellerBranch

logger = logging.getLogger("cronuz.horus_dynamic_reports")

router = APIRouter(prefix="/horus-direct/reports", tags=["horus-dynamic-reports"])

BRT_TZ = timezone(timedelta(hours=-3))
EXPORT_FETCH_CHUNK = 2000


def _safe_unlink(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.unlink(path)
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
        "metric_2": int(round(float(summary_row.get("metric_2") or 0))),
        "metric_2_pct": round(float(summary_row.get("metric_2") or 0.0), 2),
        "metric_2_money": round(float(summary_row.get("metric_2") or 0.0), 2),
        "metric_3": round(float(summary_row.get("metric_3") or 0.0), 2),
        "metric_4": round(float(summary_row.get("metric_4") or 0.0), 2),
    }
    cards: List[Dict[str, Any]] = []
    for title, val_key, val_type, sub_label, sub_key in ds["kpi_labels"]:
        sub_val = raw.get(sub_key) if sub_key else None
        sub_type = "percent" if sub_key == "metric_2_pct" else ("currency" if sub_key == "metric_2_money" else "integer")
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
        "date_range",
        "client_scope",
        "fin_status",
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

    branches = _load_seller_branches(db, cid, settings, is_master=is_master)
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

    datasets_payload: Dict[str, Any] = {}
    for ds_id, ds in DATASETS.items():
        datasets_payload[ds_id] = {
            "id": ds["id"],
            "label": ds["label"],
            "short_label": ds["short_label"],
            "description": ds["description"],
            "requires_date_range": ds["requires_date_range"],
            "supports_date_range": ds["supports_date_range"],
            "supports_branches": ds["supports_branches"],
            "default_group_by": ds["default_group_by"],
            "default_spec": make_default_spec_for_dataset(ds_id).model_dump(),
            "fields": list(ds["fields"].values()),
            "group_modes": ds["group_modes"],
            "default_columns_by_group": ds["default_columns_by_group"],
        }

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
            "dataset_order": [
                "estoque_produtos",
                "vendas_faturamento",
                "fornecedores_cadastro",
                "clientes_cnpj",
                "financeiro_receber",
                "financeiro_pagar",
            ],
            "operators": FILTER_OPERATORS,
            "system_presets": get_system_presets(),
        },
        "templates": templates,
        "quota": _sanitize_quota_for_role(quota_status, is_master),
        "roadmap_note": "Domínios ativos: Estoque, Vendas, Fornecedores, Clientes/CNPJs, Contas a Receber e Contas a Pagar. Relatórios por Contrato de Consignação entrarão após homologação dedicada.",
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
    branches = _load_seller_branches(db, cid, settings, is_master=is_master)

    base_spec = (payload.current_spec or make_default_spec_for_dataset("estoque_produtos")).sanitize()
    answered_steps = list(payload.answered_steps or [])

    # 1. Clique em opção guiada (0 chamadas na IA!)
    if payload.quick_answer is not None:
        new_spec, new_steps, ack = apply_quick_answer(
            base_spec,
            answered_steps,
            payload.quick_answer.step,
            payload.quick_answer.value,
        )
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
            "assistant_message": "Olá! Peça relatórios de Estoque, Vendas, Fornecedores, Clientes/CNPJs, Contas a Receber ou Contas a Pagar — vou montar com você passo a passo.",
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

    branches = _load_seller_branches(db, cid, settings, is_master=is_master)
    spec = payload.spec.sanitize()
    target_branches = [b for b in branches if int(b["id"]) in spec.branch_ids] if spec.branch_ids else branches
    if not target_branches:
        raise HTTPException(status_code=400, detail="Nenhuma das filiais selecionadas foi encontrada.")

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
        raise HTTPException(status_code=400, detail=f"Configuração Horus SQL Direct incompleta: {cfg_err}")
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
        raise HTTPException(status_code=502, detail=err_msg)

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

    branches = _load_seller_branches(db, cid, settings, is_master=is_master)
    spec = payload.spec.sanitize()
    target_branches = [b for b in branches if int(b["id"]) in spec.branch_ids] if spec.branch_ids else branches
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

    branches = _load_seller_branches(db, cid, settings, is_master=is_master)
    spec = payload.spec.sanitize()
    target_branches = [b for b in branches if int(b["id"]) in spec.branch_ids] if spec.branch_ids else branches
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
                        if ds_fields[c]["type"] in ("currency", "percent"):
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
