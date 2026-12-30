"""
horus_pdv_pricing.py
--------------------
Módulo Horus Direct — Precificação Direta de PDV (/horus-direct/precificacao-pdv).

Permite gerenciar descontos e acréscimos diretamente nas tabelas oficiais do PDV no Horus ERP:
  - NF_SERIEPARAM_DESC (Descontos por PDV: PK COD_EMPRESA, COD_FILIAL, COD_LOCAL, STA_DESC, COD_DESC, COD_PDV)
  - NF_SERIEPARAM_ASC  (Acréscimos por PDV: COD_EMPRESA, COD_FILIAL, COD_PDV, STA, CODIGO — sem PK nativa, upsert transacional seguro)
  - ITENS_ESTPRECO_ATUAL (Preço de capa vigente)
  - TABELA_SALDO_ITENS_GERAL (Custo médio e saldo por Empresa/Filial)
  - NF_SERIEPARAM_PDV + CONFIGURACAO_PDVE (PDVs filtrados estritamente pelas filiais em cmp_seller_branch)

Regra Matemática Oficial validada no Horus (PRECO_ASC / PRECO_PROMO_EF / NF_SERIE_ITENS):
  1. Acréscimo (NF_SERIEPARAM_ASC, precedência ITEM > TIPO > EDIT > 0):
       P_base_pdv = round(VLR_CAPA * (1 + acresc_pct / 100), 2)
  2. Desconto (NF_SERIEPARAM_DESC, precedência ITEM > TIPO > EDIT > GENE > 0) aplicado SOBRE P_base_pdv:
       P_final = round(P_base_pdv * (1 - desc_pct / 100), 2)
  3. Cálculo reverso para obedecer Preço Final desejado (P_alvo) em cada PDV:
       - Se P_alvo <= P_base_pdv:
           desc_pct = round((1 - P_alvo / P_base_pdv) * 100, 4)
       - Se P_alvo > P_base_pdv:
           Alerta de valor acima da capa/base e (quando confirmado) grava acréscimo em NF_SERIEPARAM_ASC (STA='ITEM')
           com asc_pct = round(((P_alvo / VLR_CAPA) - 1) * 100, 4), neutralizando eventual desconto herdado.

Segurança e Auditoria:
  - Todo job grava PRIMEIRO o snapshot completo de BACKUP no PostgreSQL (horus_pdv_pricing_batch.backup_snapshot)
    antes de qualquer escrita no Horus, permitindo restauração (rollback) em 1 clique.
  - Execução em background com barra de progresso em tempo real e validação pós-gravação no Horus.
  - Vigência sem data definida grava automaticamente até 31/12/2055 (2055-12-31 00:00:00).
"""

import csv
import io
import logging
import math
import re
import threading
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Set, Tuple

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.db.session import SessionLocal, get_db
from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError
from app.models.company_settings import CompanySettings
from app.models.horus_pdv_pricing import HorusPdvPricingBatch
from app.models.seller_branch import SellerBranch

router = APIRouter(prefix="/horus-pdv-pricing", tags=["Horus Direct - Precificação de PDV"])
log = logging.getLogger(__name__)

MAX_SPREADSHEET_BYTES = 10 * 1024 * 1024  # 10 MB (Regra Mandatória AGENTS.md)
MAX_SPREADSHEET_ROWS = 25000
BRT_TZ = timezone(timedelta(hours=-3))
NO_EXPIRATION_DATETIME = datetime(2055, 12, 31, 0, 0, 0)
NO_EXPIRATION_SQL_STR = "2055-12-31 00:00:00"


# ── Helpers de Segurança, Formatação e Matemática ─────────────────────────────

def _now_brt() -> datetime:
    return datetime.now(BRT_TZ)


def _fmt_dt_brt(dt: Optional[datetime]) -> Optional[str]:
    if not dt:
        return None
    if dt.tzinfo is None:
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    return dt.astimezone(BRT_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _fmt_date_iso(dt: Optional[Any]) -> Optional[str]:
    if not dt:
        return None
    if isinstance(dt, datetime):
        return dt.strftime("%Y-%m-%d")
    if isinstance(dt, date):
        return dt.strftime("%Y-%m-%d")
    s = str(dt).strip()
    return s[:10] if len(s) >= 10 else s


def _round2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _round4(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _to_dec(val: Any, default: str = "0") -> Decimal:
    if val is None:
        return Decimal(default)
    if isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val))
    except Exception:
        return Decimal(default)


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    try:
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def _norm_text(s: Any) -> str:
    if s is None:
        return ""
    txt = unicodedata.normalize("NFKD", str(s))
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", txt).strip().lower()


def _clean_isbn(raw: Any) -> str:
    if raw is None:
        return ""
    if isinstance(raw, float):
        if math.isnan(raw) or math.isinf(raw):
            return ""
        s = f"{raw:.0f}"
    elif isinstance(raw, int):
        s = str(raw)
    else:
        s = str(raw).strip()
        if re.match(r"^\d+([.,]\d+)?[eE][+-]?\d+$", s):
            try:
                s = f"{float(s.replace(',', '.')):.0f}"
            except Exception:
                pass
    return re.sub(r"[^0-9Xx]", "", s).upper()


def _parse_br_us_number(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        if isinstance(raw, float) and (math.isnan(raw) or math.isinf(raw)):
            return None
        return float(raw)
    if isinstance(raw, Decimal):
        return float(raw)
    s = str(raw).strip()
    if not s or s in ("-", "--", "R$-", "R$ -", "null", "None", "N/A"):
        return None
    s = s.replace("R$", "").replace("%", "").replace(" ", "").strip()
    if not s:
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        v = float(s)
        return None if (math.isnan(v) or math.isinf(v)) else v
    except Exception:
        return None


def _horus_user_tag(current_user: Any) -> str:
    raw = getattr(current_user, "email", None) or getattr(current_user, "name", None) or "CRONUZ"
    tag = re.sub(r"[^a-zA-Z0-9._-]", "", str(raw).split("@")[0]).upper()[:20]
    return tag or "CRONUZ"


def _format_horus_error(stage: str, exc: Exception, wrote_to_horus: bool = False) -> str:
    raw = str(exc or "").strip()
    low = raw.lower()
    safety = (
        "Backup pré-execução preservado no Histórico — verifique o lote antes de repetir ou utilize 'Restaurar Backup'."
        if wrote_to_horus
        else "Operação segura: nenhum dado foi alterado no Horus."
    )
    if any(k in low for k in ("timed out", "timeout", "110:", "read timeout")):
        return f"Tempo limite excedido ao {stage}: o SQL Server do Horus demorou para responder. {safety} [Detalhe: {raw[:220]}]"
    if any(k in low for k in ("connection refused", "cannot connect", "broken pipe", "socket", "network", "unreachable")):
        return f"Falha de conexão com o SQL Server do Horus ao {stage}. Verifique a conectividade do servidor Horus. {safety} [Detalhe: {raw[:220]}]"
    if any(k in low for k in ("login failed", "permission denied", "select permission", "insert permission", "update permission", "delete permission")):
        return f"Acesso/permissão recusada no SQL Server do Horus ao {stage}. Verifique as permissões do usuário SQL. {safety} [Detalhe: {raw[:220]}]"
    return f"Erro ao {stage}: {raw[:260]}. {safety}"


def _resolve_company_id(current_user: Any, company_id: Optional[int] = None) -> int:
    user_type = str(getattr(current_user, "type", "") or "").upper()
    if user_type == "MASTER" or user_type.endswith("MASTER"):
        if company_id:
            return int(company_id)
        if getattr(current_user, "company_id", None):
            return int(current_user.company_id)
        raise HTTPException(status_code=400, detail="Informe company_id para operar como Master.")
    if not getattr(current_user, "company_id", None):
        raise HTTPException(status_code=403, detail="Usuário sem empresa vinculada.")
    if company_id and int(company_id) != int(current_user.company_id):
        raise HTTPException(status_code=403, detail="Acesso negado a outra empresa.")
    return int(current_user.company_id)


def _ensure_feature_enabled(db: Session, current_user: Any, company_id: int) -> CompanySettings:
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    if not settings or not settings.horus_sql_enabled:
        raise HTTPException(status_code=403, detail="Horus SQL Direct não está habilitado para esta empresa.")
    user_type = str(getattr(current_user, "type", "") or "").upper()
    is_master = user_type == "MASTER" or user_type.endswith("MASTER")
    if not is_master and not getattr(settings, "horus_sql_feature_precificacao_pdv", False):
        raise HTTPException(
            status_code=403,
            detail="O módulo Precificação Direta de PDV (Horus Direct) não está habilitado para esta empresa.",
        )
    return settings


def _get_allowed_branch_pairs(
    db: Session, company_id: int, settings: CompanySettings
) -> Tuple[List[Dict[str, Any]], List[Tuple[int, int]]]:
    branches = (
        db.query(SellerBranch)
        .filter(SellerBranch.company_id == company_id, SellerBranch.active == True)
        .order_by(SellerBranch.id.asc())
        .all()
    )
    branch_list: List[Dict[str, Any]] = []
    pairs: List[Tuple[int, int]] = []
    seen: Set[Tuple[int, int]] = set()
    for b in branches:
        try:
            emp = int(str(b.cod_empresa).strip())
            fil = int(str(b.cod_filial).strip())
        except Exception:
            continue
        branch_list.append({
            "id": b.id,
            "nome": b.nome,
            "cnpj": b.cnpj,
            "cod_empresa": emp,
            "cod_filial": fil,
            "cod_local": int(str(b.cod_local).strip()) if b.cod_local and str(b.cod_local).strip().isdigit() else None,
            "uf": b.uf,
        })
        if (emp, fil) not in seen:
            seen.add((emp, fil))
            pairs.append((emp, fil))

    if not pairs:
        try:
            emp = int(str(settings.horus_sql_cod_empresa or "1").strip())
            fil = int(str(settings.horus_sql_cod_filial or "1").strip())
            pairs.append((emp, fil))
            branch_list.append({
                "id": 0,
                "nome": f"Filial Padrão ({emp}/{fil})",
                "cnpj": None,
                "cod_empresa": emp,
                "cod_filial": fil,
                "cod_local": None,
                "uf": "SP",
            })
        except Exception:
            pass
    return branch_list, pairs


def _resolve_expiration(expiration_mode: str, expiration_date_str: Optional[str]) -> Tuple[str, datetime, str]:
    mode = str(expiration_mode or "NO_EXPIRATION").strip().upper()
    if mode == "DATE":
        if not expiration_date_str or not str(expiration_date_str).strip():
            raise HTTPException(
                status_code=422,
                detail="Informe a data de vencimento da política (ou marque 'Sem data de vencimento' para aplicar até 31/12/2055).",
            )
        raw = str(expiration_date_str).strip()[:10]
        try:
            dt_naive = datetime.strptime(raw, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(
                status_code=422,
                detail=f"Data de vencimento inválida ('{expiration_date_str}'). Utilize o formato YYYY-MM-DD.",
            )
        return "DATE", dt_naive.replace(tzinfo=BRT_TZ), dt_naive.strftime("%Y-%m-%d 00:00:00")
    return "NO_EXPIRATION", NO_EXPIRATION_DATETIME.replace(tzinfo=BRT_TZ), NO_EXPIRATION_SQL_STR


def _is_policy_active(venc_dt: Any, now_naive: datetime) -> bool:
    if venc_dt is None:
        return True
    if isinstance(venc_dt, datetime):
        dt = venc_dt.replace(tzinfo=None)
        return dt >= now_naive
    if isinstance(venc_dt, date):
        return datetime(venc_dt.year, venc_dt.month, venc_dt.day) >= now_naive
    try:
        s = str(venc_dt).strip()[:10]
        dt = datetime.strptime(s, "%Y-%m-%d")
        return dt >= now_naive
    except Exception:
        return True


# ── Consultas Horus SQL Server (PDVs, Taxonomia, Políticas e Preços) ──────────

def _fetch_horus_pricing_pdvs(
    client: HorusSQLClient,
    branch_pairs: List[Tuple[int, int]],
    branch_name_map: Dict[Tuple[int, int], str],
) -> List[Dict[str, Any]]:
    """
    Lista todos os PDVs de NF_SERIEPARAM_PDV pertencentes às empresas/filiais do seller,
    enriquecidos com nome da filial, local de estoque, nome do PDVE e contagem de políticas ativas
    de desconto (NF_SERIEPARAM_DESC) e acréscimo (NF_SERIEPARAM_ASC).
    """
    if not branch_pairs:
        return []
    conds = " OR ".join(f"(p.COD_EMPRESA = {int(e)} AND p.COD_FILIAL = {int(f)})" for e, f in branch_pairs)
    sql = f"""
        SELECT
            p.COD_EMPRESA,
            p.COD_FILIAL,
            p.COD_PDV,
            p.DESC_PDV,
            p.COD_LOCAL,
            p.NF_SERIEPARAM,
            fg.NOM_FILIAL,
            lg.NOM_LOCAL,
            (SELECT TOP 1 c.NOM_PDVE
               FROM CONFIGURACAO_PDVE c WITH (NOLOCK)
              WHERE c.COD_EMPRESA = p.COD_EMPRESA
                AND c.COD_FILIAL = p.COD_FILIAL
                AND c.NF_SERIEPARAM = p.COD_PDV
              ORDER BY c.COD_PDVE ASC) AS NOM_PDVE,
            (SELECT COUNT(*)
               FROM NF_SERIEPARAM_DESC d WITH (NOLOCK)
              WHERE d.COD_EMPRESA = p.COD_EMPRESA
                AND d.COD_FILIAL = p.COD_FILIAL
                AND d.COD_PDV = p.COD_PDV
                AND (d.DAT_VENC_POLITICADESC IS NULL OR d.DAT_VENC_POLITICADESC >= GETDATE())) AS ACTIVE_DESC_COUNT,
            (SELECT COUNT(*)
               FROM NF_SERIEPARAM_DESC d WITH (NOLOCK)
              WHERE d.COD_EMPRESA = p.COD_EMPRESA
                AND d.COD_FILIAL = p.COD_FILIAL
                AND d.COD_PDV = p.COD_PDV) AS TOTAL_DESC_COUNT,
            (SELECT COUNT(*)
               FROM NF_SERIEPARAM_ASC a WITH (NOLOCK)
              WHERE a.COD_EMPRESA = p.COD_EMPRESA
                AND a.COD_FILIAL = p.COD_FILIAL
                AND a.COD_PDV = p.COD_PDV
                AND (a.DAT_VENC_POLITICA IS NULL OR a.DAT_VENC_POLITICA >= GETDATE())) AS ACTIVE_ASC_COUNT,
            (SELECT COUNT(*)
               FROM NF_SERIEPARAM_ASC a WITH (NOLOCK)
              WHERE a.COD_EMPRESA = p.COD_EMPRESA
                AND a.COD_FILIAL = p.COD_FILIAL
                AND a.COD_PDV = p.COD_PDV) AS TOTAL_ASC_COUNT
        FROM NF_SERIEPARAM_PDV p WITH (NOLOCK)
        LEFT JOIN FILIAL_GERAL fg WITH (NOLOCK)
          ON fg.COD_EMPRESA = p.COD_EMPRESA AND fg.COD_FILIAL = p.COD_FILIAL
        LEFT JOIN LOCAL_ESTOQUE_GERAL lg WITH (NOLOCK)
          ON lg.COD_EMPRESA = p.COD_EMPRESA AND lg.COD_FILIAL = p.COD_FILIAL AND lg.COD_LOCAL = p.COD_LOCAL
        WHERE ({conds})
        ORDER BY p.COD_EMPRESA ASC, p.COD_FILIAL ASC, p.COD_PDV ASC
    """
    rows = client.query(sql, max_rows=500)
    out: List[Dict[str, Any]] = []
    for r in rows:
        emp = int(r["COD_EMPRESA"])
        fil = int(r["COD_FILIAL"])
        cod_pdv = int(r["COD_PDV"])
        cod_local = int(r["COD_LOCAL"]) if r.get("COD_LOCAL") is not None else None
        desc_pdv = (r.get("DESC_PDV") or "").strip()
        nom_pdve = (r.get("NOM_PDVE") or "").strip()
        out.append({
            "key": f"{emp}:{fil}:{cod_pdv}",
            "cod_empresa": emp,
            "cod_filial": fil,
            "cod_pdv": cod_pdv,
            "cod_local": cod_local,
            "desc_pdv": desc_pdv or nom_pdve or f"PDV {cod_pdv}",
            "nom_pdve": nom_pdve or desc_pdv,
            "nom_filial": branch_name_map.get((emp, fil)) or (r.get("NOM_FILIAL") or f"Filial {emp}/{fil}").strip(),
            "horus_nom_filial": (r.get("NOM_FILIAL") or "").strip(),
            "nom_local": (r.get("NOM_LOCAL") or "").strip(),
            "active_desc_count": int(r.get("ACTIVE_DESC_COUNT") or 0),
            "total_desc_count": int(r.get("TOTAL_DESC_COUNT") or 0),
            "active_asc_count": int(r.get("ACTIVE_ASC_COUNT") or 0),
            "total_asc_count": int(r.get("TOTAL_ASC_COUNT") or 0),
            "ready": cod_local is not None,
        })
    return out


def _validate_target_pdvs(
    requested_pdvs: List[Dict[str, Any]],
    allowed_pdvs: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    allowed_map = {(p["cod_empresa"], p["cod_filial"], p["cod_pdv"]): p for p in allowed_pdvs}
    resolved: List[Dict[str, Any]] = []
    seen: Set[Tuple[int, int, int]] = set()
    for p in requested_pdvs:
        key = (int(p["cod_empresa"]), int(p["cod_filial"]), int(p["cod_pdv"]))
        if key in seen:
            continue
        info = allowed_map.get(key)
        if not info:
            raise HTTPException(
                status_code=403,
                detail=f"PDV {key[2]} (Empresa {key[0]} / Filial {key[1]}) não pertence às filiais autorizadas deste seller.",
            )
        if info.get("cod_local") is None:
            raise HTTPException(
                status_code=400,
                detail=f"O PDV {info['desc_pdv']} (#{info['cod_pdv']}) não possui COD_LOCAL configurado em NF_SERIEPARAM_PDV no Horus.",
            )
        seen.add(key)
        resolved.append(info)
    if not resolved:
        raise HTTPException(status_code=422, detail="Selecione ao menos um PDV de destino.")
    return resolved


def _load_active_rules_for_pdvs(
    client: HorusSQLClient,
    pdvs: List[Dict[str, Any]],
    item_codes: Optional[List[int]] = None,
) -> Tuple[Dict[Tuple[int, int, int], Dict[str, Dict[int, Dict[str, Any]]]], Dict[Tuple[int, int, int], Dict[str, Dict[int, Dict[str, Any]]]]]:
    """
    Carrega em lote as regras ATIVAS (DAT_VENC >= hoje ou NULL) de NF_SERIEPARAM_DESC e NF_SERIEPARAM_ASC
    para um conjunto de PDVs.
    Retorna:
      desc_map[(emp, fil, pdv)][sta_desc][cod_desc] = {vlr, venc, prioridade, cod_local}
      asc_map[(emp, fil, pdv)][sta][codigo]         = {vlr, venc}
    Se `item_codes` for passado, carrega regras não-ITEM (EDIT, TIPO, GENE) + somente os ITEMs informados (alta performance!).
    """
    desc_map: Dict[Tuple[int, int, int], Dict[str, Dict[int, Dict[str, Any]]]] = {}
    asc_map: Dict[Tuple[int, int, int], Dict[str, Dict[int, Dict[str, Any]]]] = {}
    if not pdvs:
        return desc_map, asc_map

    pdv_cond = " OR ".join(
        f"(COD_EMPRESA = {int(p['cod_empresa'])} AND COD_FILIAL = {int(p['cod_filial'])} AND COD_PDV = {int(p['cod_pdv'])})"
        for p in pdvs
    )

    # 1. Regras não-ITEM (EDIT, TIPO, GENE) — sempre muito poucas linhas, traz todas ativas
    non_item_desc = client.query(
        f"""
        SELECT COD_EMPRESA, COD_FILIAL, COD_LOCAL, COD_PDV, STA_DESC, COD_DESC, VLR_DESCONTO, PRIORIDADE, DAT_VENC_POLITICADESC
        FROM NF_SERIEPARAM_DESC WITH (NOLOCK)
        WHERE ({pdv_cond})
          AND RTRIM(LTRIM(UPPER(STA_DESC))) <> 'ITEM'
          AND (DAT_VENC_POLITICADESC IS NULL OR DAT_VENC_POLITICADESC >= CONVERT(DATE, GETDATE()))
        """,
        max_rows=50000,
    )
    non_item_asc = client.query(
        f"""
        SELECT COD_EMPRESA, COD_FILIAL, COD_PDV, STA, CODIGO, VLR_ACRESCIMO, DAT_VENC_POLITICA
        FROM NF_SERIEPARAM_ASC WITH (NOLOCK)
        WHERE ({pdv_cond})
          AND RTRIM(LTRIM(UPPER(STA))) <> 'ITEM'
          AND (DAT_VENC_POLITICA IS NULL OR DAT_VENC_POLITICA >= CONVERT(DATE, GETDATE()))
        """,
        max_rows=50000,
    )

    def _put_desc(rows: List[Dict[str, Any]]) -> None:
        for r in rows:
            k = (int(r["COD_EMPRESA"]), int(r["COD_FILIAL"]), int(r["COD_PDV"]))
            sta = str(r.get("STA_DESC") or "").strip().upper()
            cod = int(r["COD_DESC"])
            desc_map.setdefault(k, {}).setdefault(sta, {})[cod] = {
                "vlr": _to_dec(r.get("VLR_DESCONTO")),
                "venc": _fmt_date_iso(r.get("DAT_VENC_POLITICADESC")),
                "prioridade": int(r.get("PRIORIDADE") or 0),
                "cod_local": int(r["COD_LOCAL"]),
            }

    def _put_asc(rows: List[Dict[str, Any]]) -> None:
        for r in rows:
            k = (int(r["COD_EMPRESA"]), int(r["COD_FILIAL"]), int(r["COD_PDV"]))
            sta = str(r.get("STA") or "").strip().upper()
            cod = int(r["CODIGO"])
            asc_map.setdefault(k, {}).setdefault(sta, {})[cod] = {
                "vlr": _to_dec(r.get("VLR_ACRESCIMO")),
                "venc": _fmt_date_iso(r.get("DAT_VENC_POLITICA")),
            }

    _put_desc(non_item_desc)
    _put_asc(non_item_asc)

    # 2. Regras por ITEM (em chunks de 400 para evitar IN gigante no SQL Server)
    if item_codes:
        clean_ids = sorted({int(i) for i in item_codes if i is not None})
        chunk_size = 400
        for idx in range(0, len(clean_ids), chunk_size):
            chunk = clean_ids[idx:idx + chunk_size]
            in_str = ",".join(str(x) for x in chunk)
            item_desc = client.query(
                f"""
                SELECT COD_EMPRESA, COD_FILIAL, COD_LOCAL, COD_PDV, STA_DESC, COD_DESC, VLR_DESCONTO, PRIORIDADE, DAT_VENC_POLITICADESC
                FROM NF_SERIEPARAM_DESC WITH (NOLOCK)
                WHERE ({pdv_cond})
                  AND RTRIM(LTRIM(UPPER(STA_DESC))) = 'ITEM'
                  AND COD_DESC IN ({in_str})
                  AND (DAT_VENC_POLITICADESC IS NULL OR DAT_VENC_POLITICADESC >= CONVERT(DATE, GETDATE()))
                """,
                max_rows=100000,
            )
            item_asc = client.query(
                f"""
                SELECT COD_EMPRESA, COD_FILIAL, COD_PDV, STA, CODIGO, VLR_ACRESCIMO, DAT_VENC_POLITICA
                FROM NF_SERIEPARAM_ASC WITH (NOLOCK)
                WHERE ({pdv_cond})
                  AND RTRIM(LTRIM(UPPER(STA))) = 'ITEM'
                  AND CODIGO IN ({in_str})
                  AND (DAT_VENC_POLITICA IS NULL OR DAT_VENC_POLITICA >= CONVERT(DATE, GETDATE()))
                """,
                max_rows=100000,
            )
            _put_desc(item_desc)
            _put_asc(item_asc)

    return desc_map, asc_map


def _resolve_item_rules_on_pdv(
    pdv_key: Tuple[int, int, int],
    cod_item: int,
    cod_tipo: Optional[int],
    cod_editora: Optional[int],
    desc_map: Dict[Tuple[int, int, int], Dict[str, Dict[int, Dict[str, Any]]]],
    asc_map: Dict[Tuple[int, int, int], Dict[str, Dict[int, Dict[str, Any]]]],
) -> Dict[str, Any]:
    """
    Resolve precedência exata do Horus PDV:
      Acréscimo (NF_SERIEPARAM_ASC):  ITEM > TIPO > EDIT > 0
      Desconto  (NF_SERIEPARAM_DESC): ITEM > TIPO > EDIT > GENE > 0
    Também retorna separadamente as regras herdadas (sem ITEM) para o cálculo reverso limpo.
    """
    p_asc = asc_map.get(pdv_key, {})
    p_desc = desc_map.get(pdv_key, {})

    # Acréscimo herdado (TIPO > EDIT)
    inh_asc_rule = None
    inh_asc_scope = None
    if cod_tipo is not None and cod_tipo in p_asc.get("TIPO", {}):
        inh_asc_rule = p_asc["TIPO"][cod_tipo]
        inh_asc_scope = "TIPO"
    elif cod_editora is not None and cod_editora in p_asc.get("EDIT", {}):
        inh_asc_rule = p_asc["EDIT"][cod_editora]
        inh_asc_scope = "EDIT"

    item_asc_rule = p_asc.get("ITEM", {}).get(cod_item)
    if item_asc_rule is not None:
        eff_asc_pct = item_asc_rule["vlr"]
        eff_asc_scope = "ITEM"
        eff_asc_venc = item_asc_rule["venc"]
    elif inh_asc_rule is not None:
        eff_asc_pct = inh_asc_rule["vlr"]
        eff_asc_scope = inh_asc_scope
        eff_asc_venc = inh_asc_rule["venc"]
    else:
        eff_asc_pct = Decimal("0")
        eff_asc_scope = None
        eff_asc_venc = None

    # Desconto herdado (TIPO > EDIT > GENE)
    inh_desc_rule = None
    inh_desc_scope = None
    if cod_tipo is not None and cod_tipo in p_desc.get("TIPO", {}):
        inh_desc_rule = p_desc["TIPO"][cod_tipo]
        inh_desc_scope = "TIPO"
    elif cod_editora is not None and cod_editora in p_desc.get("EDIT", {}):
        inh_desc_rule = p_desc["EDIT"][cod_editora]
        inh_desc_scope = "EDIT"
    elif p_desc.get("GENE"):
        first_gene = next(iter(p_desc["GENE"].values()))
        inh_desc_rule = first_gene
        inh_desc_scope = "GENE"

    item_desc_rule = p_desc.get("ITEM", {}).get(cod_item)
    if item_desc_rule is not None:
        eff_desc_pct = item_desc_rule["vlr"]
        eff_desc_scope = "ITEM"
        eff_desc_venc = item_desc_rule["venc"]
    elif inh_desc_rule is not None:
        eff_desc_pct = inh_desc_rule["vlr"]
        eff_desc_scope = inh_desc_scope
        eff_desc_venc = inh_desc_rule["venc"]
    else:
        eff_desc_pct = Decimal("0")
        eff_desc_scope = None
        eff_desc_venc = None

    return {
        "eff_asc_pct": eff_asc_pct,
        "eff_asc_scope": eff_asc_scope,
        "eff_asc_venc": eff_asc_venc,
        "inh_asc_pct": inh_asc_rule["vlr"] if inh_asc_rule else Decimal("0"),
        "inh_asc_scope": inh_asc_scope,
        "has_item_asc": item_asc_rule is not None,
        "eff_desc_pct": eff_desc_pct,
        "eff_desc_scope": eff_desc_scope,
        "eff_desc_venc": eff_desc_venc,
        "inh_desc_pct": inh_desc_rule["vlr"] if inh_desc_rule else Decimal("0"),
        "inh_desc_scope": inh_desc_scope,
        "has_item_desc": item_desc_rule is not None,
    }


def _compute_item_pricing_for_pdv(
    vlr_capa: Decimal,
    custo_medio: Decimal,
    rules: Dict[str, Any],
    target_price: Optional[Decimal] = None,
    discount_pct: Optional[Decimal] = None,
    markup_pct: Optional[Decimal] = None,
    ignore_inherited_markup: bool = False,
) -> Dict[str, Any]:
    """
    Calcula exatamente o que deve ser gravado em NF_SERIEPARAM_DESC e NF_SERIEPARAM_ASC
    para um item em um PDV específico, obedecendo o valor final desejado mesmo quando o PDV
    possui acréscimo (NF_SERIEPARAM_ASC) ativo.
    """
    inh_asc = Decimal("0") if ignore_inherited_markup else _to_dec(rules["inh_asc_pct"])
    inh_desc = _to_dec(rules["inh_desc_pct"])

    base_inherited = _round2(vlr_capa * (Decimal("1") + inh_asc / Decimal("100")))
    cur_base = _round2(vlr_capa * (Decimal("1") + _to_dec(rules["eff_asc_pct"]) / Decimal("100")))
    cur_final = _round2(cur_base * (Decimal("1") - _to_dec(rules["eff_desc_pct"]) / Decimal("100")))

    if vlr_capa <= Decimal("0"):
        return {
            "error": "Item sem preço de capa vigente (VLR_CAPA <= 0) em ITENS_ESTPRECO_ATUAL.",
            "current_base": float(cur_base),
            "current_final": float(cur_final),
        }

    # Determina o preço alvo final se usuário informou % desconto ou % acréscimo direto
    resolved_target: Optional[Decimal] = None
    if target_price is not None:
        resolved_target = _round2(target_price)
    elif markup_pct is not None:
        resolved_target = _round2(vlr_capa * (Decimal("1") + markup_pct / Decimal("100")))
    elif discount_pct is not None:
        # Desconto informado sobre o preço de capa (valor final desejado = capa * (1 - d%))
        resolved_target = _round2(vlr_capa * (Decimal("1") - discount_pct / Decimal("100")))

    if resolved_target is None or resolved_target <= Decimal("0"):
        return {
            "error": "Informe um preço final válido (> R$ 0,00) ou percentual válido.",
            "current_base": float(cur_base),
            "current_final": float(cur_final),
        }

    above_capa_alert = resolved_target > vlr_capa
    above_base_alert = resolved_target > base_inherited
    below_cost_alert = custo_medio > Decimal("0") and resolved_target < custo_medio

    # ── Caso 1: Preço Alvo <= Preço Base do PDV (resolve via Desconto em NF_SERIEPARAM_DESC) ──
    if not above_base_alert:
        calc_desc = _round4((Decimal("1") - (resolved_target / base_inherited)) * Decimal("100"))
        if calc_desc < Decimal("0"):
            calc_desc = Decimal("0")
        if calc_desc > Decimal("99.9999"):
            calc_desc = Decimal("99.9999")
        simulated_final = _round2(base_inherited * (Decimal("1") - calc_desc / Decimal("100")))

        # Ações exatas no Horus:
        # - Se existia acréscimo de ITEM (que mudaria a base), removemos para respeitar base_inherited
        asc_action = "DELETE_ITEM" if rules["has_item_asc"] else "KEEP"
        if calc_desc > Decimal("0"):
            desc_action = "UPSERT_ITEM"
        elif inh_desc > Decimal("0"):
            # Precisa gravar 0% como ITEM para sobrescrever desconto herdado de EDIT/TIPO/GENE!
            desc_action = "UPSERT_ITEM"
        else:
            desc_action = "DELETE_ITEM" if rules["has_item_desc"] else "KEEP"

        margin_pct = (
            float(_round2(((simulated_final - custo_medio) / simulated_final) * Decimal("100")))
            if simulated_final > Decimal("0") and custo_medio > Decimal("0")
            else None
        )
        return {
            "mode": "DISCOUNT" if calc_desc > Decimal("0") else ("OVERRIDE_ZERO" if desc_action == "UPSERT_ITEM" else "BASE_PRICE"),
            "vlr_capa": float(vlr_capa),
            "base_pdv": float(base_inherited),
            "inherited_asc_pct": float(inh_asc),
            "inherited_asc_scope": rules["inh_asc_scope"],
            "inherited_desc_pct": float(inh_desc),
            "inherited_desc_scope": rules["inh_desc_scope"],
            "current_final": float(cur_final),
            "target_price": float(resolved_target),
            "simulated_final": float(simulated_final),
            "calc_desc_pct": float(calc_desc),
            "calc_asc_pct": 0.0,
            "desc_action": desc_action,
            "asc_action": asc_action,
            "above_capa_alert": above_capa_alert,
            "above_base_alert": False,
            "requires_markup": False,
            "below_cost_alert": below_cost_alert,
            "margin_pct": margin_pct,
        }

    # ── Caso 2: Preço Alvo > Preço Base do PDV (requer Acréscimo em NF_SERIEPARAM_ASC) ──
    calc_asc = _round4(((resolved_target / vlr_capa) - Decimal("1")) * Decimal("100"))
    if calc_asc < Decimal("0"):
        calc_asc = Decimal("0")
    simulated_final = _round2(vlr_capa * (Decimal("1") + calc_asc / Decimal("100")))

    # Para o acréscimo de ITEM valer no valor final sem ser reduzido por desconto herdado:
    desc_action = "UPSERT_ITEM" if inh_desc > Decimal("0") else ("DELETE_ITEM" if rules["has_item_desc"] else "KEEP")
    margin_pct = (
        float(_round2(((simulated_final - custo_medio) / simulated_final) * Decimal("100")))
        if simulated_final > Decimal("0") and custo_medio > Decimal("0")
        else None
    )
    return {
        "mode": "MARKUP",
        "vlr_capa": float(vlr_capa),
        "base_pdv": float(base_inherited),
        "inherited_asc_pct": float(inh_asc),
        "inherited_asc_scope": rules["inh_asc_scope"],
        "inherited_desc_pct": float(inh_desc),
        "inherited_desc_scope": rules["inh_desc_scope"],
        "current_final": float(cur_final),
        "target_price": float(resolved_target),
        "simulated_final": float(simulated_final),
        "calc_desc_pct": 0.0,
        "calc_asc_pct": float(calc_asc),
        "desc_action": desc_action,
        "asc_action": "UPSERT_ITEM",
        "above_capa_alert": True,
        "above_base_alert": True,
        "requires_markup": True,
        "below_cost_alert": below_cost_alert,
        "margin_pct": margin_pct,
    }


def _fetch_items_metadata_by_codes(
    client: HorusSQLClient,
    item_codes: List[int],
    branch_pairs: List[Tuple[int, int]],
    ref_emp: Optional[int] = None,
    ref_fil: Optional[int] = None,
) -> Dict[int, Dict[str, Any]]:
    """Enriquece em lote uma lista de COD_ITEM com capa, custo, saldo, editora, gênero e tipo."""
    clean_ids = sorted({int(c) for c in item_codes if c is not None})
    if not clean_ids:
        return {}

    pair_conds = " OR ".join(f"(COD_EMPRESA = {int(e)} AND COD_FILIAL = {int(f)})" for e, f in branch_pairs) if branch_pairs else "1=1"
    ref_cond = (
        f"(COD_EMPRESA = {int(ref_emp)} AND COD_FILIAL = {int(ref_fil)})"
        if (ref_emp is not None and ref_fil is not None)
        else pair_conds
    )

    result: Dict[int, Dict[str, Any]] = {}
    chunk_size = 400
    for idx in range(0, len(clean_ids), chunk_size):
        chunk = clean_ids[idx:idx + chunk_size]
        in_str = ",".join(str(x) for x in chunk)
        rows = client.query(
            f"""
            SELECT
                I.COD_ITEM,
                RTRIM(LTRIM(ISNULL(I.COD_BARRA_ITEM, ''))) AS ISBN,
                CAST(RTRIM(LTRIM(ISNULL(I.NOM_ITEM, ''))) AS NVARCHAR(255)) AS NOM_ITEM,
                I.COD_EDITORA,
                CAST(RTRIM(LTRIM(ISNULL(E.NOM_EDITORA, ''))) AS NVARCHAR(150)) AS NOM_EDITORA,
                I.COD_GENERO,
                CAST(RTRIM(LTRIM(ISNULL(G.NOM_GENERO, ''))) AS NVARCHAR(150)) AS NOM_GENERO,
                I.COD_GRUPO_ITEM,
                CAST(RTRIM(LTRIM(ISNULL(GR.NOM_GRUPO_ITEM, ''))) AS NVARCHAR(150)) AS NOM_GRUPO_ITEM,
                I.COD_TIPO,
                ISNULL(PA.VLR_CAPA, 0) AS VLR_CAPA,
                ISNULL(SREF.SALDO_DISP, 0) AS SALDO_FILIAL,
                ISNULL(SREF.CUSTO_MEDIO, 0) AS CUSTO_FILIAL,
                ISNULL(SALL.CUSTO_MEDIO_ALL, 0) AS CUSTO_GERAL,
                ISNULL(SALL.SALDO_DISP_ALL, 0) AS SALDO_GERAL
            FROM ITENS_ESTOQUE I WITH (NOLOCK)
            LEFT JOIN EDITORA E WITH (NOLOCK) ON E.COD_EDITORA = I.COD_EDITORA
            LEFT JOIN TABELA_GENERO G WITH (NOLOCK) ON G.COD_GENERO = I.COD_GENERO
            LEFT JOIN GRUPO_ITEM GR WITH (NOLOCK) ON GR.COD_GRUPO_ITEM = I.COD_GRUPO_ITEM
            LEFT JOIN ITENS_ESTPRECO_ATUAL PA ON PA.COD_ITEM = I.COD_ITEM
            LEFT JOIN (
                SELECT
                    COD_ITEM,
                    SUM(ISNULL(SALDO_VENDAVEL, 0) - ISNULL(SALDO_RESERVADO_VENDA, 0)) AS SALDO_DISP,
                    MAX(CASE WHEN ISNULL(CUSTO_MEDIO_ESTOQUE, 0) > 0 THEN CUSTO_MEDIO_ESTOQUE ELSE ISNULL(CUSTO_MEDIO_ESTOQUE_REAL, 0) END) AS CUSTO_MEDIO
                FROM TABELA_SALDO_ITENS_GERAL WITH (NOLOCK)
                WHERE ({ref_cond}) AND COD_ITEM IN ({in_str})
                GROUP BY COD_ITEM
            ) SREF ON SREF.COD_ITEM = I.COD_ITEM
            LEFT JOIN (
                SELECT
                    COD_ITEM,
                    SUM(ISNULL(SALDO_VENDAVEL, 0) - ISNULL(SALDO_RESERVADO_VENDA, 0)) AS SALDO_DISP_ALL,
                    MAX(CASE WHEN ISNULL(CUSTO_MEDIO_ESTOQUE, 0) > 0 THEN CUSTO_MEDIO_ESTOQUE ELSE ISNULL(CUSTO_MEDIO_ESTOQUE_REAL, 0) END) AS CUSTO_MEDIO_ALL
                FROM TABELA_SALDO_ITENS_GERAL WITH (NOLOCK)
                WHERE ({pair_conds}) AND COD_ITEM IN ({in_str})
                GROUP BY COD_ITEM
            ) SALL ON SALL.COD_ITEM = I.COD_ITEM
            WHERE I.COD_ITEM IN ({in_str})
            """,
            max_rows=len(chunk) + 50,
        )
        for r in rows:
            cid = int(r["COD_ITEM"])
            custo = _to_float(r.get("CUSTO_FILIAL")) or _to_float(r.get("CUSTO_GERAL"))
            result[cid] = {
                "cod_item": cid,
                "isbn": (r.get("ISBN") or "").strip(),
                "titulo": (r.get("NOM_ITEM") or "").strip(),
                "cod_editora": int(r["COD_EDITORA"]) if r.get("COD_EDITORA") is not None else None,
                "nom_editora": (r.get("NOM_EDITORA") or "").strip(),
                "cod_genero": int(r["COD_GENERO"]) if r.get("COD_GENERO") is not None else None,
                "nom_genero": (r.get("NOM_GENERO") or "").strip(),
                "cod_grupo_item": int(r["COD_GRUPO_ITEM"]) if r.get("COD_GRUPO_ITEM") is not None else None,
                "nom_grupo_item": (r.get("NOM_GRUPO_ITEM") or "").strip(),
                "cod_tipo": int(r["COD_TIPO"]) if r.get("COD_TIPO") is not None else None,
                "vlr_capa": round(_to_float(r.get("VLR_CAPA")), 2),
                "custo_medio": round(custo, 2),
                "saldo_filial": int(_to_float(r.get("SALDO_FILIAL"))),
                "saldo_geral": int(_to_float(r.get("SALDO_GERAL"))),
            }
    return result


# ── Schemas Pydantic ──────────────────────────────────────────────────────────

class TargetPdvRef(BaseModel):
    cod_empresa: int
    cod_filial: int
    cod_pdv: int


class PricingItemInput(BaseModel):
    cod_item: int
    target_price: Optional[float] = None
    discount_pct: Optional[float] = None
    markup_pct: Optional[float] = None


class SimulatePricingRequest(BaseModel):
    target_pdvs: List[TargetPdvRef]
    items: List[PricingItemInput]
    ref_cod_empresa: Optional[int] = None
    ref_cod_filial: Optional[int] = None


class ApplyPricingRequest(BaseModel):
    title: Optional[str] = None
    action_type: str = Field(..., description="APPLY_ITEMS | APPLY_SPREADSHEET | REPLACE_ALL_PDVS | REMOVE_ITEMS")
    target_pdvs: List[TargetPdvRef]
    items: List[PricingItemInput] = Field(default_factory=list)
    expiration_mode: str = "NO_EXPIRATION"  # NO_EXPIRATION | DATE
    expiration_date: Optional[str] = None
    allow_markup: bool = True
    clear_markups_on_replace: bool = False  # Usado apenas em REPLACE_ALL_PDVS (se True, limpa NF_SERIEPARAM_ASC ITEM também)
    clear_non_item_on_replace: bool = False  # Se True em REPLACE_ALL_PDVS, apaga também regras EDIT/TIPO/GENE
    remove_discounts: bool = True  # Usado em REMOVE_ITEMS
    remove_markups: bool = True  # Usado em REMOVE_ITEMS


class RemovePolicyRuleRef(BaseModel):
    table: str  # DESC | ASC
    sta: str    # ITEM | EDIT | TIPO | GENE
    codigo: int


class RemovePoliciesRequest(BaseModel):
    title: Optional[str] = None
    target_pdvs: List[TargetPdvRef]
    rules: List[RemovePolicyRuleRef]


class ApplyScopeRuleRequest(BaseModel):
    title: Optional[str] = None
    target_pdvs: List[TargetPdvRef]
    scope_type: str = Field(..., description="EDIT | GENERO | GRUPO | TIPO")
    scope_codes: List[int]
    apply_mode: str = Field(..., description="NATIVE_POLICY | EXPAND_ITEMS")
    operation: str = Field(..., description="DISCOUNT_PCT | MARKUP_PCT | FIXED_PRICE | REMOVE")
    value: Optional[float] = None
    only_with_stock: bool = False
    stock_cod_empresa: Optional[int] = None
    stock_cod_filial: Optional[int] = None
    expiration_mode: str = "NO_EXPIRATION"
    expiration_date: Optional[str] = None
    allow_markup: bool = True


# ── Endpoints de Consulta e Simulação ─────────────────────────────────────────

@router.get("/bootstrap")
def bootstrap_pdv_pricing(
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    cid = _resolve_company_id(current_user, company_id)
    settings = _ensure_feature_enabled(db, current_user, cid)
    branches, branch_pairs = _get_allowed_branch_pairs(db, cid, settings)
    branch_name_map = {(b["cod_empresa"], b["cod_filial"]): b["nome"] for b in branches}

    try:
        client = HorusSQLClient(db, cid, pool_slot="pdv_pricing_read")
        pdvs = _fetch_horus_pricing_pdvs(client, branch_pairs, branch_name_map)

        # Taxonomias leves para filtros e regras por Editora / Assunto (Gênero) / Grupo / Tipo
        generos = client.query(
            """
            SELECT COD_GENERO AS code, CAST(RTRIM(LTRIM(ISNULL(NOM_GENERO, ''))) AS NVARCHAR(150)) AS name
            FROM TABELA_GENERO WITH (NOLOCK)
            WHERE ISNULL(STA_ATIVO, 'S') = 'S' AND RTRIM(LTRIM(ISNULL(NOM_GENERO, ''))) <> ''
            ORDER BY NOM_GENERO ASC
            """,
            max_rows=500,
        )
        tipos = client.query(
            """
            SELECT DISTINCT COD_TIPO AS code
            FROM ITENS_ESTOQUE WITH (NOLOCK)
            WHERE COD_TIPO IS NOT NULL
            ORDER BY COD_TIPO ASC
            """,
            max_rows=200,
        )
    except HorusSQLConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=_format_horus_error("carregar PDVs e filtros do Horus", exc, wrote_to_horus=False),
        )

    return {
        "company_id": cid,
        "branches": branches,
        "pdvs": pdvs,
        "generos": [{"code": int(r["code"]), "name": (r["name"] or "").strip()} for r in generos],
        "tipos": [{"code": int(r["code"]), "name": f"Tipo {int(r['code'])}"} for r in tipos],
        "default_no_expiration_date": "2055-12-31",
    }


@router.get("/catalog-search")
def search_horus_catalog_entities(
    entity: str = Query(..., description="EDITORA | GENERO | GRUPO"),
    q: str = Query(""),
    limit: int = Query(50, ge=1, le=200),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Busca rápida sob demanda de Editoras, Assuntos (Gêneros) ou Grupos no Horus."""
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)
    ent = entity.strip().upper()
    q_clean = q.strip()
    try:
        client = HorusSQLClient(db, cid, pool_slot="pdv_pricing_read")
        if ent == "EDITORA":
            if q_clean:
                if q_clean.isdigit():
                    rows = client.query(
                        f"SELECT TOP {int(limit)} COD_EDITORA AS code, CAST(RTRIM(LTRIM(ISNULL(NOM_EDITORA, ''))) AS NVARCHAR(150)) AS name FROM EDITORA WITH (NOLOCK) WHERE COD_EDITORA = %s OR NOM_EDITORA LIKE %s ORDER BY NOM_EDITORA ASC",
                        (int(q_clean), f"%{q_clean}%"),
                        max_rows=limit,
                    )
                else:
                    rows = client.query(
                        f"SELECT TOP {int(limit)} COD_EDITORA AS code, CAST(RTRIM(LTRIM(ISNULL(NOM_EDITORA, ''))) AS NVARCHAR(150)) AS name FROM EDITORA WITH (NOLOCK) WHERE NOM_EDITORA LIKE %s ORDER BY NOM_EDITORA ASC",
                        (f"%{q_clean}%",),
                        max_rows=limit,
                    )
            else:
                rows = client.query(
                    f"SELECT TOP {int(limit)} COD_EDITORA AS code, CAST(RTRIM(LTRIM(ISNULL(NOM_EDITORA, ''))) AS NVARCHAR(150)) AS name FROM EDITORA WITH (NOLOCK) WHERE RTRIM(LTRIM(ISNULL(NOM_EDITORA, ''))) <> '' ORDER BY NOM_EDITORA ASC",
                    max_rows=limit,
                )
        elif ent == "GRUPO":
            if q_clean:
                rows = client.query(
                    f"SELECT TOP {int(limit)} COD_GRUPO_ITEM AS code, CAST(RTRIM(LTRIM(ISNULL(NOM_GRUPO_ITEM, ''))) AS NVARCHAR(150)) AS name FROM GRUPO_ITEM WITH (NOLOCK) WHERE NOM_GRUPO_ITEM LIKE %s ORDER BY NOM_GRUPO_ITEM ASC",
                    (f"%{q_clean}%",),
                    max_rows=limit,
                )
            else:
                rows = client.query(
                    f"SELECT TOP {int(limit)} COD_GRUPO_ITEM AS code, CAST(RTRIM(LTRIM(ISNULL(NOM_GRUPO_ITEM, ''))) AS NVARCHAR(150)) AS name FROM GRUPO_ITEM WITH (NOLOCK) WHERE RTRIM(LTRIM(ISNULL(NOM_GRUPO_ITEM, ''))) <> '' ORDER BY NOM_GRUPO_ITEM ASC",
                    max_rows=limit,
                )
        elif ent == "GENERO":
            if q_clean:
                rows = client.query(
                    f"SELECT TOP {int(limit)} COD_GENERO AS code, CAST(RTRIM(LTRIM(ISNULL(NOM_GENERO, ''))) AS NVARCHAR(150)) AS name FROM TABELA_GENERO WITH (NOLOCK) WHERE NOM_GENERO LIKE %s ORDER BY NOM_GENERO ASC",
                    (f"%{q_clean}%",),
                    max_rows=limit,
                )
            else:
                rows = client.query(
                    f"SELECT TOP {int(limit)} COD_GENERO AS code, CAST(RTRIM(LTRIM(ISNULL(NOM_GENERO, ''))) AS NVARCHAR(150)) AS name FROM TABELA_GENERO WITH (NOLOCK) WHERE ISNULL(STA_ATIVO, 'S') = 'S' ORDER BY NOM_GENERO ASC",
                    max_rows=limit,
                )
        else:
            raise HTTPException(status_code=422, detail="Entidade inválida. Use EDITORA, GENERO ou GRUPO.")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=_format_horus_error(f"pesquisar {ent} no Horus", exc, wrote_to_horus=False),
        )

    return {"items": [{"code": int(r["code"]), "name": (r["name"] or "").strip()} for r in rows]}


@router.get("/entry-invoices")
def list_horus_entry_invoices(
    cod_empresa: Optional[int] = Query(None),
    cod_filial: Optional[int] = Query(None),
    q: str = Query(""),
    entry_date_from: Optional[str] = Query(None),
    entry_date_to: Optional[str] = Query(None),
    limit: int = Query(40, ge=5, le=150),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Lista notas fiscais de entrada (NF_ENTRADA) recentes da filial para seleção/filtro na precificação."""
    cid = _resolve_company_id(current_user, company_id)
    settings = _ensure_feature_enabled(db, current_user, cid)
    _, branch_pairs = _get_allowed_branch_pairs(db, cid, settings)

    if cod_empresa is not None and cod_filial is not None:
        if (int(cod_empresa), int(cod_filial)) not in branch_pairs:
            raise HTTPException(status_code=403, detail="Empresa/Filial não autorizada para este seller.")
        ref_emp, ref_fil = int(cod_empresa), int(cod_filial)
    elif branch_pairs:
        ref_emp, ref_fil = branch_pairs[0]
    else:
        ref_emp, ref_fil = 1, 1

    where_parts = [
        f"NE.COD_EMPRESA = {ref_emp}",
        f"NE.COD_FILIAL = {ref_fil}",
        "ISNULL(NE.SIT_NF, '') NOT IN ('C', 'CAN')",
    ]
    params: List[Any] = []

    if entry_date_from and entry_date_from.strip():
        try:
            d_from = datetime.strptime(entry_date_from.strip()[:10], "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=422, detail="entry_date_from inválida (use YYYY-MM-DD).")
        where_parts.append("ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) >= CONVERT(DATETIME, %s, 120)")
        params.append(d_from.strftime("%Y-%m-%d 00:00:00"))

    if entry_date_to and entry_date_to.strip():
        try:
            d_to = datetime.strptime(entry_date_to.strip()[:10], "%Y-%m-%d") + timedelta(days=1)
        except ValueError:
            raise HTTPException(status_code=422, detail="entry_date_to inválida (use YYYY-MM-DD).")
        where_parts.append("ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) < CONVERT(DATETIME, %s, 120)")
        params.append(d_to.strftime("%Y-%m-%d 00:00:00"))

    q_clean = (q or "").strip()
    if q_clean:
        where_parts.append(
            "(CAST(NE.NRO_NOTA_FISCAL AS VARCHAR(40)) LIKE %s OR CAST(NE.COD_NF_ENTRADA AS VARCHAR(40)) LIKE %s OR ISNULL(F.NOM_FORNECEDOR, '') LIKE %s)"
        )
        params.extend([f"%{q_clean}%", f"%{q_clean}%", f"%{q_clean}%"])

    try:
        client = HorusSQLClient(db, cid, pool_slot="pdv_pricing_read")
        rows = client.query(
            f"""
            SELECT TOP {int(limit)}
                NE.COD_NF_ENTRADA AS cod_nf_entrada,
                RTRIM(LTRIM(ISNULL(CAST(NE.NRO_NOTA_FISCAL AS VARCHAR(40)), CAST(NE.COD_NF_ENTRADA AS VARCHAR(40))))) AS nro_nota_fiscal,
                ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) AS dat_entrada,
                RTRIM(LTRIM(ISNULL(NE.COD_NATUREZA, ''))) AS cod_natureza,
                ISNULL(NE.VLR_LIQUIDO_NF, 0) AS vlr_liquido_nf,
                ISNULL(F.NOM_FORNECEDOR, '') AS nom_fornecedor,
                ISNULL(IT.qtd_itens, 0) AS qtd_itens,
                ISNULL(IT.qtd_unidades, 0) AS qtd_unidades
            FROM NF_ENTRADA NE WITH (NOLOCK)
            OUTER APPLY (
                SELECT TOP 1
                    CAST(RTRIM(LTRIM(ISNULL(NULLIF(FG.NOM_FANTASIA, ''), ISNULL(FG.NOM_FORNECEDOR, '')))) AS NVARCHAR(200)) AS NOM_FORNECEDOR
                FROM FORNECEDORES_GERAL FG WITH (NOLOCK)
                WHERE FG.COD_FORNECEDOR = NE.COD_FORNECEDOR
            ) F
            OUTER APPLY (
                SELECT
                    COUNT(DISTINCT INF.COD_ITEM) AS qtd_itens,
                    SUM(ISNULL(INF.QTD_ITENS, 0)) AS qtd_unidades
                FROM ITENS_NOTAS_FISCAIS INF WITH (NOLOCK)
                WHERE INF.COD_EMPRESA = NE.COD_EMPRESA
                  AND INF.COD_FILIAL = NE.COD_FILIAL
                  AND INF.COD_NF_ENTRADA = NE.COD_NF_ENTRADA
            ) IT
            WHERE {' AND '.join(where_parts)}
            ORDER BY ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) DESC, NE.COD_NF_ENTRADA DESC
            """,
            tuple(params) if params else None,
            max_rows=limit,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=_format_horus_error("consultar notas de entrada (NF_ENTRADA) no Horus", exc, wrote_to_horus=False),
        )

    return {
        "invoices": [
            {
                "cod_nf_entrada": int(r["cod_nf_entrada"]),
                "nro_nota_fiscal": (r.get("nro_nota_fiscal") or str(r["cod_nf_entrada"])).strip(),
                "dat_entrada": _fmt_date_iso(r.get("dat_entrada")),
                "nom_fornecedor": (r.get("nom_fornecedor") or "").strip(),
                "cod_natureza": (r.get("cod_natureza") or "").strip(),
                "vlr_liquido_nf": round(_to_float(r.get("vlr_liquido_nf")), 2),
                "qtd_itens": int(_to_float(r.get("qtd_itens"))),
                "qtd_unidades": int(_to_float(r.get("qtd_unidades"))),
            }
            for r in rows
        ]
    }


def _fetch_items_entry_invoices_batch(
    client: HorusSQLClient,
    cod_items: List[int],
    ref_emp: int,
    ref_fil: int,
    nf_tokens: Optional[List[str]] = None,
    entry_from_sql: Optional[str] = None,
    entry_to_excl_sql: Optional[str] = None,
) -> Dict[int, Dict[str, Any]]:
    """
    Enriquece os itens da página com os dados da Nota de Entrada (NF_ENTRADA + ITENS_NOTAS_FISCAIS):
    número da nota, data de entrada, quantidade entrada, fornecedor e custo unitário da entrada.
    """
    if not cod_items:
        return {}
    in_str = ",".join(str(int(c)) for c in sorted(set(cod_items)))
    extra_where = [
        f"INF.COD_EMPRESA = {int(ref_emp)}",
        f"INF.COD_FILIAL = {int(ref_fil)}",
        f"INF.COD_ITEM IN ({in_str})",
        "ISNULL(NE.SIT_NF, '') NOT IN ('C', 'CAN')",
    ]
    params: List[Any] = []

    if nf_tokens:
        nf_conds = []
        for tk in nf_tokens:
            tk_clean = tk.strip()
            tk_no_zero = tk_clean.lstrip("0") or tk_clean
            nf_conds.append(
                "(RTRIM(LTRIM(CAST(NE.NRO_NOTA_FISCAL AS VARCHAR(40)))) IN (%s, %s) OR CAST(NE.COD_NF_ENTRADA AS VARCHAR(40)) IN (%s, %s))"
            )
            params.extend([tk_clean, tk_no_zero, tk_clean, tk_no_zero])
        extra_where.append("(" + " OR ".join(nf_conds) + ")")

    if entry_from_sql:
        extra_where.append("ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) >= CONVERT(DATETIME, %s, 120)")
        params.append(entry_from_sql)
    if entry_to_excl_sql:
        extra_where.append("ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) < CONVERT(DATETIME, %s, 120)")
        params.append(entry_to_excl_sql)

    try:
        rows = client.query(
            f"""
            WITH RankedEntries AS (
                SELECT
                    INF.COD_ITEM AS cod_item,
                    NE.COD_NF_ENTRADA AS cod_nf_entrada,
                    RTRIM(LTRIM(ISNULL(CAST(NE.NRO_NOTA_FISCAL AS VARCHAR(40)), CAST(NE.COD_NF_ENTRADA AS VARCHAR(40))))) AS nro_nf,
                    ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) AS dat_entrada,
                    ISNULL(INF.QTD_ITENS, 0) AS qtd_entrada,
                    CASE
                        WHEN ISNULL(INF.VLR_CUSTO_CALCULADO, 0) > 0 THEN INF.VLR_CUSTO_CALCULADO
                        WHEN ISNULL(INF.VLR_LIQUIDO_ITEM, 0) > 0 THEN INF.VLR_LIQUIDO_ITEM
                        ELSE ISNULL(INF.VLR_BRUTO_ITEM, 0)
                    END AS custo_entrada,
                    RTRIM(LTRIM(ISNULL(INF.COD_NATUREZA, ISNULL(NE.COD_NATUREZA, '')))) AS cfop,
                    ISNULL(F.NOM_FORNECEDOR, '') AS nom_fornecedor,
                    ROW_NUMBER() OVER (
                        PARTITION BY INF.COD_ITEM
                        ORDER BY ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) DESC, NE.COD_NF_ENTRADA DESC
                    ) AS rn
                FROM ITENS_NOTAS_FISCAIS INF WITH (NOLOCK)
                INNER JOIN NF_ENTRADA NE WITH (NOLOCK)
                    ON NE.COD_NF_ENTRADA = INF.COD_NF_ENTRADA
                   AND NE.COD_FILIAL = INF.COD_FILIAL
                   AND NE.COD_EMPRESA = INF.COD_EMPRESA
                OUTER APPLY (
                    SELECT TOP 1
                        CAST(RTRIM(LTRIM(ISNULL(NULLIF(FG.NOM_FANTASIA, ''), ISNULL(FG.NOM_FORNECEDOR, '')))) AS NVARCHAR(200)) AS NOM_FORNECEDOR
                    FROM FORNECEDORES_GERAL FG WITH (NOLOCK)
                    WHERE FG.COD_FORNECEDOR = NE.COD_FORNECEDOR
                ) F
                WHERE {' AND '.join(extra_where)}
            )
            SELECT cod_item, cod_nf_entrada, nro_nf, dat_entrada, qtd_entrada, custo_entrada, cfop, nom_fornecedor
            FROM RankedEntries
            WHERE rn = 1
            """,
            tuple(params) if params else None,
            max_rows=len(cod_items) + 20,
        )
    except Exception as exc:
        log.warning("[HorusPdvPricing] Aviso ao enriquecer NF_ENTRADA: %s", exc)
        return {}

    out: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        ci = int(r["cod_item"])
        out[ci] = {
            "nf_entrada_cod": int(r["cod_nf_entrada"]),
            "nf_entrada_nro": (r.get("nro_nf") or str(r["cod_nf_entrada"])).strip(),
            "nf_entrada_data": _fmt_date_iso(r.get("dat_entrada")),
            "nf_entrada_qtd": int(_to_float(r.get("qtd_entrada"))),
            "nf_entrada_custo": round(_to_float(r.get("custo_entrada")), 2),
            "nf_entrada_cfop": (r.get("cfop") or "").strip(),
            "nf_entrada_fornecedor": (r.get("nom_fornecedor") or "").strip(),
        }
    return out


@router.get("/items")
def list_horus_items_for_pricing(
    q: str = Query(""),
    cod_empresa: Optional[int] = Query(None),
    cod_filial: Optional[int] = Query(None),
    cod_pdv: Optional[int] = Query(None),
    cod_editora: Optional[int] = Query(None),
    cod_genero: Optional[int] = Query(None),
    cod_grupo_item: Optional[int] = Query(None),
    cod_tipo: Optional[int] = Query(None),
    only_with_stock: bool = Query(False),
    stock_op: str = Query("ANY", description="ANY | GT | GTE | EQ | LTE | ZERO"),
    stock_qty: Optional[int] = Query(None, ge=0),
    nf_entrada: Optional[str] = Query(None, description="Número(s) da nota de entrada (NRO_NOTA_FISCAL ou COD_NF_ENTRADA)"),
    entry_date_from: Optional[str] = Query(None, description="Data inicial de entrada da NF (YYYY-MM-DD)"),
    entry_date_to: Optional[str] = Query(None, description="Data final de entrada da NF (YYYY-MM-DD)"),
    only_last_entry_in_period: bool = Query(False, description="Quando True, considera apenas itens cuja ÚLTIMA nota de entrada esteja no período"),
    only_with_policy: bool = Query(False),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=10, le=200),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Lista paginada de itens do Horus com alta performance (2 etapas: paginação em ITENS_ESTOQUE
    + enriquecimento em lote com ITENS_ESTPRECO_ATUAL, TABELA_SALDO_ITENS_GERAL e regras do PDV).
    """
    cid = _resolve_company_id(current_user, company_id)
    settings = _ensure_feature_enabled(db, current_user, cid)
    branches, branch_pairs = _get_allowed_branch_pairs(db, cid, settings)

    if cod_empresa is not None and cod_filial is not None:
        if (int(cod_empresa), int(cod_filial)) not in branch_pairs:
            raise HTTPException(status_code=403, detail="Empresa/Filial não autorizada para este seller.")
        ref_emp, ref_fil = int(cod_empresa), int(cod_filial)
    elif branch_pairs:
        ref_emp, ref_fil = branch_pairs[0]
    else:
        ref_emp, ref_fil = 1, 1

    where_clauses: List[str] = ["1=1"]
    params: List[Any] = []

    q_str = (q or "").strip()
    if q_str:
        # Suporta busca por múltiplos ISBNs/códigos separados por vírgula/espaço/quebra de linha
        tokens = [t.strip() for t in re.split(r"[\s,;]+", q_str) if t.strip()]
        isbn_tokens = [_clean_isbn(t) for t in tokens if len(_clean_isbn(t)) >= 8]
        if len(tokens) > 1 and len(isbn_tokens) == len(tokens):
            placeholders = ",".join(["%s"] * len(isbn_tokens))
            where_clauses.append(f"RTRIM(LTRIM(I.COD_BARRA_ITEM)) IN ({placeholders})")
            params.extend(isbn_tokens)
        elif q_str.isdigit():
            if len(q_str) >= 8:
                where_clauses.append("(I.COD_BARRA_ITEM LIKE %s OR I.COD_ITEM = %s)")
                params.extend([f"%{q_str}%", int(q_str) if len(q_str) <= 9 else -1])
            else:
                where_clauses.append("(I.COD_ITEM = %s OR I.COD_BARRA_ITEM LIKE %s)")
                params.extend([int(q_str), f"%{q_str}%"])
        else:
            where_clauses.append("(I.NOM_ITEM LIKE %s OR I.COD_BARRA_ITEM LIKE %s)")
            params.extend([f"%{q_str}%", f"%{q_str}%"])

    if cod_editora is not None:
        where_clauses.append("I.COD_EDITORA = %s")
        params.append(int(cod_editora))
    if cod_genero is not None:
        where_clauses.append("I.COD_GENERO = %s")
        params.append(int(cod_genero))
    if cod_grupo_item is not None:
        where_clauses.append("I.COD_GRUPO_ITEM = %s")
        params.append(int(cod_grupo_item))
    if cod_tipo is not None:
        where_clauses.append("I.COD_TIPO = %s")
        params.append(int(cod_tipo))

    op_u = (stock_op or "ANY").strip().upper()
    if op_u == "ANY" and only_with_stock:
        op_u = "GT"
        stock_qty = 0

    if op_u == "ZERO" or (op_u == "EQ" and stock_qty == 0):
        where_clauses.append(
            f"""NOT EXISTS (
                SELECT 1 FROM TABELA_SALDO_ITENS_GERAL S WITH (NOLOCK)
                WHERE S.COD_ITEM = I.COD_ITEM
                  AND S.COD_EMPRESA = {ref_emp}
                  AND S.COD_FILIAL = {ref_fil}
                GROUP BY S.COD_ITEM
                HAVING SUM(ISNULL(S.SALDO_VENDAVEL, 0) - ISNULL(S.SALDO_RESERVADO_VENDA, 0)) > 0
            )"""
        )
    elif op_u in ("GT", "GTE", "EQ") and stock_qty is not None:
        sql_cmp = { "GT": ">", "GTE": ">=", "EQ": "=" }[op_u]
        qty_i = int(stock_qty)
        where_clauses.append(
            f"""EXISTS (
                SELECT 1 FROM TABELA_SALDO_ITENS_GERAL S WITH (NOLOCK)
                WHERE S.COD_ITEM = I.COD_ITEM
                  AND S.COD_EMPRESA = {ref_emp}
                  AND S.COD_FILIAL = {ref_fil}
                GROUP BY S.COD_ITEM
                HAVING SUM(ISNULL(S.SALDO_VENDAVEL, 0) - ISNULL(S.SALDO_RESERVADO_VENDA, 0)) {sql_cmp} {qty_i}
            )"""
        )
    if op_u == "LTE" and stock_qty is not None:
        qty_i = int(stock_qty)
        where_clauses.append(
            f"""ISNULL((
                SELECT SUM(ISNULL(S.SALDO_VENDAVEL, 0) - ISNULL(S.SALDO_RESERVADO_VENDA, 0))
                FROM TABELA_SALDO_ITENS_GERAL S WITH (NOLOCK)
                WHERE S.COD_ITEM = I.COD_ITEM
                  AND S.COD_EMPRESA = {ref_emp}
                  AND S.COD_FILIAL = {ref_fil}
            ), 0) <= {qty_i}"""
        )

    # ── Filtro por Nota de Entrada (NF_ENTRADA) e/ou Data de Entrada / Última Entrada ──
    nf_tokens: List[str] = []
    if nf_entrada and nf_entrada.strip():
        nf_tokens = [t.strip() for t in re.split(r"[\s,;]+", nf_entrada.strip()) if t.strip()]

    entry_from_sql: Optional[str] = None
    entry_to_excl_sql: Optional[str] = None
    if entry_date_from and entry_date_from.strip():
        try:
            d_from = datetime.strptime(entry_date_from.strip()[:10], "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=422, detail="Data inicial de entrada inválida (use YYYY-MM-DD).")
        entry_from_sql = d_from.strftime("%Y-%m-%d 00:00:00")
    if entry_date_to and entry_date_to.strip():
        try:
            d_to = datetime.strptime(entry_date_to.strip()[:10], "%Y-%m-%d") + timedelta(days=1)
        except ValueError:
            raise HTTPException(status_code=422, detail="Data final de entrada inválida (use YYYY-MM-DD).")
        entry_to_excl_sql = d_to.strftime("%Y-%m-%d 00:00:00")

    has_entry_filter = bool(nf_tokens or entry_from_sql or entry_to_excl_sql)
    if has_entry_filter:
        if only_last_entry_in_period and not nf_tokens and (entry_from_sql or entry_to_excl_sql):
            having_parts = []
            if entry_from_sql:
                having_parts.append("MAX(ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF)) >= CONVERT(DATETIME, %s, 120)")
                params.append(entry_from_sql)
            if entry_to_excl_sql:
                having_parts.append("MAX(ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF)) < CONVERT(DATETIME, %s, 120)")
                params.append(entry_to_excl_sql)
            where_clauses.append(
                f"""EXISTS (
                    SELECT 1
                    FROM ITENS_NOTAS_FISCAIS INF WITH (NOLOCK)
                    INNER JOIN NF_ENTRADA NE WITH (NOLOCK)
                        ON NE.COD_NF_ENTRADA = INF.COD_NF_ENTRADA
                       AND NE.COD_FILIAL = INF.COD_FILIAL
                       AND NE.COD_EMPRESA = INF.COD_EMPRESA
                    WHERE INF.COD_ITEM = I.COD_ITEM
                      AND INF.COD_EMPRESA = {ref_emp}
                      AND INF.COD_FILIAL = {ref_fil}
                      AND ISNULL(NE.SIT_NF, '') NOT IN ('C', 'CAN')
                    GROUP BY INF.COD_ITEM
                    HAVING {' AND '.join(having_parts)}
                )"""
            )
        else:
            nf_sub_conds = [
                "INF.COD_ITEM = I.COD_ITEM",
                f"INF.COD_EMPRESA = {ref_emp}",
                f"INF.COD_FILIAL = {ref_fil}",
                "ISNULL(NE.SIT_NF, '') NOT IN ('C', 'CAN')",
            ]
            if nf_tokens:
                tk_conds = []
                for tk in nf_tokens:
                    tk_clean = tk.strip()
                    tk_no_zero = tk_clean.lstrip("0") or tk_clean
                    tk_conds.append(
                        "(RTRIM(LTRIM(CAST(NE.NRO_NOTA_FISCAL AS VARCHAR(40)))) IN (%s, %s) OR CAST(NE.COD_NF_ENTRADA AS VARCHAR(40)) IN (%s, %s))"
                    )
                    params.extend([tk_clean, tk_no_zero, tk_clean, tk_no_zero])
                nf_sub_conds.append("(" + " OR ".join(tk_conds) + ")")
            if entry_from_sql:
                nf_sub_conds.append("ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) >= CONVERT(DATETIME, %s, 120)")
                params.append(entry_from_sql)
            if entry_to_excl_sql:
                nf_sub_conds.append("ISNULL(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) < CONVERT(DATETIME, %s, 120)")
                params.append(entry_to_excl_sql)
            where_clauses.append(
                f"""EXISTS (
                    SELECT 1
                    FROM ITENS_NOTAS_FISCAIS INF WITH (NOLOCK)
                    INNER JOIN NF_ENTRADA NE WITH (NOLOCK)
                        ON NE.COD_NF_ENTRADA = INF.COD_NF_ENTRADA
                       AND NE.COD_FILIAL = INF.COD_FILIAL
                       AND NE.COD_EMPRESA = INF.COD_EMPRESA
                    WHERE {' AND '.join(nf_sub_conds)}
                )"""
            )

    if only_with_policy and cod_pdv is not None:
        pdv_i = int(cod_pdv)
        where_clauses.append(
            f"""(
                EXISTS (
                    SELECT 1 FROM NF_SERIEPARAM_DESC D WITH (NOLOCK)
                    WHERE D.COD_EMPRESA = {ref_emp} AND D.COD_FILIAL = {ref_fil} AND D.COD_PDV = {pdv_i}
                      AND (D.DAT_VENC_POLITICADESC IS NULL OR D.DAT_VENC_POLITICADESC >= CONVERT(DATE, GETDATE()))
                      AND (
                          (RTRIM(LTRIM(UPPER(D.STA_DESC))) = 'ITEM' AND D.COD_DESC = I.COD_ITEM)
                          OR (RTRIM(LTRIM(UPPER(D.STA_DESC))) = 'EDIT' AND D.COD_DESC = I.COD_EDITORA)
                          OR (RTRIM(LTRIM(UPPER(D.STA_DESC))) = 'TIPO' AND D.COD_DESC = I.COD_TIPO)
                      )
                )
                OR EXISTS (
                    SELECT 1 FROM NF_SERIEPARAM_ASC A WITH (NOLOCK)
                    WHERE A.COD_EMPRESA = {ref_emp} AND A.COD_FILIAL = {ref_fil} AND A.COD_PDV = {pdv_i}
                      AND (A.DAT_VENC_POLITICA IS NULL OR A.DAT_VENC_POLITICA >= CONVERT(DATE, GETDATE()))
                      AND (
                          (RTRIM(LTRIM(UPPER(A.STA))) = 'ITEM' AND A.CODIGO = I.COD_ITEM)
                          OR (RTRIM(LTRIM(UPPER(A.STA))) = 'EDIT' AND A.CODIGO = I.COD_EDITORA)
                          OR (RTRIM(LTRIM(UPPER(A.STA))) = 'TIPO' AND A.CODIGO = I.COD_TIPO)
                      )
                )
            )"""
        )

    where_sql = " AND ".join(where_clauses)
    row_start = (page - 1) * page_size + 1
    row_end = page * page_size

    try:
        client = HorusSQLClient(db, cid, pool_slot="pdv_pricing_read")
        cnt_rows = client.query(
            f"SELECT COUNT(*) AS CNT FROM ITENS_ESTOQUE I WITH (NOLOCK) WHERE {where_sql}",
            tuple(params) if params else None,
            max_rows=1,
        )
        total = int(cnt_rows[0]["CNT"]) if cnt_rows else 0

        if total == 0:
            return {"total": 0, "page": page, "page_size": page_size, "items": []}

        page_rows = client.query(
            f"""
            SELECT COD_ITEM FROM (
                SELECT I.COD_ITEM, ROW_NUMBER() OVER (ORDER BY I.COD_ITEM DESC) AS RN
                FROM ITENS_ESTOQUE I WITH (NOLOCK)
                WHERE {where_sql}
            ) T
            WHERE T.RN BETWEEN {row_start} AND {row_end}
            ORDER BY T.RN ASC
            """,
            tuple(params) if params else None,
            max_rows=page_size + 5,
        )
        cod_items = [int(r["COD_ITEM"]) for r in page_rows]
        meta_map = _fetch_items_metadata_by_codes(client, cod_items, branch_pairs, ref_emp, ref_fil)
        entry_map = _fetch_items_entry_invoices_batch(
            client,
            cod_items,
            ref_emp,
            ref_fil,
            nf_tokens=nf_tokens if nf_tokens else None,
            entry_from_sql=entry_from_sql if has_entry_filter else None,
            entry_to_excl_sql=entry_to_excl_sql if has_entry_filter else None,
        )

        desc_map: Dict[Tuple[int, int, int], Dict[str, Dict[int, Dict[str, Any]]]] = {}
        asc_map: Dict[Tuple[int, int, int], Dict[str, Dict[int, Dict[str, Any]]]] = {}
        ref_pdv_key: Optional[Tuple[int, int, int]] = None
        if cod_pdv is not None:
            ref_pdv_key = (ref_emp, ref_fil, int(cod_pdv))
            desc_map, asc_map = _load_active_rules_for_pdvs(
                client,
                [{"cod_empresa": ref_emp, "cod_filial": ref_fil, "cod_pdv": int(cod_pdv)}],
                item_codes=cod_items,
            )

        out_items: List[Dict[str, Any]] = []
        for ci in cod_items:
            m = meta_map.get(ci)
            if not m:
                continue
            ent = entry_map.get(ci) or {}
            vlr_capa = _to_dec(m["vlr_capa"])
            custo_medio_val = _to_float(m["custo_medio"])
            custo_nf_val = _to_float(ent.get("nf_entrada_custo"))
            # Quando filtrado por NF/entrada (ou se custo médio for 0), prioriza o custo da NF na margem
            custo_ref = custo_nf_val if (has_entry_filter and custo_nf_val > 0) or (custo_medio_val <= 0 and custo_nf_val > 0) else custo_medio_val
            custo = _to_dec(custo_ref)
            if ref_pdv_key:
                rules = _resolve_item_rules_on_pdv(
                    ref_pdv_key, ci, m["cod_tipo"], m["cod_editora"], desc_map, asc_map
                )
            else:
                rules = {
                    "eff_asc_pct": Decimal("0"),
                    "eff_asc_scope": None,
                    "eff_asc_venc": None,
                    "inh_asc_pct": Decimal("0"),
                    "inh_asc_scope": None,
                    "has_item_asc": False,
                    "eff_desc_pct": Decimal("0"),
                    "eff_desc_scope": None,
                    "eff_desc_venc": None,
                    "inh_desc_pct": Decimal("0"),
                    "inh_desc_scope": None,
                    "has_item_desc": False,
                }
            preco_base = _round2(vlr_capa * (Decimal("1") + _to_dec(rules["eff_asc_pct"]) / Decimal("100")))
            preco_atual = _round2(preco_base * (Decimal("1") - _to_dec(rules["eff_desc_pct"]) / Decimal("100")))
            margem_atual = (
                float(_round2(((preco_atual - custo) / preco_atual) * Decimal("100")))
                if preco_atual > Decimal("0") and custo > Decimal("0")
                else None
            )

            out_items.append({
                **m,
                "nf_entrada_cod": ent.get("nf_entrada_cod"),
                "nf_entrada_nro": ent.get("nf_entrada_nro"),
                "nf_entrada_data": ent.get("nf_entrada_data"),
                "nf_entrada_qtd": ent.get("nf_entrada_qtd"),
                "nf_entrada_custo": custo_nf_val if custo_nf_val > 0 else None,
                "nf_entrada_cfop": ent.get("nf_entrada_cfop"),
                "nf_entrada_fornecedor": ent.get("nf_entrada_fornecedor"),
                "custo_efetivo": round(custo_ref, 2),
                "active_asc_pct": float(rules["eff_asc_pct"]),
                "active_asc_scope": rules["eff_asc_scope"],
                "active_asc_venc": rules["eff_asc_venc"],
                "inherited_asc_pct": float(rules["inh_asc_pct"]),
                "inherited_asc_scope": rules["inh_asc_scope"],
                "has_item_asc": rules["has_item_asc"],
                "active_desc_pct": float(rules["eff_desc_pct"]),
                "active_desc_scope": rules["eff_desc_scope"],
                "active_desc_venc": rules["eff_desc_venc"],
                "inherited_desc_pct": float(rules["inh_desc_pct"]),
                "inherited_desc_scope": rules["inh_desc_scope"],
                "has_item_desc": rules["has_item_desc"],
                "preco_base_pdv": float(preco_base),
                "preco_atual_pdv": float(preco_atual),
                "margem_atual_pct": margem_atual,
            })
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=_format_horus_error("consultar itens de precificação no Horus", exc, wrote_to_horus=False),
        )

    return {"total": total, "page": page, "page_size": page_size, "items": out_items}


@router.get("/pdv-policies")
def list_active_pdv_policies(
    cod_empresa: int = Query(...),
    cod_filial: int = Query(...),
    cod_pdv: int = Query(...),
    policy_kind: str = Query("ALL", description="ALL | DESC | ASC"),
    scope: str = Query("ALL", description="ALL | ITEM | EDIT | TIPO | GENE"),
    include_expired: bool = Query(False),
    q: str = Query(""),
    limit: int = Query(200, ge=10, le=1000),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Lista políticas existentes (NF_SERIEPARAM_DESC e NF_SERIEPARAM_ASC) em um PDV específico."""
    cid = _resolve_company_id(current_user, company_id)
    settings = _ensure_feature_enabled(db, current_user, cid)
    _, branch_pairs = _get_allowed_branch_pairs(db, cid, settings)
    if (int(cod_empresa), int(cod_filial)) not in branch_pairs:
        raise HTTPException(status_code=403, detail="Empresa/Filial não autorizada para este seller.")

    emp, fil, pdv_i = int(cod_empresa), int(cod_filial), int(cod_pdv)
    kind = policy_kind.strip().upper()
    scp = scope.strip().upper()
    q_clean = q.strip()
    now_naive = datetime.now()
    rows_out: List[Dict[str, Any]] = []

    try:
        client = HorusSQLClient(db, cid, pool_slot="pdv_pricing_read")

        if kind in ("ALL", "DESC"):
            w = [f"d.COD_EMPRESA = {emp}", f"d.COD_FILIAL = {fil}", f"d.COD_PDV = {pdv_i}"]
            p: List[Any] = []
            if scp != "ALL":
                w.append("RTRIM(LTRIM(UPPER(d.STA_DESC))) = %s")
                p.append(scp)
            if not include_expired:
                w.append("(d.DAT_VENC_POLITICADESC IS NULL OR d.DAT_VENC_POLITICADESC >= CONVERT(DATE, GETDATE()))")
            if q_clean:
                w.append("(ie.NOM_ITEM LIKE %s OR ie.COD_BARRA_ITEM LIKE %s OR ed.NOM_EDITORA LIKE %s OR CAST(d.COD_DESC AS VARCHAR(20)) = %s)")
                p.extend([f"%{q_clean}%", f"%{q_clean}%", f"%{q_clean}%", q_clean])
            d_rows = client.query(
                f"""
                SELECT TOP {int(limit)}
                    d.COD_EMPRESA, d.COD_FILIAL, d.COD_LOCAL, d.COD_PDV,
                    RTRIM(LTRIM(UPPER(d.STA_DESC))) AS STA,
                    d.COD_DESC AS CODIGO,
                    d.VLR_DESCONTO AS PCT,
                    d.PRIORIDADE,
                    d.DAT_VENC_POLITICADESC AS DAT_VENC,
                    d.DAT_ULT_ATL,
                    d.NOM_USU,
                    RTRIM(LTRIM(ISNULL(ie.COD_BARRA_ITEM, ''))) AS ISBN,
                    CAST(RTRIM(LTRIM(ISNULL(ie.NOM_ITEM, ''))) AS NVARCHAR(255)) AS NOM_ITEM,
                    CAST(RTRIM(LTRIM(ISNULL(ed.NOM_EDITORA, ''))) AS NVARCHAR(150)) AS NOM_EDITORA,
                    ISNULL(pa.VLR_CAPA, 0) AS VLR_CAPA
                FROM NF_SERIEPARAM_DESC d WITH (NOLOCK)
                LEFT JOIN ITENS_ESTOQUE ie WITH (NOLOCK) ON RTRIM(LTRIM(UPPER(d.STA_DESC))) = 'ITEM' AND ie.COD_ITEM = d.COD_DESC
                LEFT JOIN EDITORA ed WITH (NOLOCK) ON RTRIM(LTRIM(UPPER(d.STA_DESC))) = 'EDIT' AND ed.COD_EDITORA = d.COD_DESC
                LEFT JOIN ITENS_ESTPRECO_ATUAL pa ON RTRIM(LTRIM(UPPER(d.STA_DESC))) = 'ITEM' AND pa.COD_ITEM = d.COD_DESC
                WHERE {' AND '.join(w)}
                ORDER BY d.DAT_ULT_ATL DESC
                """,
                tuple(p) if p else None,
                max_rows=limit,
            )
            for r in d_rows:
                sta = (r.get("STA") or "").strip().upper()
                label = r.get("NOM_ITEM") if sta == "ITEM" else (r.get("NOM_EDITORA") if sta == "EDIT" else f"{sta} #{r['CODIGO']}")
                rows_out.append({
                    "table": "DESC",
                    "sta": sta,
                    "codigo": int(r["CODIGO"]),
                    "isbn": (r.get("ISBN") or "").strip() if sta == "ITEM" else None,
                    "label": (label or f"{sta} #{r['CODIGO']}").strip(),
                    "vlr_capa": round(_to_float(r.get("VLR_CAPA")), 2) if sta == "ITEM" else None,
                    "pct": round(_to_float(r.get("PCT")), 4),
                    "prioridade": int(r.get("PRIORIDADE") or 0),
                    "dat_venc": _fmt_date_iso(r.get("DAT_VENC")),
                    "active": _is_policy_active(r.get("DAT_VENC"), now_naive),
                    "dat_ult_atl": _fmt_dt_brt(r.get("DAT_ULT_ATL")),
                    "nom_usu": (r.get("NOM_USU") or "").strip(),
                })

        if kind in ("ALL", "ASC"):
            w = [f"a.COD_EMPRESA = {emp}", f"a.COD_FILIAL = {fil}", f"a.COD_PDV = {pdv_i}"]
            p = []
            if scp != "ALL":
                w.append("RTRIM(LTRIM(UPPER(a.STA))) = %s")
                p.append(scp)
            if not include_expired:
                w.append("(a.DAT_VENC_POLITICA IS NULL OR a.DAT_VENC_POLITICA >= CONVERT(DATE, GETDATE()))")
            if q_clean:
                w.append("(ie.NOM_ITEM LIKE %s OR ie.COD_BARRA_ITEM LIKE %s OR ed.NOM_EDITORA LIKE %s OR CAST(a.CODIGO AS VARCHAR(20)) = %s)")
                p.extend([f"%{q_clean}%", f"%{q_clean}%", f"%{q_clean}%", q_clean])
            a_rows = client.query(
                f"""
                SELECT TOP {int(limit)}
                    a.COD_EMPRESA, a.COD_FILIAL, a.COD_PDV,
                    RTRIM(LTRIM(UPPER(a.STA))) AS STA,
                    a.CODIGO,
                    a.VLR_ACRESCIMO AS PCT,
                    a.DAT_VENC_POLITICA AS DAT_VENC,
                    a.DAT_ULT_ATL,
                    a.NOM_USU,
                    RTRIM(LTRIM(ISNULL(ie.COD_BARRA_ITEM, ''))) AS ISBN,
                    CAST(RTRIM(LTRIM(ISNULL(ie.NOM_ITEM, ''))) AS NVARCHAR(255)) AS NOM_ITEM,
                    CAST(RTRIM(LTRIM(ISNULL(ed.NOM_EDITORA, ''))) AS NVARCHAR(150)) AS NOM_EDITORA,
                    ISNULL(pa.VLR_CAPA, 0) AS VLR_CAPA
                FROM NF_SERIEPARAM_ASC a WITH (NOLOCK)
                LEFT JOIN ITENS_ESTOQUE ie WITH (NOLOCK) ON RTRIM(LTRIM(UPPER(a.STA))) = 'ITEM' AND ie.COD_ITEM = a.CODIGO
                LEFT JOIN EDITORA ed WITH (NOLOCK) ON RTRIM(LTRIM(UPPER(a.STA))) = 'EDIT' AND ed.COD_EDITORA = a.CODIGO
                LEFT JOIN ITENS_ESTPRECO_ATUAL pa ON RTRIM(LTRIM(UPPER(a.STA))) = 'ITEM' AND pa.COD_ITEM = a.CODIGO
                WHERE {' AND '.join(w)}
                ORDER BY a.DAT_ULT_ATL DESC
                """,
                tuple(p) if p else None,
                max_rows=limit,
            )
            for r in a_rows:
                sta = (r.get("STA") or "").strip().upper()
                label = r.get("NOM_ITEM") if sta == "ITEM" else (r.get("NOM_EDITORA") if sta == "EDIT" else f"{sta} #{r['CODIGO']}")
                rows_out.append({
                    "table": "ASC",
                    "sta": sta,
                    "codigo": int(r["CODIGO"]),
                    "isbn": (r.get("ISBN") or "").strip() if sta == "ITEM" else None,
                    "label": (label or f"{sta} #{r['CODIGO']}").strip(),
                    "vlr_capa": round(_to_float(r.get("VLR_CAPA")), 2) if sta == "ITEM" else None,
                    "pct": round(_to_float(r.get("PCT")), 4),
                    "prioridade": None,
                    "dat_venc": _fmt_date_iso(r.get("DAT_VENC")),
                    "active": _is_policy_active(r.get("DAT_VENC"), now_naive),
                    "dat_ult_atl": _fmt_dt_brt(r.get("DAT_ULT_ATL")),
                    "nom_usu": (r.get("NOM_USU") or "").strip(),
                })
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=_format_horus_error("consultar políticas ativas do PDV", exc, wrote_to_horus=False),
        )

    return {"policies": rows_out, "total": len(rows_out)}


@router.post("/simulate")
def simulate_pricing_across_pdvs(
    payload: SimulatePricingRequest,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Simula em tempo real o cálculo exato por item × por PDV antes de gravar no Horus.
    Evidencia:
      - Diferenças de % desconto entre PDVs com e sem acréscimo (obedecendo o preço final)
      - Alertas de valor acima da capa/base (que exigiriam acréscimo em NF_SERIEPARAM_ASC)
      - Alertas de preço abaixo do custo médio
    """
    cid = _resolve_company_id(current_user, company_id)
    settings = _ensure_feature_enabled(db, current_user, cid)
    branches, branch_pairs = _get_allowed_branch_pairs(db, cid, settings)
    branch_name_map = {(b["cod_empresa"], b["cod_filial"]): b["nome"] for b in branches}

    if not payload.items:
        raise HTTPException(status_code=422, detail="Informe ao menos um item para simular.")

    try:
        client = HorusSQLClient(db, cid, pool_slot="pdv_pricing_read")
        allowed_pdvs = _fetch_horus_pricing_pdvs(client, branch_pairs, branch_name_map)
        target_pdvs = _validate_target_pdvs([p.dict() for p in payload.target_pdvs], allowed_pdvs)

        item_codes = [int(i.cod_item) for i in payload.items]
        ref_emp = payload.ref_cod_empresa or target_pdvs[0]["cod_empresa"]
        ref_fil = payload.ref_cod_filial or target_pdvs[0]["cod_filial"]
        meta_map = _fetch_items_metadata_by_codes(client, item_codes, branch_pairs, ref_emp, ref_fil)
        desc_map, asc_map = _load_active_rules_for_pdvs(client, target_pdvs, item_codes=item_codes)

        sim_rows: List[Dict[str, Any]] = []
        total_above_base = 0
        total_below_cost = 0
        total_divergent_pdvs = 0
        total_errors = 0

        for it in payload.items:
            ci = int(it.cod_item)
            m = meta_map.get(ci)
            if not m:
                total_errors += 1
                sim_rows.append({"cod_item": ci, "error": "Item não encontrado no Horus.", "per_pdv": []})
                continue
            vlr_capa = _to_dec(m["vlr_capa"])
            custo = _to_dec(m["custo_medio"])
            per_pdv: List[Dict[str, Any]] = []
            unique_desc_pcts: Set[float] = set()
            row_above_base = False
            row_below_cost = False

            for pdv in target_pdvs:
                pk = (pdv["cod_empresa"], pdv["cod_filial"], pdv["cod_pdv"])
                rules = _resolve_item_rules_on_pdv(pk, ci, m["cod_tipo"], m["cod_editora"], desc_map, asc_map)
                calc = _compute_item_pricing_for_pdv(
                    vlr_capa=vlr_capa,
                    custo_medio=custo,
                    rules=rules,
                    target_price=_to_dec(it.target_price) if it.target_price is not None else None,
                    discount_pct=_to_dec(it.discount_pct) if it.discount_pct is not None else None,
                    markup_pct=_to_dec(it.markup_pct) if it.markup_pct is not None else None,
                )
                if calc.get("above_base_alert"):
                    row_above_base = True
                if calc.get("below_cost_alert"):
                    row_below_cost = True
                if "calc_desc_pct" in calc:
                    unique_desc_pcts.add(round(float(calc["calc_desc_pct"]), 4))
                per_pdv.append({
                    "pdv_key": pdv["key"],
                    "cod_empresa": pdv["cod_empresa"],
                    "cod_filial": pdv["cod_filial"],
                    "cod_pdv": pdv["cod_pdv"],
                    "desc_pdv": pdv["desc_pdv"],
                    "nom_filial": pdv["nom_filial"],
                    **calc,
                })

            if row_above_base:
                total_above_base += 1
            if row_below_cost:
                total_below_cost += 1
            if len(unique_desc_pcts) > 1:
                total_divergent_pdvs += 1

            sim_rows.append({
                **m,
                "above_base_alert": row_above_base,
                "below_cost_alert": row_below_cost,
                "has_pdv_diff": len(unique_desc_pcts) > 1,
                "per_pdv": per_pdv,
            })
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=_format_horus_error("simular precificação nos PDVs", exc, wrote_to_horus=False),
        )

    return {
        "summary": {
            "total_items": len(sim_rows),
            "total_pdvs": len(target_pdvs),
            "total_operations": len(sim_rows) * len(target_pdvs),
            "items_above_base_alert": total_above_base,
            "items_below_cost_alert": total_below_cost,
            "items_with_pdv_discount_diff": total_divergent_pdvs,
            "items_with_error": total_errors,
        },
        "rows": sim_rows,
    }


# ── Planilha: Template & Upload / Parse em Lote ───────────────────────────────

@router.get("/spreadsheet/template")
def download_pricing_spreadsheet_template():
    """Gera planilha modelo (.xlsx) limpa para importação em lote de precificação de PDV."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Precificacao_PDV"

    headers = ["ISBN", "PRECO_FINAL", "DESCONTO_PCT", "OBSERVACAO"]
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    examples = [
        ("9786555116274", 49.90, "", "Exemplo: informe PRECO_FINAL desejado no PDV"),
        ("9786559800919", "", 20.00, "Ou deixe PRECO_FINAL vazio e informe DESCONTO_PCT (%)"),
    ]
    for row_idx, ex in enumerate(examples, start=2):
        for col_idx, val in enumerate(ex, start=1):
            ws.cell(row=row_idx, column=col_idx, value=val)

    ws.column_dimensions["A"].width = 20
    ws.column_dimensions["B"].width = 16
    ws.column_dimensions["C"].width = 16
    ws.column_dimensions["D"].width = 50

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="modelo_precificacao_pdv_horus.xlsx"'},
    )


def _read_spreadsheet_rows(file_bytes: bytes, filename: str) -> Tuple[List[str], List[Dict[str, Any]]]:
    low_name = (filename or "").lower()
    if low_name.endswith(".csv") or low_name.endswith(".txt"):
        text_content = None
        for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
            try:
                text_content = file_bytes.decode(enc)
                break
            except Exception:
                continue
        if text_content is None:
            raise HTTPException(status_code=400, detail="Não foi possível decodificar o arquivo CSV. Salve como UTF-8 ou XLSX.")
        sample = text_content[:4096]
        delim = ";" if sample.count(";") >= sample.count(",") else ","
        reader = csv.reader(io.StringIO(text_content), delimiter=delim)
        raw_rows = [r for r in reader if any(str(c or "").strip() for c in r)]
    else:
        try:
            wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
            ws = wb.active
            raw_rows = []
            for r in ws.iter_rows(values_only=True):
                if any(c is not None and str(c).strip() != "" for c in r):
                    raw_rows.append(list(r))
                if len(raw_rows) > MAX_SPREADSHEET_ROWS + 5:
                    break
            wb.close()
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Não foi possível ler a planilha Excel: {str(exc)[:180]}. Salve como .xlsx ou .csv.",
            )

    if len(raw_rows) < 2:
        raise HTTPException(status_code=400, detail="A planilha precisa conter cabeçalho e ao menos 1 linha de dados.")
    if len(raw_rows) - 1 > MAX_SPREADSHEET_ROWS:
        raise HTTPException(
            status_code=400,
            detail=f"A planilha excede o limite de {MAX_SPREADSHEET_ROWS} linhas por lote.",
        )

    headers = [str(c or f"COL_{i+1}").strip() for i, c in enumerate(raw_rows[0])]
    records: List[Dict[str, Any]] = []
    for row_vals in raw_rows[1:]:
        rec = {}
        for idx, h in enumerate(headers):
            rec[h] = row_vals[idx] if idx < len(row_vals) else None
        records.append(rec)
    return headers, records


def _detect_pricing_columns(headers: List[str]) -> Dict[str, Optional[str]]:
    norm_map = {h: _norm_text(h) for h in headers}
    isbn_col = None
    cod_item_col = None
    price_col = None
    desc_col = None
    asc_col = None

    for h, n in norm_map.items():
        if not isbn_col and any(k in n for k in ("isbn", "ean", "cod_barra", "barras", "codigo de barras", "codigo_barras")):
            isbn_col = h
        if not cod_item_col and any(k in n for k in ("cod_item", "codigo item", "cod item", "id_item")):
            cod_item_col = h
        if not price_col and any(k in n for k in ("preco_final", "valor_final", "preco_venda", "valor_venda", "preco pdv", "preco", "valor", "venda")):
            if "capa" not in n and "custo" not in n and "desc" not in n and "acresc" not in n:
                price_col = h
        if not desc_col and any(k in n for k in ("desconto", "desc_pct", "perc_desc", "vlr_desconto", "desc%")):
            desc_col = h
        if not asc_col and any(k in n for k in ("acrescimo", "acresc", "markup")):
            asc_col = h

    if not isbn_col and not cod_item_col and headers:
        isbn_col = headers[0]
    if not price_col and not desc_col and not asc_col and len(headers) >= 2:
        price_col = headers[1]

    return {
        "isbn_col": isbn_col,
        "cod_item_col": cod_item_col,
        "price_col": price_col,
        "desc_col": desc_col,
        "asc_col": asc_col,
    }


@router.post("/spreadsheet/parse")
async def parse_pricing_spreadsheet(
    file: UploadFile = File(...),
    target_pdvs_json: str = Form(...),
    ref_cod_empresa: Optional[int] = Form(None),
    ref_cod_filial: Optional[int] = Form(None),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Recebe planilha (.xlsx/.csv <= 10 MB), cruza ISBN/COD_ITEM com o Horus em lote,
    calcula o preço/desconto/acréscimo exato para todos os PDVs selecionados e retorna prévia completa.
    """
    cid = _resolve_company_id(current_user, company_id)
    settings = _ensure_feature_enabled(db, current_user, cid)
    branches, branch_pairs = _get_allowed_branch_pairs(db, cid, settings)
    branch_name_map = {(b["cod_empresa"], b["cod_filial"]): b["nome"] for b in branches}

    # Validação obrigatória de tamanho (Regra Mandatória AGENTS.md: 10 MB)
    fname = file.filename or "planilha.xlsx"
    if not any(fname.lower().endswith(ext) for ext in (".xlsx", ".csv", ".txt")):
        raise HTTPException(status_code=400, detail="Formato inválido. Envie uma planilha .xlsx ou .csv.")

    chunks: List[bytes] = []
    total_bytes = 0
    while True:
        chunk = await file.read(1024 * 256)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > MAX_SPREADSHEET_BYTES:
            raise HTTPException(
                status_code=413,
                detail="O arquivo excede o limite máximo permitido de 10 MB para planilhas.",
            )
        chunks.append(chunk)
    file_bytes = b"".join(chunks)

    import json as _json
    try:
        raw_pdvs = _json.loads(target_pdvs_json)
    except Exception:
        raise HTTPException(status_code=422, detail="Parâmetro target_pdvs_json inválido.")

    headers, records = _read_spreadsheet_rows(file_bytes, fname)
    cols = _detect_pricing_columns(headers)

    parsed_entries: List[Dict[str, Any]] = []
    isbns_to_lookup: Set[str] = set()
    cod_items_to_lookup: Set[int] = set()

    for line_no, rec in enumerate(records, start=2):
        raw_isbn = rec.get(cols["isbn_col"]) if cols["isbn_col"] else None
        raw_cod = rec.get(cols["cod_item_col"]) if cols["cod_item_col"] else None
        isbn = _clean_isbn(raw_isbn)
        cod_item = None
        if raw_cod is not None and str(raw_cod).strip().isdigit():
            cod_item = int(str(raw_cod).strip())
        elif not isbn and raw_isbn is not None and str(raw_isbn).strip().isdigit() and len(str(raw_isbn).strip()) <= 7:
            cod_item = int(str(raw_isbn).strip())

        if not isbn and cod_item is None:
            continue

        p_val = _parse_br_us_number(rec.get(cols["price_col"])) if cols["price_col"] else None
        d_val = _parse_br_us_number(rec.get(cols["desc_col"])) if cols["desc_col"] else None
        a_val = _parse_br_us_number(rec.get(cols["asc_col"])) if cols["asc_col"] else None

        if isbn:
            isbns_to_lookup.add(isbn)
        if cod_item is not None:
            cod_items_to_lookup.add(cod_item)

        parsed_entries.append({
            "line": line_no,
            "isbn": isbn,
            "cod_item_input": cod_item,
            "target_price": p_val,
            "discount_pct": d_val,
            "markup_pct": a_val,
        })

    if not parsed_entries:
        raise HTTPException(status_code=400, detail="Nenhum ISBN ou COD_ITEM válido encontrado na planilha.")

    try:
        client = HorusSQLClient(db, cid, pool_slot="pdv_pricing_read")
        allowed_pdvs = _fetch_horus_pricing_pdvs(client, branch_pairs, branch_name_map)
        target_pdvs = _validate_target_pdvs(raw_pdvs, allowed_pdvs)

        # Resolve ISBN -> COD_ITEM em chunks de 400
        isbn_to_cod: Dict[str, int] = {}
        isbn_list = sorted(isbns_to_lookup)
        for idx in range(0, len(isbn_list), 400):
            chunk = isbn_list[idx:idx + 400]
            placeholders = ",".join(["%s"] * len(chunk))
            rows = client.query(
                f"""
                SELECT COD_ITEM, RTRIM(LTRIM(ISNULL(COD_BARRA_ITEM, ''))) AS ISBN
                FROM ITENS_ESTOQUE WITH (NOLOCK)
                WHERE RTRIM(LTRIM(COD_BARRA_ITEM)) IN ({placeholders})
                """,
                tuple(chunk),
                max_rows=len(chunk) + 50,
            )
            for r in rows:
                k = _clean_isbn(r.get("ISBN"))
                if k:
                    isbn_to_cod[k] = int(r["COD_ITEM"])

        resolved_codes: Set[int] = set(cod_items_to_lookup)
        for e in parsed_entries:
            ci = e["cod_item_input"] or isbn_to_cod.get(e["isbn"])
            e["cod_item"] = ci
            if ci:
                resolved_codes.add(ci)

        ref_emp = ref_cod_empresa or target_pdvs[0]["cod_empresa"]
        ref_fil = ref_cod_filial or target_pdvs[0]["cod_filial"]
        meta_map = _fetch_items_metadata_by_codes(client, list(resolved_codes), branch_pairs, ref_emp, ref_fil)
        desc_map, asc_map = _load_active_rules_for_pdvs(client, target_pdvs, item_codes=list(resolved_codes))

        # Deduplica mantendo última ocorrência na planilha por COD_ITEM
        dedup_entries: Dict[int, Dict[str, Any]] = {}
        unmatched: List[Dict[str, Any]] = []
        invalid_value_rows: List[Dict[str, Any]] = []

        for e in parsed_entries:
            ci = e.get("cod_item")
            if not ci or ci not in meta_map:
                unmatched.append({"line": e["line"], "isbn": e["isbn"] or str(e["cod_item_input"]), "reason": "Item não localizado no Horus"})
                continue
            if e["target_price"] is None and e["discount_pct"] is None and e["markup_pct"] is None:
                invalid_value_rows.append({"line": e["line"], "isbn": e["isbn"], "cod_item": ci, "reason": "Sem Preço Final, % Desconto ou % Acréscimo preenchido"})
                continue
            dedup_entries[ci] = e

        matched_rows: List[Dict[str, Any]] = []
        above_base_count = 0
        below_cost_count = 0
        pdv_diff_count = 0

        for ci, e in dedup_entries.items():
            m = meta_map[ci]
            vlr_capa = _to_dec(m["vlr_capa"])
            custo = _to_dec(m["custo_medio"])
            per_pdv: List[Dict[str, Any]] = []
            unique_descs: Set[float] = set()
            row_above = False
            row_below_cost = False
            row_err = None

            for pdv in target_pdvs:
                pk = (pdv["cod_empresa"], pdv["cod_filial"], pdv["cod_pdv"])
                rules = _resolve_item_rules_on_pdv(pk, ci, m["cod_tipo"], m["cod_editora"], desc_map, asc_map)
                calc = _compute_item_pricing_for_pdv(
                    vlr_capa=vlr_capa,
                    custo_medio=custo,
                    rules=rules,
                    target_price=_to_dec(e["target_price"]) if e["target_price"] is not None else None,
                    discount_pct=_to_dec(e["discount_pct"]) if e["discount_pct"] is not None else None,
                    markup_pct=_to_dec(e["markup_pct"]) if e["markup_pct"] is not None else None,
                )
                if calc.get("error"):
                    row_err = calc["error"]
                if calc.get("above_base_alert"):
                    row_above = True
                if calc.get("below_cost_alert"):
                    row_below_cost = True
                if "calc_desc_pct" in calc:
                    unique_descs.add(round(float(calc["calc_desc_pct"]), 4))
                per_pdv.append({
                    "pdv_key": pdv["key"],
                    "cod_empresa": pdv["cod_empresa"],
                    "cod_filial": pdv["cod_filial"],
                    "cod_pdv": pdv["cod_pdv"],
                    "desc_pdv": pdv["desc_pdv"],
                    "nom_filial": pdv["nom_filial"],
                    **calc,
                })

            if row_above:
                above_base_count += 1
            if row_below_cost:
                below_cost_count += 1
            if len(unique_descs) > 1:
                pdv_diff_count += 1

            first_calc = per_pdv[0] if per_pdv else {}
            matched_rows.append({
                "line": e["line"],
                **m,
                "target_price": e["target_price"] if e["target_price"] is not None else first_calc.get("target_price"),
                "discount_pct": e["discount_pct"],
                "markup_pct": e["markup_pct"],
                "above_base_alert": row_above,
                "below_cost_alert": row_below_cost,
                "has_pdv_diff": len(unique_descs) > 1,
                "error": row_err,
                "per_pdv": per_pdv,
            })
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=_format_horus_error("processar e cruzar planilha com o Horus", exc, wrote_to_horus=False),
        )

    return {
        "filename": fname,
        "detected_columns": cols,
        "summary": {
            "total_rows_read": len(parsed_entries),
            "matched_items": len(matched_rows),
            "unmatched_items": len(unmatched),
            "invalid_value_rows": len(invalid_value_rows),
            "total_pdvs": len(target_pdvs),
            "items_above_base_alert": above_base_count,
            "items_below_cost_alert": below_cost_count,
            "items_with_pdv_discount_diff": pdv_diff_count,
        },
        "matched": matched_rows,
        "unmatched": unmatched[:200],
        "invalid_value_rows": invalid_value_rows[:200],
    }


# ── Motor de Backup, Gravação Transacional e Validação em Background ──────────

def _serialize_horus_backup_row(r: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in r.items():
        if isinstance(v, Decimal):
            out[k] = float(v)
        elif isinstance(v, datetime):
            out[k] = v.strftime("%Y-%m-%d %H:%M:%S")
        elif isinstance(v, date):
            out[k] = v.strftime("%Y-%m-%d 00:00:00")
        elif isinstance(v, str):
            out[k] = v.strip()
        else:
            out[k] = v
    return out


def _capture_horus_backup_snapshot(
    client: HorusSQLClient,
    pdvs: List[Dict[str, Any]],
    mode: str,  # ITEMS | SCOPE | FULL_PDVS
    item_codes: Optional[List[int]] = None,
    scope_sta: Optional[str] = None,
    scope_codes: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """
    Captura snapshot COMPLETO das linhas existentes em NF_SERIEPARAM_DESC e NF_SERIEPARAM_ASC
    antes de qualquer operação de escrita/remoção, permitindo rollback exato.
    """
    pdv_cond = " OR ".join(
        f"(COD_EMPRESA = {int(p['cod_empresa'])} AND COD_FILIAL = {int(p['cod_filial'])} AND COD_PDV = {int(p['cod_pdv'])})"
        for p in pdvs
    )
    desc_rows: List[Dict[str, Any]] = []
    asc_rows: List[Dict[str, Any]] = []

    if mode == "FULL_PDVS":
        d_raw = client.query(
            f"""
            SELECT COD_EMPRESA, COD_FILIAL, COD_LOCAL, STA_DESC, COD_DESC, PRIORIDADE,
                   VLR_DESCONTO, DAT_ULT_ATL, NOM_USU, COD_PDV, DAT_VENC_POLITICADESC
            FROM NF_SERIEPARAM_DESC WITH (NOLOCK)
            WHERE ({pdv_cond})
            """,
            max_rows=300000,
        )
        a_raw = client.query(
            f"""
            SELECT COD_EMPRESA, COD_FILIAL, COD_PDV, STA, CODIGO,
                   VLR_ACRESCIMO, DAT_VENC_POLITICA, DAT_ULT_ATL, NOM_USU
            FROM NF_SERIEPARAM_ASC WITH (NOLOCK)
            WHERE ({pdv_cond})
            """,
            max_rows=300000,
        )
        desc_rows = [_serialize_horus_backup_row(r) for r in d_raw]
        asc_rows = [_serialize_horus_backup_row(r) for r in a_raw]

    elif mode == "ITEMS" and item_codes:
        clean_ids = sorted({int(x) for x in item_codes})
        for idx in range(0, len(clean_ids), 400):
            chunk = clean_ids[idx:idx + 400]
            in_str = ",".join(str(x) for x in chunk)
            d_raw = client.query(
                f"""
                SELECT COD_EMPRESA, COD_FILIAL, COD_LOCAL, STA_DESC, COD_DESC, PRIORIDADE,
                       VLR_DESCONTO, DAT_ULT_ATL, NOM_USU, COD_PDV, DAT_VENC_POLITICADESC
                FROM NF_SERIEPARAM_DESC WITH (NOLOCK)
                WHERE ({pdv_cond})
                  AND RTRIM(LTRIM(UPPER(STA_DESC))) = 'ITEM'
                  AND COD_DESC IN ({in_str})
                """,
                max_rows=100000,
            )
            a_raw = client.query(
                f"""
                SELECT COD_EMPRESA, COD_FILIAL, COD_PDV, STA, CODIGO,
                       VLR_ACRESCIMO, DAT_VENC_POLITICA, DAT_ULT_ATL, NOM_USU
                FROM NF_SERIEPARAM_ASC WITH (NOLOCK)
                WHERE ({pdv_cond})
                  AND RTRIM(LTRIM(UPPER(STA))) = 'ITEM'
                  AND CODIGO IN ({in_str})
                """,
                max_rows=100000,
            )
            desc_rows.extend(_serialize_horus_backup_row(r) for r in d_raw)
            asc_rows.extend(_serialize_horus_backup_row(r) for r in a_raw)

    elif mode == "SCOPE" and scope_sta and scope_codes:
        sta_u = scope_sta.strip().upper()
        in_str = ",".join(str(int(x)) for x in sorted(set(scope_codes)))
        d_raw = client.query(
            f"""
            SELECT COD_EMPRESA, COD_FILIAL, COD_LOCAL, STA_DESC, COD_DESC, PRIORIDADE,
                   VLR_DESCONTO, DAT_ULT_ATL, NOM_USU, COD_PDV, DAT_VENC_POLITICADESC
            FROM NF_SERIEPARAM_DESC WITH (NOLOCK)
            WHERE ({pdv_cond})
              AND RTRIM(LTRIM(UPPER(STA_DESC))) = %s
              AND COD_DESC IN ({in_str})
            """,
            (sta_u,),
            max_rows=50000,
        )
        a_raw = client.query(
            f"""
            SELECT COD_EMPRESA, COD_FILIAL, COD_PDV, STA, CODIGO,
                   VLR_ACRESCIMO, DAT_VENC_POLITICA, DAT_ULT_ATL, NOM_USU
            FROM NF_SERIEPARAM_ASC WITH (NOLOCK)
            WHERE ({pdv_cond})
              AND RTRIM(LTRIM(UPPER(STA))) = %s
              AND CODIGO IN ({in_str})
            """,
            (sta_u,),
            max_rows=50000,
        )
        desc_rows = [_serialize_horus_backup_row(r) for r in d_raw]
        asc_rows = [_serialize_horus_backup_row(r) for r in a_raw]

    return {
        "mode": mode,
        "captured_at": _fmt_dt_brt(_now_brt()),
        "pdvs": [
            {
                "cod_empresa": p["cod_empresa"],
                "cod_filial": p["cod_filial"],
                "cod_local": p["cod_local"],
                "cod_pdv": p["cod_pdv"],
                "desc_pdv": p["desc_pdv"],
            }
            for p in pdvs
        ],
        "affected_item_codes": sorted({int(x) for x in (item_codes or [])}),
        "affected_scope": {"sta": scope_sta.strip().upper(), "codes": sorted({int(x) for x in (scope_codes or [])})} if scope_sta else None,
        "desc_rows": desc_rows,
        "asc_rows": asc_rows,
    }


def _update_batch_progress(
    db: Session,
    batch_id: int,
    *,
    status: Optional[str] = None,
    progress_pct: Optional[int] = None,
    progress_stage: Optional[str] = None,
    processed_operations: Optional[int] = None,
    validated_operations: Optional[int] = None,
    total_operations: Optional[int] = None,
    total_items: Optional[int] = None,
    summary: Optional[Dict[str, Any]] = None,
    backup_snapshot: Optional[Dict[str, Any]] = None,
    validation_report: Optional[Dict[str, Any]] = None,
    error_message: Optional[str] = None,
    finished: bool = False,
) -> None:
    b = db.query(HorusPdvPricingBatch).filter(HorusPdvPricingBatch.id == batch_id).first()
    if not b:
        return
    if status is not None:
        b.status = status
    if progress_pct is not None:
        b.progress_pct = max(0, min(100, int(progress_pct)))
    if progress_stage is not None:
        b.progress_stage = progress_stage[:250]
    if processed_operations is not None:
        b.processed_operations = int(processed_operations)
    if validated_operations is not None:
        b.validated_operations = int(validated_operations)
    if total_operations is not None:
        b.total_operations = int(total_operations)
    if total_items is not None:
        b.total_items = int(total_items)
    if summary is not None:
        b.summary = summary
    if backup_snapshot is not None:
        b.backup_snapshot = backup_snapshot
    if validation_report is not None:
        b.validation_report = validation_report
    if error_message is not None:
        b.error_message = error_message
    if finished:
        b.finished_at = _now_brt()
    db.commit()


def _sql_upsert_desc(
    cur: Any,
    emp: int,
    fil: int,
    cod_local: int,
    cod_pdv: int,
    sta: str,
    cod_desc: int,
    vlr_desc: float,
    venc_sql: str,
    user_tag: str,
    prioridade: int,
) -> None:
    """
    Upsert seguro respeitando PK_NF_SERIEPARAM_DESC:
    (COD_EMPRESA, COD_FILIAL, COD_LOCAL, STA_DESC, COD_DESC, COD_PDV).
    """
    cur.execute(
        """
        IF EXISTS (
            SELECT 1 FROM NF_SERIEPARAM_DESC
            WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_LOCAL = %s
              AND STA_DESC = %s AND COD_DESC = %s AND COD_PDV = %s
        )
            UPDATE NF_SERIEPARAM_DESC
               SET VLR_DESCONTO = %s,
                   DAT_VENC_POLITICADESC = CONVERT(DATETIME, %s, 120),
                   DAT_ULT_ATL = GETDATE(),
                   NOM_USU = %s
             WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_LOCAL = %s
               AND STA_DESC = %s AND COD_DESC = %s AND COD_PDV = %s
        ELSE
            INSERT INTO NF_SERIEPARAM_DESC (
                COD_EMPRESA, COD_FILIAL, COD_LOCAL, STA_DESC, COD_DESC,
                PRIORIDADE, VLR_DESCONTO, DAT_ULT_ATL, NOM_USU, COD_PDV, DAT_VENC_POLITICADESC
            ) VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, GETDATE(), %s, %s, CONVERT(DATETIME, %s, 120)
            )
        """,
        (
            emp, fil, cod_local, sta, cod_desc, cod_pdv,
            round(float(vlr_desc), 4), venc_sql, user_tag,
            emp, fil, cod_local, sta, cod_desc, cod_pdv,
            emp, fil, cod_local, sta, cod_desc,
            int(prioridade), round(float(vlr_desc), 4), user_tag, cod_pdv, venc_sql,
        ),
    )


def _sql_upsert_asc(
    cur: Any,
    emp: int,
    fil: int,
    cod_pdv: int,
    sta: str,
    codigo: int,
    vlr_asc: float,
    venc_sql: str,
    user_tag: str,
) -> None:
    """
    Upsert seguro para NF_SERIEPARAM_ASC (tabela sem PK nativa no Horus):
    remove eventuais duplicatas exatas da chave antes de inserir, garantindo unicidade.
    """
    cur.execute(
        """
        DELETE FROM NF_SERIEPARAM_ASC
        WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s
          AND RTRIM(LTRIM(UPPER(STA))) = %s AND CODIGO = %s
        """,
        (emp, fil, cod_pdv, sta, codigo),
    )
    cur.execute(
        """
        INSERT INTO NF_SERIEPARAM_ASC (
            COD_EMPRESA, COD_FILIAL, COD_PDV, STA, CODIGO,
            VLR_ACRESCIMO, DAT_VENC_POLITICA, DAT_ULT_ATL, NOM_USU
        ) VALUES (
            %s, %s, %s, %s, %s,
            %s, CONVERT(DATETIME, %s, 120), GETDATE(), %s
        )
        """,
        (emp, fil, cod_pdv, sta, codigo, round(float(vlr_asc), 4), venc_sql, user_tag),
    )


def _validate_written_ops_in_horus(
    client: HorusSQLClient,
    expected_ops: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Re-consulta o Horus após gravação e valida se todos os registros aplicados/removidos
    estão exatamente conforme esperado (tolerância de 0.001 no percentual).
    """
    if not expected_ops:
        return {"verified": True, "checked_ops": 0, "matched_ops": 0, "mismatches": []}

    # Agrupa por PDV + tabela + sta para consultar em lote
    by_pdv: Dict[Tuple[int, int, int], List[Dict[str, Any]]] = {}
    for op in expected_ops:
        k = (int(op["cod_empresa"]), int(op["cod_filial"]), int(op["cod_pdv"]))
        by_pdv.setdefault(k, []).append(op)

    checked = 0
    matched = 0
    mismatches: List[Dict[str, Any]] = []

    for (emp, fil, cod_pdv), ops in by_pdv.items():
        desc_codes_by_sta: Dict[str, Set[int]] = {}
        asc_codes_by_sta: Dict[str, Set[int]] = {}
        for op in ops:
            if op["table"] == "DESC":
                desc_codes_by_sta.setdefault(op["sta"], set()).add(int(op["codigo"]))
            else:
                asc_codes_by_sta.setdefault(op["sta"], set()).add(int(op["codigo"]))

        actual_desc: Dict[Tuple[str, int], float] = {}
        for sta, codes in desc_codes_by_sta.items():
            c_list = sorted(codes)
            for idx in range(0, len(c_list), 400):
                in_str = ",".join(str(x) for x in c_list[idx:idx + 400])
                rows = client.query(
                    f"""
                    SELECT RTRIM(LTRIM(UPPER(STA_DESC))) AS STA, COD_DESC, VLR_DESCONTO
                    FROM NF_SERIEPARAM_DESC WITH (NOLOCK)
                    WHERE COD_EMPRESA = {emp} AND COD_FILIAL = {fil} AND COD_PDV = {cod_pdv}
                      AND RTRIM(LTRIM(UPPER(STA_DESC))) = %s
                      AND COD_DESC IN ({in_str})
                    """,
                    (sta,),
                    max_rows=5000,
                )
                for r in rows:
                    actual_desc[(r["STA"], int(r["COD_DESC"]))] = _to_float(r.get("VLR_DESCONTO"))

        actual_asc: Dict[Tuple[str, int], float] = {}
        for sta, codes in asc_codes_by_sta.items():
            c_list = sorted(codes)
            for idx in range(0, len(c_list), 400):
                in_str = ",".join(str(x) for x in c_list[idx:idx + 400])
                rows = client.query(
                    f"""
                    SELECT RTRIM(LTRIM(UPPER(STA))) AS STA, CODIGO, VLR_ACRESCIMO
                    FROM NF_SERIEPARAM_ASC WITH (NOLOCK)
                    WHERE COD_EMPRESA = {emp} AND COD_FILIAL = {fil} AND COD_PDV = {cod_pdv}
                      AND RTRIM(LTRIM(UPPER(STA))) = %s
                      AND CODIGO IN ({in_str})
                    """,
                    (sta,),
                    max_rows=5000,
                )
                for r in rows:
                    actual_asc[(r["STA"], int(r["CODIGO"]))] = _to_float(r.get("VLR_ACRESCIMO"))

        for op in ops:
            checked += 1
            store = actual_desc if op["table"] == "DESC" else actual_asc
            key = (op["sta"], int(op["codigo"]))
            if op["expect"] == "DELETED":
                if key not in store:
                    matched += 1
                else:
                    if len(mismatches) < 50:
                        mismatches.append({**op, "actual": store[key], "reason": "Registro ainda presente após exclusão"})
            else:
                exp_val = float(op["expected_pct"])
                if key in store and abs(store[key] - exp_val) <= 0.002:
                    matched += 1
                else:
                    if len(mismatches) < 50:
                        mismatches.append({**op, "actual": store.get(key), "reason": "Valor divergente ou ausente após gravação"})

    return {
        "verified": len(mismatches) == 0 and checked == matched,
        "checked_ops": checked,
        "matched_ops": matched,
        "mismatches": mismatches,
    }


def _run_apply_items_job(
    batch_id: int,
    company_id: int,
    action_type: str,
    target_pdvs: List[Dict[str, Any]],
    items_input: List[Dict[str, Any]],
    branch_pairs: List[Tuple[int, int]],
    venc_sql: str,
    user_tag: str,
    allow_markup: bool,
    clear_markups_on_replace: bool,
    clear_non_item_on_replace: bool,
    remove_discounts: bool,
    remove_markups: bool,
) -> None:
    db = SessionLocal()
    wrote_any = False
    try:
        client = HorusSQLClient(db, company_id, pool_slot=f"pdv_pricing_job_{batch_id}")
        item_codes = sorted({int(i["cod_item"]) for i in items_input})

        # ── FASE 1: BACKUP OBRIGATÓRIO ANTES DE QUALQUER ALTERAÇÃO ───────────
        _update_batch_progress(
            db, batch_id,
            status="BACKING_UP",
            progress_pct=5,
            progress_stage="Capturando backup de segurança no Horus antes de gravar...",
        )
        backup_mode = "FULL_PDVS" if action_type == "REPLACE_ALL_PDVS" else "ITEMS"
        snapshot = _capture_horus_backup_snapshot(
            client, target_pdvs, mode=backup_mode, item_codes=item_codes
        )
        _update_batch_progress(
            db, batch_id,
            progress_pct=18,
            progress_stage=f"Backup salvo ({len(snapshot['desc_rows'])} descontos e {len(snapshot['asc_rows'])} acréscimos). Preparando cálculos por PDV...",
            backup_snapshot=snapshot,
        )

        # ── FASE 2: PROCESSAMENTO POR PDV ────────────────────────────────────
        _update_batch_progress(db, batch_id, status="PROCESSING", progress_pct=20)

        meta_map: Dict[int, Dict[str, Any]] = {}
        desc_map: Dict[Tuple[int, int, int], Dict[str, Dict[int, Dict[str, Any]]]] = {}
        asc_map: Dict[Tuple[int, int, int], Dict[str, Dict[int, Dict[str, Any]]]] = {}

        if action_type != "REMOVE_ITEMS" and item_codes:
            meta_map = _fetch_items_metadata_by_codes(
                client, item_codes, branch_pairs,
                target_pdvs[0]["cod_empresa"], target_pdvs[0]["cod_filial"],
            )
            desc_map, asc_map = _load_active_rules_for_pdvs(client, target_pdvs, item_codes=item_codes)

        total_ops = max(1, len(target_pdvs) * max(1, len(items_input)))
        _update_batch_progress(db, batch_id, total_operations=total_ops, total_items=len(items_input))

        processed = 0
        discounts_written = 0
        markups_written = 0
        removed_count = 0
        skipped_markup_blocked = 0
        skipped_errors = 0
        expected_validation_ops: List[Dict[str, Any]] = []

        # Deduplica input por cod_item
        items_by_code = {int(i["cod_item"]): i for i in items_input}

        for pdv_idx, pdv in enumerate(target_pdvs, start=1):
            emp = int(pdv["cod_empresa"])
            fil = int(pdv["cod_filial"])
            cod_local = int(pdv["cod_local"])
            cod_pdv = int(pdv["cod_pdv"])
            pk = (emp, fil, cod_pdv)

            _update_batch_progress(
                db, batch_id,
                progress_pct=20 + int((pdv_idx - 1) / max(1, len(target_pdvs)) * 65),
                progress_stage=f"Processando PDV {pdv_idx}/{len(target_pdvs)}: {pdv['desc_pdv']} (Emp {emp}/Fil {fil})...",
                processed_operations=processed,
            )

            entry = client._get_connection_entry()
            with entry["lock"]:
                conn = entry["conn"]
                try:
                    cur = conn.cursor()

                    # Próxima PRIORIDADE para novos itens neste PDV
                    cur.execute(
                        """
                        SELECT ISNULL(MAX(PRIORIDADE), 10) AS MAX_P
                        FROM NF_SERIEPARAM_DESC
                        WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s
                        """,
                        (emp, fil, cod_pdv),
                    )
                    max_p_row = cur.fetchone()
                    next_prio = int((max_p_row["MAX_P"] if isinstance(max_p_row, dict) else max_p_row[0]) or 10) + 1

                    # Se REPLACE_ALL_PDVS: limpa regras anteriores deste PDV primeiro
                    if action_type == "REPLACE_ALL_PDVS":
                        wrote_any = True
                        if clear_non_item_on_replace:
                            cur.execute(
                                "DELETE FROM NF_SERIEPARAM_DESC WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s",
                                (emp, fil, cod_pdv),
                            )
                        else:
                            cur.execute(
                                "DELETE FROM NF_SERIEPARAM_DESC WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s AND RTRIM(LTRIM(UPPER(STA_DESC))) = 'ITEM'",
                                (emp, fil, cod_pdv),
                            )
                        removed_count += max(0, cur.rowcount or 0)

                        if clear_markups_on_replace:
                            if clear_non_item_on_replace:
                                cur.execute(
                                    "DELETE FROM NF_SERIEPARAM_ASC WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s",
                                    (emp, fil, cod_pdv),
                                )
                            else:
                                cur.execute(
                                    "DELETE FROM NF_SERIEPARAM_ASC WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s AND RTRIM(LTRIM(UPPER(STA))) = 'ITEM'",
                                    (emp, fil, cod_pdv),
                                )
                            removed_count += max(0, cur.rowcount or 0)

                    # Executa item por item dentro do PDV
                    for idx_in_pdv, (ci, it) in enumerate(items_by_code.items(), start=1):
                        if action_type == "REMOVE_ITEMS":
                            wrote_any = True
                            if remove_discounts:
                                cur.execute(
                                    """
                                    DELETE FROM NF_SERIEPARAM_DESC
                                    WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s
                                      AND RTRIM(LTRIM(UPPER(STA_DESC))) = 'ITEM' AND COD_DESC = %s
                                    """,
                                    (emp, fil, cod_pdv, ci),
                                )
                                removed_count += max(0, cur.rowcount or 0)
                                expected_validation_ops.append({
                                    "cod_empresa": emp, "cod_filial": fil, "cod_pdv": cod_pdv,
                                    "table": "DESC", "sta": "ITEM", "codigo": ci, "expect": "DELETED",
                                })
                            if remove_markups:
                                cur.execute(
                                    """
                                    DELETE FROM NF_SERIEPARAM_ASC
                                    WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s
                                      AND RTRIM(LTRIM(UPPER(STA))) = 'ITEM' AND CODIGO = %s
                                    """,
                                    (emp, fil, cod_pdv, ci),
                                )
                                removed_count += max(0, cur.rowcount or 0)
                                expected_validation_ops.append({
                                    "cod_empresa": emp, "cod_filial": fil, "cod_pdv": cod_pdv,
                                    "table": "ASC", "sta": "ITEM", "codigo": ci, "expect": "DELETED",
                                })
                            processed += 1
                            continue

                        m = meta_map.get(ci)
                        if not m:
                            skipped_errors += 1
                            processed += 1
                            continue

                        rules = _resolve_item_rules_on_pdv(
                            pk, ci, m["cod_tipo"], m["cod_editora"], desc_map, asc_map
                        )
                        ignore_inh_markup = (action_type == "REPLACE_ALL_PDVS" and clear_markups_on_replace and clear_non_item_on_replace)
                        if action_type == "REPLACE_ALL_PDVS" and clear_non_item_on_replace:
                            rules = {**rules, "inh_desc_pct": Decimal("0"), "inh_desc_scope": None}

                        calc = _compute_item_pricing_for_pdv(
                            vlr_capa=_to_dec(m["vlr_capa"]),
                            custo_medio=_to_dec(m["custo_medio"]),
                            rules=rules,
                            target_price=_to_dec(it["target_price"]) if it.get("target_price") is not None else None,
                            discount_pct=_to_dec(it["discount_pct"]) if it.get("discount_pct") is not None else None,
                            markup_pct=_to_dec(it["markup_pct"]) if it.get("markup_pct") is not None else None,
                            ignore_inherited_markup=ignore_inh_markup,
                        )
                        if calc.get("error"):
                            skipped_errors += 1
                            processed += 1
                            continue

                        if calc.get("requires_markup") and not allow_markup:
                            skipped_markup_blocked += 1
                            processed += 1
                            continue

                        wrote_any = True

                        # 1. Trata NF_SERIEPARAM_ASC
                        if calc["asc_action"] == "UPSERT_ITEM":
                            _sql_upsert_asc(cur, emp, fil, cod_pdv, "ITEM", ci, calc["calc_asc_pct"], venc_sql, user_tag)
                            markups_written += 1
                            expected_validation_ops.append({
                                "cod_empresa": emp, "cod_filial": fil, "cod_pdv": cod_pdv,
                                "table": "ASC", "sta": "ITEM", "codigo": ci,
                                "expect": "VALUE", "expected_pct": calc["calc_asc_pct"],
                            })
                        elif calc["asc_action"] == "DELETE_ITEM":
                            cur.execute(
                                """
                                DELETE FROM NF_SERIEPARAM_ASC
                                WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s
                                  AND RTRIM(LTRIM(UPPER(STA))) = 'ITEM' AND CODIGO = %s
                                """,
                                (emp, fil, cod_pdv, ci),
                            )
                            removed_count += max(0, cur.rowcount or 0)
                            expected_validation_ops.append({
                                "cod_empresa": emp, "cod_filial": fil, "cod_pdv": cod_pdv,
                                "table": "ASC", "sta": "ITEM", "codigo": ci, "expect": "DELETED",
                            })

                        # 2. Trata NF_SERIEPARAM_DESC
                        if calc["desc_action"] == "UPSERT_ITEM":
                            _sql_upsert_desc(
                                cur, emp, fil, cod_local, cod_pdv, "ITEM", ci,
                                calc["calc_desc_pct"], venc_sql, user_tag, next_prio,
                            )
                            next_prio += 1
                            discounts_written += 1
                            expected_validation_ops.append({
                                "cod_empresa": emp, "cod_filial": fil, "cod_pdv": cod_pdv,
                                "table": "DESC", "sta": "ITEM", "codigo": ci,
                                "expect": "VALUE", "expected_pct": calc["calc_desc_pct"],
                            })
                        elif calc["desc_action"] == "DELETE_ITEM":
                            cur.execute(
                                """
                                DELETE FROM NF_SERIEPARAM_DESC
                                WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s
                                  AND RTRIM(LTRIM(UPPER(STA_DESC))) = 'ITEM' AND COD_DESC = %s
                                """,
                                (emp, fil, cod_pdv, ci),
                            )
                            removed_count += max(0, cur.rowcount or 0)
                            expected_validation_ops.append({
                                "cod_empresa": emp, "cod_filial": fil, "cod_pdv": cod_pdv,
                                "table": "DESC", "sta": "ITEM", "codigo": ci, "expect": "DELETED",
                            })

                        processed += 1
                        if idx_in_pdv % 100 == 0:
                            conn.commit()
                            pct_now = 20 + int((processed / total_ops) * 65)
                            _update_batch_progress(
                                db, batch_id,
                                progress_pct=pct_now,
                                processed_operations=processed,
                                progress_stage=f"PDV {pdv_idx}/{len(target_pdvs)} ({pdv['desc_pdv']}): {idx_in_pdv}/{len(items_by_code)} itens...",
                            )

                    conn.commit()
                    cur.close()
                except Exception:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    raise

        # ── FASE 3: VALIDAÇÃO PÓS-GRAVAÇÃO NO HORUS ──────────────────────────
        _update_batch_progress(
            db, batch_id,
            status="VALIDATING",
            progress_pct=88,
            processed_operations=processed,
            progress_stage=f"Validando {len(expected_validation_ops)} operações diretamente no Horus...",
        )
        validation = _validate_written_ops_in_horus(client, expected_validation_ops)

        summary_data = {
            "discounts_written": discounts_written,
            "markups_written": markups_written,
            "removed_count": removed_count,
            "skipped_markup_blocked": skipped_markup_blocked,
            "skipped_errors": skipped_errors,
            "backup_desc_rows": len(snapshot["desc_rows"]),
            "backup_asc_rows": len(snapshot["asc_rows"]),
            "verified": validation["verified"],
        }

        final_stage = (
            f"Concluído e 100% validado no Horus ({validation['matched_ops']}/{validation['checked_ops']} conferidos)."
            if validation["verified"]
            else f"Concluído com {len(validation['mismatches'])} divergência(s) na validação pós-gravação."
        )
        _update_batch_progress(
            db, batch_id,
            status="COMPLETED",
            progress_pct=100,
            progress_stage=final_stage,
            processed_operations=processed,
            validated_operations=validation["matched_ops"],
            summary=summary_data,
            validation_report=validation,
            finished=True,
        )
    except Exception as exc:
        log.exception("[HorusPdvPricing] Falha no job batch_id=%s", batch_id)
        _update_batch_progress(
            db, batch_id,
            status="FAILED",
            progress_stage="Falha durante a execução do lote.",
            error_message=_format_horus_error("aplicar precificação nos PDVs", exc, wrote_to_horus=wrote_any),
            finished=True,
        )
    finally:
        db.close()


def _run_scope_native_job(
    batch_id: int,
    company_id: int,
    target_pdvs: List[Dict[str, Any]],
    sta: str,  # EDIT | TIPO
    scope_codes: List[int],
    operation: str,  # DISCOUNT_PCT | MARKUP_PCT | REMOVE
    value: Optional[float],
    venc_sql: str,
    user_tag: str,
) -> None:
    db = SessionLocal()
    wrote_any = False
    try:
        client = HorusSQLClient(db, company_id, pool_slot=f"pdv_pricing_job_{batch_id}")

        _update_batch_progress(
            db, batch_id,
            status="BACKING_UP",
            progress_pct=8,
            progress_stage=f"Capturando backup das regras de {sta} nos PDVs selecionados...",
        )
        snapshot = _capture_horus_backup_snapshot(
            client, target_pdvs, mode="SCOPE", scope_sta=sta, scope_codes=scope_codes
        )
        _update_batch_progress(
            db, batch_id,
            status="PROCESSING",
            progress_pct=25,
            backup_snapshot=snapshot,
            total_operations=len(target_pdvs) * len(scope_codes),
            total_items=len(scope_codes),
            progress_stage="Backup salvo. Gravando políticas no Horus...",
        )

        processed = 0
        discounts_written = 0
        markups_written = 0
        removed_count = 0
        expected_ops: List[Dict[str, Any]] = []

        for pdv_idx, pdv in enumerate(target_pdvs, start=1):
            emp, fil, cod_local, cod_pdv = int(pdv["cod_empresa"]), int(pdv["cod_filial"]), int(pdv["cod_local"]), int(pdv["cod_pdv"])
            entry = client._get_connection_entry()
            with entry["lock"]:
                conn = entry["conn"]
                try:
                    cur = conn.cursor()
                    for code in scope_codes:
                        wrote_any = True
                        if operation == "REMOVE":
                            cur.execute(
                                "DELETE FROM NF_SERIEPARAM_DESC WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s AND RTRIM(LTRIM(UPPER(STA_DESC))) = %s AND COD_DESC = %s",
                                (emp, fil, cod_pdv, sta, int(code)),
                            )
                            removed_count += max(0, cur.rowcount or 0)
                            cur.execute(
                                "DELETE FROM NF_SERIEPARAM_ASC WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s AND RTRIM(LTRIM(UPPER(STA))) = %s AND CODIGO = %s",
                                (emp, fil, cod_pdv, sta, int(code)),
                            )
                            removed_count += max(0, cur.rowcount or 0)
                            expected_ops.append({"cod_empresa": emp, "cod_filial": fil, "cod_pdv": cod_pdv, "table": "DESC", "sta": sta, "codigo": int(code), "expect": "DELETED"})
                            expected_ops.append({"cod_empresa": emp, "cod_filial": fil, "cod_pdv": cod_pdv, "table": "ASC", "sta": sta, "codigo": int(code), "expect": "DELETED"})
                        elif operation == "DISCOUNT_PCT":
                            _sql_upsert_desc(cur, emp, fil, cod_local, cod_pdv, sta, int(code), float(value or 0), venc_sql, user_tag, 2)
                            discounts_written += 1
                            expected_ops.append({"cod_empresa": emp, "cod_filial": fil, "cod_pdv": cod_pdv, "table": "DESC", "sta": sta, "codigo": int(code), "expect": "VALUE", "expected_pct": round(float(value or 0), 4)})
                        elif operation == "MARKUP_PCT":
                            _sql_upsert_asc(cur, emp, fil, cod_pdv, sta, int(code), float(value or 0), venc_sql, user_tag)
                            markups_written += 1
                            expected_ops.append({"cod_empresa": emp, "cod_filial": fil, "cod_pdv": cod_pdv, "table": "ASC", "sta": sta, "codigo": int(code), "expect": "VALUE", "expected_pct": round(float(value or 0), 4)})
                        processed += 1
                    conn.commit()
                    cur.close()
                except Exception:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    raise

            _update_batch_progress(
                db, batch_id,
                progress_pct=25 + int((pdv_idx / max(1, len(target_pdvs))) * 60),
                processed_operations=processed,
                progress_stage=f"PDV {pdv_idx}/{len(target_pdvs)} concluído ({pdv['desc_pdv']}).",
            )

        _update_batch_progress(db, batch_id, status="VALIDATING", progress_pct=90, progress_stage="Validando políticas gravadas no Horus...")
        validation = _validate_written_ops_in_horus(client, expected_ops)
        _update_batch_progress(
            db, batch_id,
            status="COMPLETED",
            progress_pct=100,
            processed_operations=processed,
            validated_operations=validation["matched_ops"],
            progress_stage="Concluído e 100% validado no Horus." if validation["verified"] else "Concluído com divergências na validação.",
            summary={
                "discounts_written": discounts_written,
                "markups_written": markups_written,
                "removed_count": removed_count,
                "backup_desc_rows": len(snapshot["desc_rows"]),
                "backup_asc_rows": len(snapshot["asc_rows"]),
                "verified": validation["verified"],
            },
            validation_report=validation,
            finished=True,
        )
    except Exception as exc:
        log.exception("[HorusPdvPricing] Falha no job scope batch_id=%s", batch_id)
        _update_batch_progress(
            db, batch_id,
            status="FAILED",
            progress_stage="Falha ao gravar políticas por escopo.",
            error_message=_format_horus_error("aplicar política por escopo no Horus", exc, wrote_to_horus=wrote_any),
            finished=True,
        )
    finally:
        db.close()


def _run_restore_backup_job(
    restore_batch_id: int,
    source_batch_id: int,
    company_id: int,
    source_snapshot: Dict[str, Any],
    user_tag: str,
) -> None:
    """
    Restaura exatamente o estado anterior salvo em `source_snapshot` (NF_SERIEPARAM_DESC e NF_SERIEPARAM_ASC),
    tirando antes um backup do estado atual para segurança dupla.
    """
    db = SessionLocal()
    wrote_any = False
    try:
        client = HorusSQLClient(db, company_id, pool_slot=f"pdv_pricing_restore_{restore_batch_id}")
        mode = source_snapshot.get("mode") or "ITEMS"
        pdvs = source_snapshot.get("pdvs") or []
        affected_items = source_snapshot.get("affected_item_codes") or []
        affected_scope = source_snapshot.get("affected_scope")

        _update_batch_progress(
            db, restore_batch_id,
            status="BACKING_UP",
            progress_pct=10,
            progress_stage="Salvando snapshot do estado atual antes de reverter...",
        )
        current_snap = _capture_horus_backup_snapshot(
            client, pdvs, mode=mode,
            item_codes=affected_items if mode == "ITEMS" else None,
            scope_sta=affected_scope["sta"] if affected_scope else None,
            scope_codes=affected_scope["codes"] if affected_scope else None,
        )
        _update_batch_progress(
            db, restore_batch_id,
            status="PROCESSING",
            progress_pct=25,
            backup_snapshot=current_snap,
            progress_stage="Revertendo registros no Horus para o backup anterior...",
        )

        desc_rows_to_restore = source_snapshot.get("desc_rows") or []
        asc_rows_to_restore = source_snapshot.get("asc_rows") or []
        total_ops = max(1, len(pdvs) + len(desc_rows_to_restore) + len(asc_rows_to_restore))
        _update_batch_progress(db, restore_batch_id, total_operations=total_ops)

        processed = 0
        expected_ops: List[Dict[str, Any]] = []

        # 1. Limpa o escopo afetado nos PDVs
        for pdv in pdvs:
            emp, fil, cod_pdv = int(pdv["cod_empresa"]), int(pdv["cod_filial"]), int(pdv["cod_pdv"])
            entry = client._get_connection_entry()
            with entry["lock"]:
                conn = entry["conn"]
                try:
                    cur = conn.cursor()
                    wrote_any = True
                    if mode == "FULL_PDVS":
                        cur.execute("DELETE FROM NF_SERIEPARAM_DESC WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s", (emp, fil, cod_pdv))
                        cur.execute("DELETE FROM NF_SERIEPARAM_ASC WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s", (emp, fil, cod_pdv))
                    elif mode == "ITEMS" and affected_items:
                        for idx in range(0, len(affected_items), 400):
                            in_str = ",".join(str(int(x)) for x in affected_items[idx:idx + 400])
                            cur.execute(
                                f"DELETE FROM NF_SERIEPARAM_DESC WHERE COD_EMPRESA = {emp} AND COD_FILIAL = {fil} AND COD_PDV = {cod_pdv} AND RTRIM(LTRIM(UPPER(STA_DESC))) = 'ITEM' AND COD_DESC IN ({in_str})"
                            )
                            cur.execute(
                                f"DELETE FROM NF_SERIEPARAM_ASC WHERE COD_EMPRESA = {emp} AND COD_FILIAL = {fil} AND COD_PDV = {cod_pdv} AND RTRIM(LTRIM(UPPER(STA))) = 'ITEM' AND CODIGO IN ({in_str})"
                            )
                    elif mode == "SCOPE" and affected_scope:
                        sta_u = str(affected_scope["sta"]).strip().upper()
                        in_str = ",".join(str(int(x)) for x in affected_scope["codes"])
                        cur.execute(
                            f"DELETE FROM NF_SERIEPARAM_DESC WHERE COD_EMPRESA = {emp} AND COD_FILIAL = {fil} AND COD_PDV = {cod_pdv} AND RTRIM(LTRIM(UPPER(STA_DESC))) = %s AND COD_DESC IN ({in_str})",
                            (sta_u,),
                        )
                        cur.execute(
                            f"DELETE FROM NF_SERIEPARAM_ASC WHERE COD_EMPRESA = {emp} AND COD_FILIAL = {fil} AND COD_PDV = {cod_pdv} AND RTRIM(LTRIM(UPPER(STA))) = %s AND CODIGO IN ({in_str})",
                            (sta_u,),
                        )
                    conn.commit()
                    cur.close()
                except Exception:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    raise
            processed += 1

        # 2. Re-insere linhas exatas de NF_SERIEPARAM_DESC e NF_SERIEPARAM_ASC
        entry = client._get_connection_entry()
        with entry["lock"]:
            conn = entry["conn"]
            try:
                cur = conn.cursor()
                for idx, r in enumerate(desc_rows_to_restore, start=1):
                    emp = int(r["COD_EMPRESA"])
                    fil = int(r["COD_FILIAL"])
                    cod_local = int(r["COD_LOCAL"])
                    sta = str(r["STA_DESC"]).strip().upper()
                    cod_desc = int(r["COD_DESC"])
                    cod_pdv = int(r["COD_PDV"])
                    vlr = float(r.get("VLR_DESCONTO") or 0)
                    prio = int(r.get("PRIORIDADE") or 10)
                    venc = r.get("DAT_VENC_POLITICADESC")
                    usu = (str(r.get("NOM_USU") or user_tag).strip())[:20]

                    if venc:
                        cur.execute(
                            """
                            INSERT INTO NF_SERIEPARAM_DESC (
                                COD_EMPRESA, COD_FILIAL, COD_LOCAL, STA_DESC, COD_DESC,
                                PRIORIDADE, VLR_DESCONTO, DAT_ULT_ATL, NOM_USU, COD_PDV, DAT_VENC_POLITICADESC
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, GETDATE(), %s, %s, CONVERT(DATETIME, %s, 120))
                            """,
                            (emp, fil, cod_local, sta, cod_desc, prio, round(vlr, 4), usu, cod_pdv, str(venc)[:19]),
                        )
                    else:
                        cur.execute(
                            """
                            INSERT INTO NF_SERIEPARAM_DESC (
                                COD_EMPRESA, COD_FILIAL, COD_LOCAL, STA_DESC, COD_DESC,
                                PRIORIDADE, VLR_DESCONTO, DAT_ULT_ATL, NOM_USU, COD_PDV, DAT_VENC_POLITICADESC
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, GETDATE(), %s, %s, NULL)
                            """,
                            (emp, fil, cod_local, sta, cod_desc, prio, round(vlr, 4), usu, cod_pdv),
                        )
                    if len(expected_ops) < 10000:
                        expected_ops.append({
                            "cod_empresa": emp, "cod_filial": fil, "cod_pdv": cod_pdv,
                            "table": "DESC", "sta": sta, "codigo": cod_desc,
                            "expect": "VALUE", "expected_pct": round(vlr, 4),
                        })
                    processed += 1
                    if idx % 200 == 0:
                        conn.commit()
                        _update_batch_progress(
                            db, restore_batch_id,
                            progress_pct=25 + int((processed / total_ops) * 60),
                            processed_operations=processed,
                            progress_stage=f"Restaurando descontos ({idx}/{len(desc_rows_to_restore)})...",
                        )

                for idx, r in enumerate(asc_rows_to_restore, start=1):
                    emp = int(r["COD_EMPRESA"])
                    fil = int(r["COD_FILIAL"])
                    cod_pdv = int(r["COD_PDV"])
                    sta = str(r["STA"]).strip().upper()
                    codigo = int(r["CODIGO"])
                    vlr = float(r.get("VLR_ACRESCIMO") or 0)
                    venc = r.get("DAT_VENC_POLITICA")
                    usu = (str(r.get("NOM_USU") or user_tag).strip())[:20]

                    if venc:
                        cur.execute(
                            """
                            INSERT INTO NF_SERIEPARAM_ASC (
                                COD_EMPRESA, COD_FILIAL, COD_PDV, STA, CODIGO,
                                VLR_ACRESCIMO, DAT_VENC_POLITICA, DAT_ULT_ATL, NOM_USU
                            ) VALUES (%s, %s, %s, %s, %s, %s, CONVERT(DATETIME, %s, 120), GETDATE(), %s)
                            """,
                            (emp, fil, cod_pdv, sta, codigo, round(vlr, 4), str(venc)[:19], usu),
                        )
                    else:
                        cur.execute(
                            """
                            INSERT INTO NF_SERIEPARAM_ASC (
                                COD_EMPRESA, COD_FILIAL, COD_PDV, STA, CODIGO,
                                VLR_ACRESCIMO, DAT_VENC_POLITICA, DAT_ULT_ATL, NOM_USU
                            ) VALUES (%s, %s, %s, %s, %s, %s, NULL, GETDATE(), %s)
                            """,
                            (emp, fil, cod_pdv, sta, codigo, round(vlr, 4), usu),
                        )
                    if len(expected_ops) < 10000:
                        expected_ops.append({
                            "cod_empresa": emp, "cod_filial": fil, "cod_pdv": cod_pdv,
                            "table": "ASC", "sta": sta, "codigo": codigo,
                            "expect": "VALUE", "expected_pct": round(vlr, 4),
                        })
                    processed += 1
                    if idx % 200 == 0:
                        conn.commit()
                        _update_batch_progress(
                            db, restore_batch_id,
                            progress_pct=25 + int((processed / total_ops) * 60),
                            processed_operations=processed,
                            progress_stage=f"Restaurando acréscimos ({idx}/{len(asc_rows_to_restore)})...",
                        )

                conn.commit()
                cur.close()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise

        _update_batch_progress(
            db, restore_batch_id,
            status="VALIDATING",
            progress_pct=90,
            processed_operations=processed,
            progress_stage="Validando restauração no Horus...",
        )
        validation = _validate_written_ops_in_horus(client, expected_ops)
        _update_batch_progress(
            db, restore_batch_id,
            status="COMPLETED",
            progress_pct=100,
            processed_operations=processed,
            validated_operations=validation["matched_ops"],
            progress_stage=f"Backup do lote #{source_batch_id} restaurado e validado no Horus!",
            summary={
                "restored_from_batch_id": source_batch_id,
                "restored_desc_rows": len(desc_rows_to_restore),
                "restored_asc_rows": len(asc_rows_to_restore),
                "verified": validation["verified"],
            },
            validation_report=validation,
            finished=True,
        )
    except Exception as exc:
        log.exception("[HorusPdvPricing] Falha ao restaurar backup batch_id=%s", restore_batch_id)
        _update_batch_progress(
            db, restore_batch_id,
            status="FAILED",
            progress_stage="Falha durante a restauração do backup.",
            error_message=_format_horus_error("restaurar backup no Horus", exc, wrote_to_horus=wrote_any),
            finished=True,
        )
    finally:
        db.close()


# ── Endpoints de Execução (Jobs), Progresso, Histórico e Rollback ─────────────

@router.post("/apply")
def start_apply_pricing_job(
    payload: ApplyPricingRequest,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Inicia job em background para aplicar, substituir ou remover precificação de itens nos PDVs."""
    cid = _resolve_company_id(current_user, company_id)
    settings = _ensure_feature_enabled(db, current_user, cid)
    branches, branch_pairs = _get_allowed_branch_pairs(db, cid, settings)
    branch_name_map = {(b["cod_empresa"], b["cod_filial"]): b["nome"] for b in branches}

    action = payload.action_type.strip().upper()
    if action not in ("APPLY_ITEMS", "APPLY_SPREADSHEET", "REPLACE_ALL_PDVS", "REMOVE_ITEMS"):
        raise HTTPException(status_code=422, detail=f"action_type inválido: '{payload.action_type}'.")
    if action != "REPLACE_ALL_PDVS" and not payload.items:
        raise HTTPException(status_code=422, detail="Selecione ao menos um item para processar.")

    exp_mode, exp_dt, venc_sql = _resolve_expiration(payload.expiration_mode, payload.expiration_date)

    try:
        client = HorusSQLClient(db, cid, pool_slot="pdv_pricing_read")
        allowed_pdvs = _fetch_horus_pricing_pdvs(client, branch_pairs, branch_name_map)
        target_pdvs = _validate_target_pdvs([p.dict() for p in payload.target_pdvs], allowed_pdvs)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=_format_horus_error("validar PDVs de destino no Horus", exc, wrote_to_horus=False),
        )

    user_tag = _horus_user_tag(current_user)
    user_name = getattr(current_user, "name", None) or getattr(current_user, "email", None) or user_tag
    default_titles = {
        "APPLY_ITEMS": f"Precificação Direta ({len(payload.items)} itens em {len(target_pdvs)} PDVs)",
        "APPLY_SPREADSHEET": f"Precificação via Planilha ({len(payload.items)} itens em {len(target_pdvs)} PDVs)",
        "REPLACE_ALL_PDVS": f"Substituição Total ({len(payload.items)} itens em {len(target_pdvs)} PDVs)",
        "REMOVE_ITEMS": f"Remoção de Políticas ({len(payload.items)} itens em {len(target_pdvs)} PDVs)",
    }

    batch = HorusPdvPricingBatch(
        company_id=cid,
        created_by_user_id=getattr(current_user, "id", None),
        created_by_name=str(user_name)[:120],
        action_type=action,
        title=(payload.title or default_titles[action])[:255],
        status="PENDING",
        progress_pct=1,
        progress_stage="Lote criado. Iniciando backup pré-execução...",
        total_pdvs=len(target_pdvs),
        total_items=len(payload.items),
        total_operations=max(1, len(target_pdvs) * max(1, len(payload.items))),
        expiration_mode=exp_mode,
        expiration_date=exp_dt,
        target_pdvs=target_pdvs,
        applied_payload={
            "items_count": len(payload.items),
            "allow_markup": payload.allow_markup,
            "clear_markups_on_replace": payload.clear_markups_on_replace,
            "clear_non_item_on_replace": payload.clear_non_item_on_replace,
            "remove_discounts": payload.remove_discounts,
            "remove_markups": payload.remove_markups,
            "sample_items": [i.dict() for i in payload.items[:50]],
        },
        started_at=_now_brt(),
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)

    t = threading.Thread(
        target=_run_apply_items_job,
        args=(
            batch.id,
            cid,
            action,
            target_pdvs,
            [i.dict() for i in payload.items],
            branch_pairs,
            venc_sql,
            user_tag,
            payload.allow_markup,
            payload.clear_markups_on_replace,
            payload.clear_non_item_on_replace,
            payload.remove_discounts,
            payload.remove_markups,
        ),
        daemon=True,
    )
    t.start()

    return {"batch_id": batch.id, "status": batch.status, "title": batch.title}


@router.post("/apply-scope")
def start_apply_scope_rule_job(
    payload: ApplyScopeRuleRequest,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Aplica (ou remove) precificação por Editora, Assunto (Gênero), Grupo ou Tipo:
      - NATIVE_POLICY (para EDIT e TIPO): grava regra nativa em NF_SERIEPARAM_DESC / NF_SERIEPARAM_ASC.
      - EXPAND_ITEMS (para EDIT, GENERO, GRUPO, TIPO): expande os itens daquele filtro no Horus
        e aplica item a item (suporta Preço Fixo, % Desconto, % Acréscimo ou Remoção).
    """
    cid = _resolve_company_id(current_user, company_id)
    settings = _ensure_feature_enabled(db, current_user, cid)
    branches, branch_pairs = _get_allowed_branch_pairs(db, cid, settings)
    branch_name_map = {(b["cod_empresa"], b["cod_filial"]): b["nome"] for b in branches}

    scope_type = payload.scope_type.strip().upper()
    apply_mode = payload.apply_mode.strip().upper()
    op = payload.operation.strip().upper()

    if scope_type not in ("EDIT", "GENERO", "GRUPO", "TIPO"):
        raise HTTPException(status_code=422, detail="scope_type inválido. Use EDIT, GENERO, GRUPO ou TIPO.")
    if not payload.scope_codes:
        raise HTTPException(status_code=422, detail="Selecione ao menos um código de Editora/Assunto/Grupo/Tipo.")
    if op not in ("DISCOUNT_PCT", "MARKUP_PCT", "FIXED_PRICE", "REMOVE"):
        raise HTTPException(status_code=422, detail="Operação inválida.")
    if op != "REMOVE" and (payload.value is None or float(payload.value) <= 0):
        raise HTTPException(status_code=422, detail="Informe um valor/percentual maior que zero.")

    # GENERO, GRUPO e FIXED_PRICE sempre operam via expansão de itens (nativo do Horus é EDIT/TIPO para %)
    if scope_type in ("GENERO", "GRUPO") or op == "FIXED_PRICE":
        apply_mode = "EXPAND_ITEMS"

    exp_mode, exp_dt, venc_sql = _resolve_expiration(payload.expiration_mode, payload.expiration_date)
    user_tag = _horus_user_tag(current_user)
    user_name = getattr(current_user, "name", None) or getattr(current_user, "email", None) or user_tag

    try:
        client = HorusSQLClient(db, cid, pool_slot="pdv_pricing_read")
        allowed_pdvs = _fetch_horus_pricing_pdvs(client, branch_pairs, branch_name_map)
        target_pdvs = _validate_target_pdvs([p.dict() for p in payload.target_pdvs], allowed_pdvs)

        if apply_mode == "NATIVE_POLICY":
            batch = HorusPdvPricingBatch(
                company_id=cid,
                created_by_user_id=getattr(current_user, "id", None),
                created_by_name=str(user_name)[:120],
                action_type="APPLY_SCOPE_RULE",
                title=(payload.title or f"Regra por {scope_type} ({op} {payload.value or ''}) em {len(target_pdvs)} PDVs")[:255],
                status="PENDING",
                progress_pct=1,
                progress_stage="Iniciando backup das regras atuais...",
                total_pdvs=len(target_pdvs),
                total_items=len(payload.scope_codes),
                total_operations=len(target_pdvs) * len(payload.scope_codes),
                expiration_mode=exp_mode,
                expiration_date=exp_dt,
                target_pdvs=target_pdvs,
                applied_payload=payload.dict(),
                started_at=_now_brt(),
            )
            db.add(batch)
            db.commit()
            db.refresh(batch)

            t = threading.Thread(
                target=_run_scope_native_job,
                args=(batch.id, cid, target_pdvs, scope_type, [int(x) for x in payload.scope_codes], op, payload.value, venc_sql, user_tag),
                daemon=True,
            )
            t.start()
            return {"batch_id": batch.id, "status": batch.status, "title": batch.title, "mode": "NATIVE_POLICY"}

        # EXPAND_ITEMS: consulta itens no Horus correspondentes ao escopo selecionado
        col_map = {
            "EDIT": "I.COD_EDITORA",
            "GENERO": "I.COD_GENERO",
            "GRUPO": "I.COD_GRUPO_ITEM",
            "TIPO": "I.COD_TIPO",
        }
        in_str = ",".join(str(int(x)) for x in sorted(set(payload.scope_codes)))
        stock_filter = ""
        if payload.only_with_stock:
            s_emp = int(payload.stock_cod_empresa or target_pdvs[0]["cod_empresa"])
            s_fil = int(payload.stock_cod_filial or target_pdvs[0]["cod_filial"])
            stock_filter = f"""
                AND EXISTS (
                    SELECT 1 FROM TABELA_SALDO_ITENS_GERAL S WITH (NOLOCK)
                    WHERE S.COD_ITEM = I.COD_ITEM AND S.COD_EMPRESA = {s_emp} AND S.COD_FILIAL = {s_fil}
                      AND (ISNULL(S.SALDO_VENDAVEL, 0) - ISNULL(S.SALDO_RESERVADO_VENDA, 0)) > 0
                )
            """
        matched = client.query(
            f"""
            SELECT TOP 15000 I.COD_ITEM
            FROM ITENS_ESTOQUE I WITH (NOLOCK)
            WHERE {col_map[scope_type]} IN ({in_str})
            {stock_filter}
            """,
            max_rows=15000,
        )
        cod_items = [int(r["COD_ITEM"]) for r in matched]
        if not cod_items:
            raise HTTPException(status_code=404, detail="Nenhum item encontrado no Horus para o filtro selecionado.")

        items_input: List[Dict[str, Any]] = []
        for ci in cod_items:
            if op == "FIXED_PRICE":
                items_input.append({"cod_item": ci, "target_price": float(payload.value)})
            elif op == "DISCOUNT_PCT":
                items_input.append({"cod_item": ci, "discount_pct": float(payload.value)})
            elif op == "MARKUP_PCT":
                items_input.append({"cod_item": ci, "markup_pct": float(payload.value)})
            else:
                items_input.append({"cod_item": ci})

        action = "REMOVE_ITEMS" if op == "REMOVE" else "APPLY_SCOPE_RULE"
        batch = HorusPdvPricingBatch(
            company_id=cid,
            created_by_user_id=getattr(current_user, "id", None),
            created_by_name=str(user_name)[:120],
            action_type=action,
            title=(payload.title or f"Regra em Lote por {scope_type} ({len(cod_items)} itens em {len(target_pdvs)} PDVs)")[:255],
            status="PENDING",
            progress_pct=1,
            progress_stage="Iniciando backup dos itens afetados...",
            total_pdvs=len(target_pdvs),
            total_items=len(cod_items),
            total_operations=len(target_pdvs) * len(cod_items),
            expiration_mode=exp_mode,
            expiration_date=exp_dt,
            target_pdvs=target_pdvs,
            applied_payload={**payload.dict(), "expanded_items_count": len(cod_items)},
            started_at=_now_brt(),
        )
        db.add(batch)
        db.commit()
        db.refresh(batch)

        t = threading.Thread(
            target=_run_apply_items_job,
            args=(
                batch.id,
                cid,
                "REMOVE_ITEMS" if op == "REMOVE" else "APPLY_ITEMS",
                target_pdvs,
                items_input,
                branch_pairs,
                venc_sql,
                user_tag,
                payload.allow_markup,
                False,
                False,
                True,
                True,
            ),
            daemon=True,
        )
        t.start()
        return {"batch_id": batch.id, "status": batch.status, "title": batch.title, "mode": "EXPAND_ITEMS", "items_count": len(cod_items)}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=_format_horus_error("iniciar aplicação por escopo no Horus", exc, wrote_to_horus=False),
        )


@router.post("/remove-policies")
def remove_specific_policies_job(
    payload: RemovePoliciesRequest,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Remove políticas específicas (DESC ou ASC, qualquer escopo ITEM/EDIT/TIPO/GENE) nos PDVs escolhidos com backup."""
    cid = _resolve_company_id(current_user, company_id)
    settings = _ensure_feature_enabled(db, current_user, cid)
    branches, branch_pairs = _get_allowed_branch_pairs(db, cid, settings)
    branch_name_map = {(b["cod_empresa"], b["cod_filial"]): b["nome"] for b in branches}

    if not payload.rules:
        raise HTTPException(status_code=422, detail="Selecione ao menos uma política para remover.")

    try:
        client = HorusSQLClient(db, cid, pool_slot="pdv_pricing_read")
        allowed_pdvs = _fetch_horus_pricing_pdvs(client, branch_pairs, branch_name_map)
        target_pdvs = _validate_target_pdvs([p.dict() for p in payload.target_pdvs], allowed_pdvs)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=_format_horus_error("validar PDVs", exc, wrote_to_horus=False))

    # Se todas são ITEM, reutiliza fluxo padrão de REMOVE_ITEMS; caso contrário executa via scope job agrupado
    item_codes = sorted({int(r.codigo) for r in payload.rules if r.sta.strip().upper() == "ITEM"})
    non_item_rules = [r for r in payload.rules if r.sta.strip().upper() != "ITEM"]

    user_tag = _horus_user_tag(current_user)
    user_name = getattr(current_user, "name", None) or getattr(current_user, "email", None) or user_tag

    if not non_item_rules and item_codes:
        rm_desc = any(r.table.upper() == "DESC" for r in payload.rules)
        rm_asc = any(r.table.upper() == "ASC" for r in payload.rules)
        batch = HorusPdvPricingBatch(
            company_id=cid,
            created_by_user_id=getattr(current_user, "id", None),
            created_by_name=str(user_name)[:120],
            action_type="REMOVE_ITEMS",
            title=(payload.title or f"Remoção de {len(item_codes)} item(ns) em {len(target_pdvs)} PDV(s)")[:255],
            status="PENDING",
            progress_pct=1,
            progress_stage="Iniciando backup pré-remoção...",
            total_pdvs=len(target_pdvs),
            total_items=len(item_codes),
            total_operations=len(target_pdvs) * len(item_codes),
            target_pdvs=target_pdvs,
            applied_payload=payload.dict(),
            started_at=_now_brt(),
        )
        db.add(batch)
        db.commit()
        db.refresh(batch)
        t = threading.Thread(
            target=_run_apply_items_job,
            args=(batch.id, cid, "REMOVE_ITEMS", target_pdvs, [{"cod_item": c} for c in item_codes], branch_pairs, NO_EXPIRATION_SQL_STR, user_tag, False, False, False, rm_desc, rm_asc),
            daemon=True,
        )
        t.start()
        return {"batch_id": batch.id, "status": batch.status, "title": batch.title}

    # Regras não-ITEM (ex.: EDIT / TIPO)
    first_sta = non_item_rules[0].sta.strip().upper()
    codes = sorted({int(r.codigo) for r in non_item_rules if r.sta.strip().upper() == first_sta})
    batch = HorusPdvPricingBatch(
        company_id=cid,
        created_by_user_id=getattr(current_user, "id", None),
        created_by_name=str(user_name)[:120],
        action_type="REMOVE_ITEMS",
        title=(payload.title or f"Remoção de políticas {first_sta} ({len(codes)}) em {len(target_pdvs)} PDV(s)")[:255],
        status="PENDING",
        progress_pct=1,
        progress_stage="Iniciando backup pré-remoção...",
        total_pdvs=len(target_pdvs),
        total_items=len(codes),
        total_operations=len(target_pdvs) * len(codes),
        target_pdvs=target_pdvs,
        applied_payload=payload.dict(),
        started_at=_now_brt(),
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)
    t = threading.Thread(
        target=_run_scope_native_job,
        args=(batch.id, cid, target_pdvs, first_sta, codes, "REMOVE", None, NO_EXPIRATION_SQL_STR, user_tag),
        daemon=True,
    )
    t.start()
    return {"batch_id": batch.id, "status": batch.status, "title": batch.title}


@router.get("/jobs/{batch_id}")
def get_pricing_job_status(
    batch_id: int,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Endpoint leve de polling para barra de progresso e resultado da validação pós-gravação."""
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)
    b = db.query(HorusPdvPricingBatch).filter(
        HorusPdvPricingBatch.id == batch_id,
        HorusPdvPricingBatch.company_id == cid,
    ).first()
    if not b:
        raise HTTPException(status_code=404, detail="Lote não encontrado.")

    snap = b.backup_snapshot or {}
    return {
        "id": b.id,
        "action_type": b.action_type,
        "title": b.title,
        "status": b.status,
        "progress_pct": b.progress_pct,
        "progress_stage": b.progress_stage,
        "total_pdvs": b.total_pdvs,
        "total_items": b.total_items,
        "total_operations": b.total_operations,
        "processed_operations": b.processed_operations,
        "validated_operations": b.validated_operations,
        "expiration_mode": b.expiration_mode,
        "expiration_date": _fmt_date_iso(b.expiration_date),
        "summary": b.summary or {},
        "validation_report": b.validation_report or {},
        "has_backup": bool(snap.get("pdvs")),
        "backup_counts": {
            "desc_rows": len(snap.get("desc_rows") or []),
            "asc_rows": len(snap.get("asc_rows") or []),
        },
        "restored_from_batch_id": b.restored_from_batch_id,
        "error_message": b.error_message,
        "created_by_name": b.created_by_name,
        "created_at": _fmt_dt_brt(b.created_at),
        "finished_at": _fmt_dt_brt(b.finished_at),
    }


@router.get("/batches")
def list_pricing_batches_and_backups(
    limit: int = Query(50, ge=5, le=200),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Lista histórico de lotes executados, status de validação e backups disponíveis para restauração."""
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)
    rows = (
        db.query(HorusPdvPricingBatch)
        .filter(HorusPdvPricingBatch.company_id == cid)
        .order_by(HorusPdvPricingBatch.id.desc())
        .limit(limit)
        .all()
    )
    out = []
    for b in rows:
        snap = b.backup_snapshot or {}
        out.append({
            "id": b.id,
            "action_type": b.action_type,
            "title": b.title,
            "status": b.status,
            "progress_pct": b.progress_pct,
            "progress_stage": b.progress_stage,
            "total_pdvs": b.total_pdvs,
            "total_items": b.total_items,
            "total_operations": b.total_operations,
            "processed_operations": b.processed_operations,
            "validated_operations": b.validated_operations,
            "expiration_mode": b.expiration_mode,
            "expiration_date": _fmt_date_iso(b.expiration_date),
            "target_pdvs": [
                {"cod_empresa": p.get("cod_empresa"), "cod_filial": p.get("cod_filial"), "cod_pdv": p.get("cod_pdv"), "desc_pdv": p.get("desc_pdv")}
                for p in (b.target_pdvs or [])
            ],
            "summary": b.summary or {},
            "validation_report": {
                "verified": (b.validation_report or {}).get("verified"),
                "checked_ops": (b.validation_report or {}).get("checked_ops", 0),
                "matched_ops": (b.validation_report or {}).get("matched_ops", 0),
                "mismatches_count": len((b.validation_report or {}).get("mismatches") or []),
            },
            "has_backup": bool(snap.get("pdvs")),
            "backup_mode": snap.get("mode"),
            "backup_counts": {
                "desc_rows": len(snap.get("desc_rows") or []),
                "asc_rows": len(snap.get("asc_rows") or []),
            },
            "restored_from_batch_id": b.restored_from_batch_id,
            "error_message": b.error_message,
            "created_by_name": b.created_by_name,
            "created_at": _fmt_dt_brt(b.created_at),
            "finished_at": _fmt_dt_brt(b.finished_at),
        })
    return {"batches": out}


@router.post("/batches/{batch_id}/restore")
def restore_pricing_batch_backup(
    batch_id: int,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Restaura no Horus exatamente o estado salvo no backup pré-execução do lote informado."""
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)

    source = db.query(HorusPdvPricingBatch).filter(
        HorusPdvPricingBatch.id == batch_id,
        HorusPdvPricingBatch.company_id == cid,
    ).first()
    if not source:
        raise HTTPException(status_code=404, detail="Lote de backup não encontrado.")
    snap = source.backup_snapshot or {}
    if not snap.get("pdvs"):
        raise HTTPException(status_code=400, detail="Este lote não possui snapshot de backup gravado para restauração.")

    user_tag = _horus_user_tag(current_user)
    user_name = getattr(current_user, "name", None) or getattr(current_user, "email", None) or user_tag

    restore_batch = HorusPdvPricingBatch(
        company_id=cid,
        created_by_user_id=getattr(current_user, "id", None),
        created_by_name=str(user_name)[:120],
        action_type="RESTORE_BACKUP",
        title=f"Restauração do Backup do Lote #{source.id} ({source.title[:140]})",
        status="PENDING",
        progress_pct=1,
        progress_stage=f"Preparando restauração do backup do lote #{source.id}...",
        total_pdvs=len(snap.get("pdvs") or []),
        total_items=len(snap.get("desc_rows") or []) + len(snap.get("asc_rows") or []),
        total_operations=max(1, len(snap.get("desc_rows") or []) + len(snap.get("asc_rows") or [])),
        target_pdvs=snap.get("pdvs") or [],
        restored_from_batch_id=source.id,
        started_at=_now_brt(),
    )
    db.add(restore_batch)
    db.commit()
    db.refresh(restore_batch)

    t = threading.Thread(
        target=_run_restore_backup_job,
        args=(restore_batch.id, source.id, cid, snap, user_tag),
        daemon=True,
    )
    t.start()

    return {"batch_id": restore_batch.id, "status": restore_batch.status, "title": restore_batch.title}
