"""
horus_event_closing.py
----------------------
Módulo Horus Direct — Fechamento de Eventos (Pré-Venda NFC-e / PDV).

Permite fechar vendas de feiras e eventos a partir de:
  1. PDV do Cronuz (pos_session / pos_sale — individual ou consolidado)
  2. Planilha consolidada de sistema terceirizado (com modelos reutilizáveis por seller)
  3. Planilha de cupons individuais (com coluna de número de cupom, data e pagamento)

Fluxo no Horus SQL Server:
  - Filtra parametrizações de PDV (`CONFIGURACAO_PDVE` -> `NF_SERIEPARAM_PDV` -> `NF_SERIEPARAM`)
    estritamente pelas empresas/filiais cadastradas para o seller em `cmp_seller_branch`.
  - Cruza itens em lote via ISBN/EAN (`ITENS_ESTOQUE_GERAL`, `ITENS_ESTPRECO_GERAL`, `TABELA_SALDO_ITENS`).
  - Aponta divergências (ISBN não encontrado, valor zerado, acima da capa, saldo insuficiente)
    permitindo correção inline antes do envio.
  - Divide automaticamente os cupons respeitando o teto (padrão R$ 10.000,00) ou quantidade
    fixa definida pelo usuário, rateando as formas de pagamento com precisão de centavos
    e vencimentos baseados na data real da venda do evento (+30/+60/+90d para parcelado;
    data da venda para pagamentos à vista).
  - Grava atomicamente (transação dedicada com UPDLOCK/HOLDLOCK) em:
      NF_SERIE (TPO_SERIE='PDVNOV', STA_LANCTO='N')
      NF_SERIE_ITENS (precisão 4 casas decimais + IBPTAX)
      NF_SERIE_LANCTOS (formas de pagamento + parcelas + DAT_VENCIMENTO)
  - Acompanha em tempo real o status no Horus (PDVNOV -> PDVFIM/NFC-e emitida -> Cancelado).
"""

import csv
import io
import json
import logging
import math
import random
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError
from app.models.company_settings import CompanySettings
from app.models.horus_event_closing import (
    HorusEventClosingBatch,
    HorusEventClosingCoupon,
    HorusEventClosingTemplate,
)
from app.models.pos import POSSale, POSSaleItem, POSSession
from app.models.seller_branch import SellerBranch

router = APIRouter(prefix="/horus-event-closing", tags=["Horus Direct - Fechamento de Eventos"])
log = logging.getLogger(__name__)

MAX_SPREADSHEET_BYTES = 10 * 1024 * 1024  # 10 MB (Regra Mandatória AGENTS.md)
MAX_SPREADSHEET_ROWS = 20000
PAYMENT_DEPARA_TEMPLATE_NAME = "__CRONUZ_EVENT_PAYMENT_DEPARA__"
PAYMENT_DEPARA_TEMPLATE_MODE = "PAYMENT_DEPARA"
BRT_TZ = timezone(timedelta(hours=-3))


def _format_horus_friendly_error(stage: str, exc: Exception, wrote_to_horus: bool = False) -> str:
    """
    Traduz erros técnicos do SQL Server / pytds / openpyxl para mensagens claras e acionáveis,
    sempre informando ao operador a garantia de segurança da etapa.
    """
    raw = str(exc or "").strip()
    low = raw.lower()
    safety = (
        "IMPORTANTE: antes de reenviar, consulte a aba 'Histórico & Status Horus' para confirmar o que já foi gravado."
        if wrote_to_horus
        else "Operação segura: nenhum dado foi gravado no Horus."
    )

    if any(k in low for k in ("timed out", "timeout", "110:", "read timeout")):
        return (
            f"Tempo limite excedido ao {stage}: o servidor do Horus demorou mais do que o esperado para responder. "
            f"Causa provável: planilha muito grande ou lentidão momentânea no SQL Server do Horus. "
            f"Aguarde alguns segundos e tente novamente. {safety} [Detalhe técnico: {raw[:220]}]"
        )
    if any(k in low for k in ("connection refused", "cannot connect", "can't open", "broken pipe", "eof", "socket", "network", "unreachable")):
        return (
            f"Falha de comunicação com o servidor SQL do Horus ao {stage}. "
            f"Causa provável: instabilidade de rede ou servidor do Horus temporariamente indisponível/bloqueado por firewall. "
            f"Aguarde alguns instantes e tente novamente. {safety} [Detalhe técnico: {raw[:220]}]"
        )
    if any(k in low for k in ("login failed", "authentication", "permission denied", "select permission")):
        return (
            f"Acesso recusado no banco de dados do Horus ao {stage}. "
            f"Causa provável: usuário/senha SQL alterados ou sem permissão nas tabelas do Horus. "
            f"Verifique a configuração do Horus SQL Direct. {safety} [Detalhe técnico: {raw[:220]}]"
        )
    if any(k in low for k in ("deadlock", "lock request", "could not obtain")):
        return (
            f"O banco do Horus estava temporariamente ocupado (bloqueio simultâneo de tabela) ao {stage}. "
            f"Tente novamente em alguns segundos. {safety} [Detalhe técnico: {raw[:220]}]"
        )
    if any(k in low for k in ("badzipfile", "not a zip file", "openpyxl", "corrupt", "encrypted", "password")):
        return (
            f"Não foi possível abrir o arquivo da planilha ao {stage}. "
            f"Causa provável: arquivo corrompido, protegido por senha ou salvo em formato incompatível (ex: HTML renomeado para .xlsx). "
            f"Abra no Excel, salve como 'Pasta de Trabalho do Excel (.xlsx)' ou '.csv' e envie novamente. {safety}"
        )

    return f"Erro ao {stage}: {raw[:260]}. {safety}"


# ── Helpers de Governança e Acesso ───────────────────────────────────────────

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
    if not is_master and not getattr(settings, "horus_sql_feature_fechamento_eventos", False):
        raise HTTPException(
            status_code=403,
            detail="O módulo Fechamento de Eventos (Horus Direct) não está habilitado para esta empresa.",
        )
    return settings


def _get_allowed_branch_pairs(db: Session, company_id: int, settings: CompanySettings) -> Tuple[List[Dict[str, Any]], List[Tuple[int, int]]]:
    branches = (
        db.query(SellerBranch)
        .filter(SellerBranch.company_id == company_id, SellerBranch.active == True)
        .order_by(SellerBranch.id.asc())
        .all()
    )
    branch_list: List[Dict[str, Any]] = []
    pairs: List[Tuple[int, int]] = []
    seen = set()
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
            "cod_local": b.cod_local,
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


def _horus_user_tag(current_user: Any) -> str:
    raw = getattr(current_user, "email", None) or getattr(current_user, "name", None) or "cronuz"
    tag = re.sub(r"[^a-zA-Z0-9._-]", "", str(raw).split("@")[0])[:20]
    return tag or "cronuz"


# ── Helpers de Parsing e Normalização ────────────────────────────────────────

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
        # Trata notação científica vinda de CSV/Excel (ex: 9.78858E+12)
        if re.match(r"^\d+([.,]\d+)?[eE][+-]?\d+$", s):
            try:
                s = f"{float(s.replace(',', '.')):.0f}"
            except Exception:
                pass
    s = re.sub(r"[^0-9Xx]", "", s)
    return s.upper()


def _parse_br_us_number(raw: Any) -> float:
    """
    Parser blindado para números mistos BR/US como vistos em planilhas reais:
      - 2210.07 -> 2210.07
      - 2138,72 -> 2138.72
      - 1,392.00 -> 1392.00
      - 1.392,00 -> 1392.00
      - R$ 30,229.56 -> 30229.56
      - .0000 / - / "" -> 0.0
    """
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        if isinstance(raw, float) and (math.isnan(raw) or math.isinf(raw)):
            return 0.0
        return float(raw)
    if isinstance(raw, Decimal):
        return float(raw)
    s = str(raw).strip()
    if not s or s in ("-", "--", "R$-", "R$ -", "null", "None", "N/A"):
        return 0.0
    s = re.sub(r"[R$\s\u00a0*]", "", s)
    # Remove qualquer caractere que não seja dígito, ponto, vírgula ou sinal negativo
    s = re.sub(r"[^0-9.,-]", "", s)
    if not s or s in ("-", ".", ","):
        return 0.0

    has_dot = "." in s
    has_comma = "," in s

    if has_dot and has_comma:
        # O separador que aparece por último é o decimal
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif has_comma and not has_dot:
        # Se houver mais de uma vírgula (ex: 1,234,567), são milhares
        if s.count(",") > 1:
            s = s.replace(",", "")
        else:
            # Verifica quantos dígitos após a vírgula
            parts = s.split(",")
            if len(parts[1]) == 3 and len(parts[0].lstrip("-")) >= 1 and len(parts[0].lstrip("-")) <= 3:
                # Pode ser milhar US (ex: 1,392) ou decimal com 3 casas; em planilhas de vendas monetárias BR,
                # 2 casas é moeda. Mas se for exatamente 3 casas e valor >= 1, checar:
                # 66,128 -> decimal 3 casas; na prática substituir vírgula por ponto funciona para ambos decimais.
                s = s.replace(",", ".")
            else:
                s = s.replace(",", ".")
    elif has_dot and not has_comma:
        if s.count(".") > 1:
            # Múltiplos pontos => separador de milhar
            s = s.replace(".", "")

    try:
        return float(s)
    except Exception:
        return 0.0


def _parse_date_flexible(raw: Any, fallback: Optional[date] = None) -> Optional[date]:
    if raw is None or str(raw).strip() == "":
        return fallback
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    s = str(raw).strip()[:19]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d/%m/%y", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            continue
    return fallback


def _dec2(val: Any) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _dec4(val: Any) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _suggest_column_mapping(headers: List[str]) -> Dict[str, Any]:
    """Sugere automaticamente o mapeamento das colunas com base nos cabeçalhos reais."""
    mapping: Dict[str, Any] = {
        "isbn": None,
        "quantity": None,
        "net_value": None,
        "net_value_type": "TOTAL",
        "gross_value": None,
        "gross_value_type": "TOTAL",
        "description": None,
        "returned_qty": None,
        "coupon_ref": None,
        "sale_date": None,
        "payment_method": None,
        "installments": None,
    }
    norm_headers = [(h, _norm_text(h)) for h in headers if h is not None and str(h).strip()]

    def _pick(patterns: List[str], exclude: Optional[List[str]] = None) -> Optional[str]:
        for pat in patterns:
            for orig, norm in norm_headers:
                if exclude and any(ex in norm for ex in exclude):
                    continue
                if re.search(pat, norm):
                    return orig
        return None

    mapping["isbn"] = _pick([r"^ean$", r"^isbn$", r"ean", r"isbn", r"cod.*bar", r"barras"])
    mapping["quantity"] = _pick(
        [r"qtd\.?\s*aten", r"qtd\.?\s*vend", r"quant.*vend", r"^qtd$", r"^qtde$", r"^quantidade$", r"qtd\.?\s*ped", r"qtd\.?\s*env", r"qtd"],
        exclude=["devol", "cancel", "estoq"],
    )
    # Só auto-mapeia Qtd. Devolvida se a coluna de Quantidade escolhida for "Enviada/Pedida" (bruta),
    # evitando subtrair Qtd.Devol de uma coluna que já é Qtd.Vendida / Qtd.Atendida.
    qty_norm = _norm_text(mapping["quantity"] or "")
    qty_is_already_net = any(k in qty_norm for k in ("vend", "aten", "fatur", "liq", "baix"))
    if not qty_is_already_net:
        mapping["returned_qty"] = _pick([r"qtd.*devol", r"devolvida", r"devolucao"])
    mapping["net_value"] = _pick(
        [
            r"vlr\.?\s*saldo",
            r"vlr\.?\s*tot(?:al)?\.?\s*liq",
            r"valor\s*tot(?:al)?\.?\s*liq",
            r"tot(?:al)?\.?\s*liq",
            r"vlr\.?\s*liq",
            r"valor\s*vend",
            r"total\s*vend",
            r"valor\s*total",
            r"^valor$",
            r"preco\s*vend",
        ],
        exclude=["%", "conv", "custo", "lucro", "desc", "dev"],
    )
    if mapping["net_value"] and re.search(r"unit", _norm_text(mapping["net_value"])):
        mapping["net_value_type"] = "UNIT"

    mapping["gross_value"] = _pick(
        [r"vlr\.?\s*bruto\s*itens", r"vlr\.?\s*total\s*bruto", r"valor\s*bruto", r"preco\s*capa", r"vlr\.?\s*capa", r"capa"],
        exclude=["desc", "liq"],
    )
    if mapping["gross_value"] and re.search(r"unit|capa", _norm_text(mapping["gross_value"])):
        mapping["gross_value_type"] = "UNIT"

    mapping["description"] = _pick([r"^descricao$", r"titulo", r"produto", r"item", r"livro", r"nome", r"desc"])
    mapping["coupon_ref"] = _pick([r"cupom", r"coo", r"nfce", r"num.*venda", r"id.*venda", r"pedido", r"documento", r"recibo"])
    mapping["sale_date"] = _pick([r"data.*venda", r"dt.*venda", r"data.*emiss", r"^data$"])
    mapping["payment_method"] = _pick([r"forma.*pag", r"pagamento", r"meio.*pag", r"modalidade"])
    mapping["installments"] = _pick([r"parcela", r"qtd.*parc", r"vezes"])

    return mapping


def _extract_payment_summary_from_sheet(rows: List[List[Any]]) -> List[Dict[str, Any]]:
    """
    Detecta automaticamente uma aba de resumo financeiro como a Planilha2 da Feira POA:
      | Crédito | Débito | Dinheiro | PIX |
      | R$ 50,00 | ... | R$ 2.910,00 | ... |
      | R$ 30.229,56 | R$ 11.639,13 | ... | ... |
      | TOTAL ... |
    """
    if not rows:
        return []

    payment_keywords = {
        "CREDITO": ["credito", "c credito", "cartao de credito", "cartao credito", "crédito"],
        "DEBITO": ["debito", "c debito", "cartao de debito", "cartao debito", "débito"],
        "DINHEIRO": ["dinheiro", "especie", "cash"],
        "PIX": ["pix"],
        "LINK": ["link", "link de pagto"],
        "VOUCHER": ["vale", "voucher", "cultura"],
    }

    # Caso 1: Formas nas colunas (horizontal, igual Planilha2 da Feira POA)
    for r_idx, row in enumerate(rows[:10]):
        col_matches: List[Tuple[int, str, str]] = []
        for c_idx, cell in enumerate(row):
            n = _norm_text(cell)
            if not n:
                continue
            for key, kws in payment_keywords.items():
                if any(kw == n or kw in n for kw in kws):
                    col_matches.append((c_idx, str(cell).strip(), key))
                    break
        if len(col_matches) >= 2:
            # Coleta valores nas linhas abaixo, ignorando eventual linha de "TOTAL GERAL" mesclada
            # (ex: célula mesclada A6:D6 = SUM(A2:D5) onde o valor total de todas as colunas aparece na coluna 0)
            raw_data_rows = rows[r_idx + 1:]
            col_indices = [cm[0] for cm in col_matches]
            filtered_data_rows: List[List[Any]] = []
            running_all_cols_sum = 0.0
            for dr in raw_data_rows:
                row_vals = [
                    round(_parse_br_us_number(dr[ci]), 2) if ci < len(dr) else 0.0
                    for ci in col_indices
                ]
                pos_vals = [(idx_i, v) for idx_i, v in enumerate(row_vals) if v > 0]
                if not pos_vals:
                    continue
                # Se só 1 coluna de pagamento tem valor nesta linha e ele bate com a soma acumulada
                # de TODAS as colunas das linhas anteriores (célula mesclada de Total Geral), descarta a linha!
                if (
                    len(pos_vals) == 1
                    and running_all_cols_sum > 0
                    and len(filtered_data_rows) >= 1
                    and abs(pos_vals[0][1] - running_all_cols_sum) <= max(0.10, running_all_cols_sum * 0.0005)
                ):
                    continue
                filtered_data_rows.append(dr)
                running_all_cols_sum = round(running_all_cols_sum + sum(v for _, v in pos_vals), 2)

            data_rows = filtered_data_rows
            # Verifica se a última linha preenchida parece ser soma das anteriores
            results: List[Dict[str, Any]] = []
            for c_idx, label, canonical in col_matches:
                vals = []
                for dr in data_rows:
                    if c_idx < len(dr):
                        v = _parse_br_us_number(dr[c_idx])
                        if v > 0:
                            vals.append(round(v, 2))
                if not vals:
                    continue
                # Se o último valor for aproximadamente a soma dos anteriores, usa o último (linha de total)
                if len(vals) >= 2 and abs(vals[-1] - sum(vals[:-1])) <= 0.05:
                    total_val = vals[-1]
                elif len(vals) >= 3 and abs(vals[-1] - sum(vals[:-2])) <= 0.05:
                    # Caso especial: na Planilha2 do print, linha 5 soma linhas 2:3 enquanto linha 4 é outra maquininha;
                    # se a última linha não inclui a linha 4, somar todas as linhas que não são subtotais!
                    # Preferimos somar linhas individuais (ou usar o maior entre último e soma) — deixamos editável na tela!
                    total_val = round(sum(vals[:-1]), 2)
                else:
                    total_val = round(sum(vals), 2)
                results.append({
                    "label": label,
                    "canonical": canonical,
                    "amount": total_val,
                    "raw_values": vals,
                })
            if results:
                return results

    # Caso 2: Formas nas linhas (vertical: Coluna A = Forma, Coluna B = Valor)
    vertical_results: List[Dict[str, Any]] = []
    for row in rows[:50]:
        if len(row) < 2:
            continue
        n = _norm_text(row[0])
        if not n:
            continue
        matched_key = None
        for key, kws in payment_keywords.items():
            if any(kw in n for kw in kws):
                matched_key = key
                break
        if matched_key:
            val = 0.0
            for cell in row[1:]:
                v = _parse_br_us_number(cell)
                if v > 0:
                    val = round(v, 2)
                    break
            if val > 0:
                vertical_results.append({
                    "label": str(row[0]).strip(),
                    "canonical": matched_key,
                    "amount": val,
                    "raw_values": [val],
                })
    return vertical_results


def _read_uploaded_spreadsheet(file_bytes: bytes, filename: str) -> Dict[str, List[List[Any]]]:
    """Lê XLSX ou CSV para dict {sheet_name: rows} com proteção de tamanho."""
    if len(file_bytes) > MAX_SPREADSHEET_BYTES:
        raise HTTPException(
            status_code=413,
            detail="O arquivo excede o limite máximo permitido de 10 MB para planilhas de eventos.",
        )

    lower = (filename or "").lower()
    if lower.endswith(".csv") or lower.endswith(".txt"):
        text_content = None
        for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
            try:
                text_content = file_bytes.decode(enc)
                break
            except Exception:
                continue
        if text_content is None:
            raise HTTPException(status_code=400, detail="Não foi possível decodificar o arquivo CSV.")
        sample = text_content[:4096]
        delimiter = ";" if sample.count(";") >= sample.count(",") else ","
        if sample.count("\t") > max(sample.count(";"), sample.count(",")):
            delimiter = "\t"
        reader = csv.reader(io.StringIO(text_content), delimiter=delimiter)
        rows = [list(r) for r in reader]
        return {"CSV": rows}

    if lower.endswith(".xlsx") or lower.endswith(".xlsm"):
        import openpyxl
        try:
            wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
        except Exception as e:
            raise HTTPException(
                status_code=400,
                detail=_format_horus_friendly_error("ler a planilha Excel (.xlsx)", e, wrote_to_horus=False),
            )
        sheets: Dict[str, List[List[Any]]] = {}
        try:
            for name in wb.sheetnames:
                ws = wb[name]
                s_rows: List[List[Any]] = []
                empty_streak = 0
                for r in ws.iter_rows(values_only=True):
                    row_list = list(r)
                    has_value = any(cell is not None and str(cell).strip() != "" for cell in row_list)
                    if not has_value:
                        empty_streak += 1
                        # Protege contra planilhas do Excel com 1 milhão de linhas vazias formatadas
                        if empty_streak >= 200 and len(s_rows) > 0:
                            break
                        continue
                    empty_streak = 0
                    s_rows.append(row_list)
                    if len(s_rows) > MAX_SPREADSHEET_ROWS:
                        raise HTTPException(
                            status_code=400,
                            detail=(
                                f"A aba '{name}' ultrapassa o limite seguro de {MAX_SPREADSHEET_ROWS:,} linhas preenchidas. "
                                f"Divida a planilha em partes menores para garantir estabilidade e velocidade. "
                                f"Nenhum dado foi gravado no Horus."
                            ),
                        )
                sheets[name] = s_rows
        finally:
            wb.close()
        return sheets

    if lower.endswith(".xls"):
        try:
            import xlrd
            wb = xlrd.open_workbook(file_contents=file_bytes)
            sheets = {}
            for name in wb.sheet_names():
                sh = wb.sheet_by_name(name)
                if sh.nrows > MAX_SPREADSHEET_ROWS:
                    raise HTTPException(
                        status_code=400,
                        detail=f"A aba '{name}' ultrapassa o limite seguro de {MAX_SPREADSHEET_ROWS:,} linhas.",
                    )
                sheets[name] = [sh.row_values(r) for r in range(sh.nrows)]
            return sheets
        except HTTPException:
            raise
        except ImportError:
            raise HTTPException(
                status_code=400,
                detail="Arquivo .xls antigo não suportado neste servidor. Abra no Excel e salve como .xlsx ou .csv.",
            )
        except Exception as e:
            raise HTTPException(
                status_code=400,
                detail=_format_horus_friendly_error("ler a planilha Excel (.xls)", e, wrote_to_horus=False),
            )

    raise HTTPException(status_code=400, detail="Formato não suportado. Envie arquivo .xlsx ou .csv.")


# ── Helpers de Consulta Horus ────────────────────────────────────────────────

def _fetch_horus_pdvs(client: HorusSQLClient, branch_pairs: List[Tuple[int, int]]) -> List[Dict[str, Any]]:
    """
    Carrega as parametrizações de PDV (`CONFIGURACAO_PDVE`) filtradas pelas filiais do seller,
    resolvendo a cadeia completa:
      CONFIGURACAO_PDVE.NF_SERIEPARAM -> NF_SERIEPARAM_PDV.COD_PDV -> NF_SERIEPARAM.NF_SERIEPARAM
    """
    if not branch_pairs:
        return []
    conds = " OR ".join([f"(c.COD_EMPRESA = {int(e)} AND c.COD_FILIAL = {int(f)})" for e, f in branch_pairs])
    sql = f"""
        SELECT
            c.COD_EMPRESA,
            c.COD_FILIAL,
            c.COD_PDVE,
            c.NOM_PDVE,
            c.NUM_CAIXA,
            c.TPO_CONF,
            c.AMBIENTE,
            c.NF_SERIEPARAM AS COD_PDV_LINK,
            p.COD_PDV,
            p.DESC_PDV,
            p.NF_SERIEPARAM AS REAL_NF_SERIEPARAM,
            p.COD_CLI AS DEFAULT_COD_CLI,
            p.COD_LOCAL AS DEFAULT_COD_LOCAL,
            p.COD_USU_RESP,
            sp.DESC_SERIEPARAM,
            sp.COD_NATUREZA,
            sp.COD_NATUREZA_EDIT,
            sp.VALIDA_SALDO,
            sp.STA_GER_CREC,
            sp.COD_MOVTO,
            fg.NOM_FILIAL,
            fg.CNPJ AS FILIAL_CNPJ,
            fg.COD_UF,
            lg.NOM_LOCAL,
            cli.NOM_CLI AS DEFAULT_NOM_CLI
        FROM CONFIGURACAO_PDVE c
        LEFT JOIN NF_SERIEPARAM_PDV p
            ON p.COD_EMPRESA = c.COD_EMPRESA
           AND p.COD_FILIAL = c.COD_FILIAL
           AND p.COD_PDV = c.NF_SERIEPARAM
        LEFT JOIN NF_SERIEPARAM sp
            ON sp.COD_EMPRESA = c.COD_EMPRESA
           AND sp.COD_FILIAL = c.COD_FILIAL
           AND sp.NF_SERIEPARAM = p.NF_SERIEPARAM
        LEFT JOIN FILIAL_GERAL fg
            ON fg.COD_EMPRESA = c.COD_EMPRESA
           AND fg.COD_FILIAL = c.COD_FILIAL
        LEFT JOIN LOCAL_ESTOQUE_GERAL lg
            ON lg.COD_EMPRESA = c.COD_EMPRESA
           AND lg.COD_FILIAL = c.COD_FILIAL
           AND lg.COD_LOCAL = p.COD_LOCAL
        LEFT JOIN CLIENTES cli
            ON cli.COD_CLI = p.COD_CLI
        WHERE ({conds})
        ORDER BY c.COD_EMPRESA, c.COD_FILIAL, c.NOM_PDVE
    """
    rows = client.query(sql, max_rows=300)
    result = []
    for r in rows:
        cod_pdv = r.get("COD_PDV") or r.get("COD_PDV_LINK")
        real_sp = r.get("REAL_NF_SERIEPARAM")
        result.append({
            "cod_empresa": int(r["COD_EMPRESA"]),
            "cod_filial": int(r["COD_FILIAL"]),
            "nom_filial": (r.get("NOM_FILIAL") or "").strip(),
            "filial_cnpj": (r.get("FILIAL_CNPJ") or "").strip() or None,
            "cod_uf": int(r["COD_UF"]) if r.get("COD_UF") is not None else None,
            "cod_pdve": int(r["COD_PDVE"]),
            "nom_pdve": (r.get("NOM_PDVE") or "").strip(),
            "num_caixa": int(r["NUM_CAIXA"]) if r.get("NUM_CAIXA") is not None else 1,
            "tpo_conf": (r.get("TPO_CONF") or "NFCe").strip(),
            "ambiente": (r.get("AMBIENTE") or "").strip(),
            "cod_pdv": int(cod_pdv) if cod_pdv is not None else None,
            "desc_pdv": (r.get("DESC_PDV") or "").strip(),
            "nf_serieparam": int(real_sp) if real_sp is not None else None,
            "desc_serieparam": (r.get("DESC_SERIEPARAM") or "").strip(),
            "cod_local": int(r["DEFAULT_COD_LOCAL"]) if r.get("DEFAULT_COD_LOCAL") is not None else None,
            "nom_local": (r.get("NOM_LOCAL") or "").strip(),
            "default_cod_cli": int(r["DEFAULT_COD_CLI"]) if r.get("DEFAULT_COD_CLI") is not None else 1,
            "default_nom_cli": (r.get("DEFAULT_NOM_CLI") or "").strip(),
            "cod_natureza": (r.get("COD_NATUREZA") or "5.102").strip(),
            "cod_natureza_edit": (r.get("COD_NATUREZA_EDIT") or "5.101").strip(),
            "valida_saldo": str(r.get("VALIDA_SALDO") or "N").strip().upper() == "S",
            "sta_ger_crec": str(r.get("STA_GER_CREC") or "S").strip().upper() == "S",
            "ready": bool(cod_pdv and real_sp and r.get("DEFAULT_COD_LOCAL")),
        })
    return result


def _fetch_horus_payment_methods(client: HorusSQLClient) -> List[Dict[str, Any]]:
    rows = client.query(
        """
        SELECT COD_FORMA, NOM_FORMA, HABILITA_PDV, HABILITA_TEF, TIPO_FORMA
        FROM FORMA_PAGTO
        ORDER BY CASE WHEN HABILITA_PDV = 'S' THEN 0 ELSE 1 END, COD_FORMA
        """,
        max_rows=200,
    )
    out = []
    for r in rows:
        nom = (r.get("NOM_FORMA") or "").strip()
        n = _norm_text(nom)
        canonical = "OUTROS"
        if "credito" in n or "crédito" in n:
            canonical = "CREDITO"
        elif "debito" in n or "débito" in n:
            canonical = "DEBITO"
        elif "dinheiro" in n or "especie" in n or "espécie" in n:
            canonical = "DINHEIRO"
        elif "pix" in n:
            canonical = "PIX"
        elif "tef" in n:
            canonical = "TEF"
        elif "link" in n:
            canonical = "LINK"
        elif "vale" in n or "voucher" in n:
            canonical = "VOUCHER"
        out.append({
            "cod_forma": int(r["COD_FORMA"]),
            "nom_forma": nom,
            "habilita_pdv": str(r.get("HABILITA_PDV") or "N").strip().upper() == "S",
            "habilita_tef": str(r.get("HABILITA_TEF") or "N").strip().upper() == "S",
            "tipo_forma": (r.get("TIPO_FORMA") or "").strip() or None,
            "canonical": canonical,
        })
    return out


def _build_xml_values_payload(values: List[Any]) -> str:
    """Serializa uma lista de strings/inteiros em XML enxuto <r><i>...</i></r> para join de alta performance no SQL Server."""
    return "<r>" + "".join(f"<i>{xml_escape(str(v))}</i>" for v in values) + "</r>"


def _register_horus_item_rows(
    rows: List[Dict[str, Any]],
    isbn_map: Dict[str, Dict[str, Any]],
    cod_items_found: List[int],
) -> None:
    for r in rows:
        cod_item = int(r["COD_ITEM"])
        cod_items_found.append(cod_item)
        info = {
            "cod_item": cod_item,
            "nom_item": (r.get("NOM_ITEM") or "").strip(),
            "cod_barra": _clean_isbn(r.get("COD_BARRA_ITEM")),
            "cod_isbn": _clean_isbn(r.get("COD_ISBN_ITEM")),
            "vlr_capa": round(float(r.get("VLR_CAPA") or 0.0), 2),
            "status_item": (r.get("STATUS_ITEM") or "").strip(),
            "situacao_item": (r.get("SITUACAO_ITEM") or "").strip(),
            "saldo_local": 0.0,
            "saldo_filial": 0.0,
        }
        for key_field in ("COD_BARRA_ITEM", "COD_ISBN_ITEM", "COD_BARRA_ITEM_ALT"):
            k = _clean_isbn(r.get(key_field))
            if k and k not in isbn_map:
                isbn_map[k] = info


def _lookup_horus_items_by_isbn(
    client: HorusSQLClient,
    isbns: List[str],
    cod_empresa: Optional[int] = None,
    cod_filial: Optional[int] = None,
    cod_local: Optional[int] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    Cruza uma lista de ISBNs/EANs em lote contra o Horus em alta performance:
      - Passo 1: Busca principal por COD_BARRA_ITEM via XML VARCHAR(30) + WITH (NOLOCK)
        (usa o índice estreito IX_ITENS_ESTOQUE_7 -> PK seek, evitando conversão implícita
        NVARCHAR->VARCHAR e full-table scans com múltiplos OR — ~70x mais rápido).
      - Passo 2: Fallback em COD_ISBN_ITEM / COD_BARRA_ITEM_ALT executado APENAS para os
        eventuais ISBNs que não casaram no Passo 1.
      - Passo 3: Consulta de saldos (TABELA_SALDO_ITENS e TABELA_SALDO_ITENS_GERAL) em lote
        por COD_ITEM via XML INT + WITH (NOLOCK).
    """
    clean_set = sorted({c for c in (_clean_isbn(x) for x in isbns) if c})
    if not clean_set:
        return {}

    isbn_map: Dict[str, Dict[str, Any]] = {}
    cod_items_found: List[int] = []

    XML_CHUNK = 1500
    used_xml_ok = True

    # Passo 1: Busca principal por COD_BARRA_ITEM (cobre >98% dos livros em 1 única varredura rápida)
    try:
        for i in range(0, len(clean_set), XML_CHUNK):
            chunk = clean_set[i : i + XML_CHUNK]
            xml_payload = _build_xml_values_payload(chunk)
            rows = client.query(
                """
                WITH wanted AS (
                    SELECT DISTINCT T.c.value('.', 'VARCHAR(30)') AS isbn
                    FROM (SELECT CAST(%s AS XML) AS x) src
                    CROSS APPLY src.x.nodes('/r/i') AS T(c)
                ),
                matched AS (
                    SELECT DISTINCT e.COD_ITEM
                    FROM ITENS_ESTOQUE_GERAL e WITH (NOLOCK)
                    INNER JOIN wanted w ON e.COD_BARRA_ITEM = w.isbn
                )
                SELECT
                    e.COD_ITEM,
                    e.NOM_ITEM,
                    e.COD_BARRA_ITEM,
                    e.COD_ISBN_ITEM,
                    e.COD_BARRA_ITEM_ALT,
                    e.STATUS_ITEM,
                    e.SITUACAO_ITEM,
                    e.COD_EDITORA,
                    p.VLR_CAPA
                FROM matched m
                INNER JOIN ITENS_ESTOQUE_GERAL e WITH (NOLOCK) ON e.COD_ITEM = m.COD_ITEM
                OUTER APPLY (
                    SELECT TOP 1 ep.VLR_CAPA
                    FROM ITENS_ESTPRECO_GERAL ep WITH (NOLOCK)
                    WHERE ep.COD_ITEM = e.COD_ITEM
                    ORDER BY ep.DAT_VIGENCIA DESC, ep.DAT_ULT_ATL DESC
                ) p
                """,
                (xml_payload,),
                max_rows=5000,
            )
            _register_horus_item_rows(rows, isbn_map, cod_items_found)

        # Passo 2: Fallback em COD_ISBN_ITEM e COD_BARRA_ITEM_ALT em queries separadas (sem OR),
        # evitando nested-loop scan lento quando há muitos ISBNs não encontrados.
        for fb_col in ("COD_ISBN_ITEM", "COD_BARRA_ITEM_ALT"):
            unmatched = [k for k in clean_set if k not in isbn_map]
            if not unmatched:
                break
            FALLBACK_CHUNK = 500
            for i in range(0, len(unmatched), FALLBACK_CHUNK):
                chunk = unmatched[i : i + FALLBACK_CHUNK]
                xml_payload = _build_xml_values_payload(chunk)
                rows_fb = client.query(
                    f"""
                    WITH wanted AS (
                        SELECT DISTINCT T.c.value('.', 'VARCHAR(30)') AS isbn
                        FROM (SELECT CAST(%s AS XML) AS x) src
                        CROSS APPLY src.x.nodes('/r/i') AS T(c)
                    ),
                    matched AS (
                        SELECT DISTINCT e.COD_ITEM
                        FROM ITENS_ESTOQUE_GERAL e WITH (NOLOCK)
                        INNER JOIN wanted w ON e.{fb_col} = w.isbn
                    )
                    SELECT
                        e.COD_ITEM,
                        e.NOM_ITEM,
                        e.COD_BARRA_ITEM,
                        e.COD_ISBN_ITEM,
                        e.COD_BARRA_ITEM_ALT,
                        e.STATUS_ITEM,
                        e.SITUACAO_ITEM,
                        e.COD_EDITORA,
                        p.VLR_CAPA
                    FROM matched m
                    INNER JOIN ITENS_ESTOQUE_GERAL e WITH (NOLOCK) ON e.COD_ITEM = m.COD_ITEM
                    OUTER APPLY (
                        SELECT TOP 1 ep.VLR_CAPA
                        FROM ITENS_ESTPRECO_GERAL ep WITH (NOLOCK)
                        WHERE ep.COD_ITEM = e.COD_ITEM
                        ORDER BY ep.DAT_VIGENCIA DESC, ep.DAT_ULT_ATL DESC
                    ) p
                    """,
                    (xml_payload,),
                    max_rows=2000,
                )
                _register_horus_item_rows(rows_fb, isbn_map, cod_items_found)
    except Exception as xml_err:
        log.warning("[EventClosing] Fallback de busca ISBN (XML indisponivel): %s", xml_err)
        used_xml_ok = False
        # Fallback seguro sem XML (chunks pequenos de 100 por coluna, sem OR triplo gigante)
        SMALL_CHUNK = 100
        for col_name in ("COD_BARRA_ITEM", "COD_ISBN_ITEM", "COD_BARRA_ITEM_ALT"):
            pending = [k for k in clean_set if k not in isbn_map]
            if not pending:
                break
            for i in range(0, len(pending), SMALL_CHUNK):
                chunk = pending[i : i + SMALL_CHUNK]
                placeholders = ",".join(["CAST(%s AS VARCHAR(30))"] * len(chunk))
                rows_sm = client.query(
                    f"""
                    SELECT
                        e.COD_ITEM,
                        e.NOM_ITEM,
                        e.COD_BARRA_ITEM,
                        e.COD_ISBN_ITEM,
                        e.COD_BARRA_ITEM_ALT,
                        e.STATUS_ITEM,
                        e.SITUACAO_ITEM,
                        e.COD_EDITORA,
                        p.VLR_CAPA
                    FROM ITENS_ESTOQUE_GERAL e WITH (NOLOCK)
                    OUTER APPLY (
                        SELECT TOP 1 ep.VLR_CAPA
                        FROM ITENS_ESTPRECO_GERAL ep WITH (NOLOCK)
                        WHERE ep.COD_ITEM = e.COD_ITEM
                        ORDER BY ep.DAT_VIGENCIA DESC, ep.DAT_ULT_ATL DESC
                    ) p
                    WHERE e.{col_name} IN ({placeholders})
                    """,
                    tuple(chunk),
                    max_rows=1000,
                )
                _register_horus_item_rows(rows_sm, isbn_map, cod_items_found)

    # Passo 3: Buscar saldo no local específico do PDV + saldo vendável da filial
    # Usa IN com inteiros validados em blocos de 500 (~0.2s vs >90s de timeout do XML CTE em TABELA_SALDO_ITENS).
    unique_items = sorted({int(x) for x in cod_items_found})
    if unique_items and cod_empresa and cod_filial:
        stock_by_item: Dict[int, Tuple[float, float]] = {}
        STOCK_CHUNK = 500
        for i in range(0, len(unique_items), STOCK_CHUNK):
            chunk = unique_items[i : i + STOCK_CHUNK]
            in_literals = ",".join(str(int(ci)) for ci in chunk)
            if cod_local is not None:
                rows_loc = client.query(
                    f"""
                    SELECT COD_ITEM, SUM(ISNULL(SALDO_TOTAL, 0)) AS SALDO_LOCAL
                    FROM TABELA_SALDO_ITENS WITH (NOLOCK)
                    WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_LOCAL = %s
                      AND COD_ITEM IN ({in_literals})
                    GROUP BY COD_ITEM
                    """,
                    (int(cod_empresa), int(cod_filial), int(cod_local)),
                    max_rows=2000,
                )
                for rl in rows_loc:
                    ci = int(rl["COD_ITEM"])
                    stock_by_item[ci] = (float(rl.get("SALDO_LOCAL") or 0.0), 0.0)

            rows_gen = client.query(
                f"""
                SELECT COD_ITEM, ISNULL(SALDO_VENDAVEL, 0) AS SALDO_FILIAL
                FROM TABELA_SALDO_ITENS_GERAL WITH (NOLOCK)
                WHERE COD_EMPRESA = %s AND COD_FILIAL = %s
                  AND COD_ITEM IN ({in_literals})
                """,
                (int(cod_empresa), int(cod_filial)),
                max_rows=2000,
            )
            for rg in rows_gen:
                ci = int(rg["COD_ITEM"])
                prev_loc = stock_by_item.get(ci, (0.0, 0.0))[0]
                stock_by_item[ci] = (prev_loc, float(rg.get("SALDO_FILIAL") or 0.0))

        for info in isbn_map.values():
            sl, sf = stock_by_item.get(info["cod_item"], (0.0, 0.0))
            info["saldo_local"] = sl
            info["saldo_filial"] = sf

    return isbn_map


def _evaluate_item_divergences(
    items: List[Dict[str, Any]],
    isbn_map: Dict[str, Dict[str, Any]],
    valida_saldo: bool = False,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Enriquece cada item com dados do Horus e classifica divergências bloqueantes e alertas."""
    enriched: List[Dict[str, Any]] = []
    # Soma quantidade demandada por cod_item para checar saldo acumulado
    qty_by_cod_item: Dict[int, int] = {}
    for it in items:
        isbn = _clean_isbn(it.get("isbn"))
        h = isbn_map.get(isbn)
        if h:
            qty_by_cod_item[h["cod_item"]] = qty_by_cod_item.get(h["cod_item"], 0) + int(it.get("quantity") or 0)

    errors_count = 0
    warnings_count = 0
    total_qty = 0
    total_gross = Decimal("0.00")
    total_net = Decimal("0.00")

    for idx, it in enumerate(items):
        isbn = _clean_isbn(it.get("isbn"))
        qty = int(round(float(it.get("quantity") or 0)))
        net_total = _dec2(it.get("net_total") or 0)
        unit_net = (net_total / Decimal(qty)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP) if qty > 0 else Decimal("0.0000")

        h = isbn_map.get(isbn)
        horus_capa = _dec2(h["vlr_capa"]) if h else Decimal("0.00")
        raw_gross_unit = _dec2(it.get("gross_unit") or 0)
        # Preço de capa oficial: prioriza o Horus se > 0; senão usa o bruto da planilha; senão o líquido
        effective_capa = horus_capa if horus_capa > 0 else (raw_gross_unit if raw_gross_unit > 0 else _dec2(unit_net))

        divergences: List[Dict[str, str]] = []
        if not isbn or not h:
            divergences.append({
                "level": "ERROR",
                "code": "ISBN_NOT_FOUND",
                "message": "ISBN não encontrado no Horus (ITENS_ESTOQUE_GERAL). Corrija o ISBN ou remova a linha.",
            })
        if qty <= 0:
            divergences.append({
                "level": "ERROR",
                "code": "INVALID_QTY",
                "message": "Quantidade vendida inválida (<= 0).",
            })
        if net_total <= Decimal("0.00"):
            divergences.append({
                "level": "ERROR",
                "code": "ZERO_VALUE",
                "message": "Valor líquido zerado (R$ 0,00 — possível brinde/devolução). Informe um valor ou remova o item.",
            })
        if h and effective_capa > 0 and unit_net > effective_capa + Decimal("0.01"):
            divergences.append({
                "level": "WARNING",
                "code": "ABOVE_COVER_PRICE",
                "message": f"Unitário vendido (R$ {float(unit_net):.2f}) acima da capa Horus (R$ {float(effective_capa):.2f}). O bruto será igualado ao líquido (desconto 0%).",
            })
        if h and qty > 0:
            demand = qty_by_cod_item.get(h["cod_item"], qty)
            if demand > h["saldo_local"]:
                divergences.append({
                    "level": "ERROR" if valida_saldo else "WARNING",
                    "code": "LOW_LOCAL_STOCK",
                    "message": f"Saldo no local do PDV ({int(h['saldo_local'])}) menor que a qtd vendida ({demand}). Saldo filial: {int(h['saldo_filial'])}.",
                })

        has_error = any(d["level"] == "ERROR" for d in divergences)
        has_warning = any(d["level"] == "WARNING" for d in divergences)
        if has_error:
            errors_count += 1
        elif has_warning:
            warnings_count += 1

        gross_unit_final = max(effective_capa, _dec2(unit_net)) if qty > 0 else Decimal("0.00")
        gross_total_final = _dec2(gross_unit_final * Decimal(max(qty, 0)))
        discount_total = max(Decimal("0.00"), gross_total_final - net_total)

        if not has_error:
            total_qty += qty
            total_gross += gross_total_final
            total_net += net_total

        enriched.append({
            "row_id": it.get("row_id") or f"row-{idx + 1}",
            "row_number": it.get("row_number") or (idx + 1),
            "isbn": isbn,
            "description": (h["nom_item"] if h else (it.get("description") or "")).strip(),
            "source_description": (it.get("description") or "").strip(),
            "cod_item": h["cod_item"] if h else None,
            "quantity": qty,
            "horus_cover_price": float(horus_capa),
            "gross_unit": float(gross_unit_final),
            "unit_net": float(unit_net),
            "gross_total": float(gross_total_final),
            "discount_total": float(discount_total),
            "net_total": float(net_total),
            "saldo_local": h["saldo_local"] if h else 0.0,
            "saldo_filial": h["saldo_filial"] if h else 0.0,
            "coupon_ref": it.get("coupon_ref"),
            "sale_date": it.get("sale_date"),
            "payment_method": it.get("payment_method"),
            "installments": it.get("installments"),
            "source_pos_sale_id": it.get("source_pos_sale_id"),
            "status": "ERROR" if has_error else ("WARNING" if has_warning else "OK"),
            "divergences": divergences,
        })

    summary = {
        "total_rows": len(enriched),
        "valid_rows": len(enriched) - errors_count,
        "errors_count": errors_count,
        "warnings_count": warnings_count,
        "total_qty": total_qty,
        "total_gross": float(total_gross),
        "total_discount": float(max(Decimal("0.00"), total_gross - total_net)),
        "total_net": float(total_net),
    }
    return enriched, summary


# ── Motor de Divisão de Cupons & Rateio Financeiro ───────────────────────────

def _expand_item_lines_for_horus(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Garante precisão absoluta de R$ 0,00 entre QTD * VLR_LIQUIDO_ITEM (4 casas) e VLR_TOTAL_LIQUIDO.
    Se um item tiver dízima periódica que divirja 1 centavo mesmo com 4 casas,
    quebra em 2 linhas (qty - 1 e 1) já que NF_SERIE_ITENS.ID_SERIE_ITENS é IDENTITY.
    """
    qty = int(item["quantity"])
    net_total = _dec2(item["net_total"])
    gross_unit = _dec2(item.get("gross_unit") or item.get("horus_cover_price") or 0)

    if qty <= 0:
        return []

    unit_net_4 = (net_total / Decimal(qty)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    recalc = _dec2(unit_net_4 * Decimal(qty))

    if recalc == net_total or qty == 1:
        bruto_u = max(gross_unit, _dec2(unit_net_4))
        desc_u = max(Decimal("0.0000"), _dec4(bruto_u) - unit_net_4)
        return [{
            "cod_item": int(item["cod_item"]),
            "isbn": item["isbn"],
            "description": item["description"],
            "quantity": qty,
            "vlr_bruto_item": float(bruto_u),
            "vlr_desconto_item": float(desc_u),
            "vlr_liquido_item": float(unit_net_4),
            "vlr_total_liquido": float(net_total),
        }]

    # Quebra segura (qty - 1) + 1 para eliminar diferença de 1 centavo
    qty_main = qty - 1
    unit_base = (net_total / Decimal(qty)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_main = _dec2(unit_base * Decimal(qty_main))
    rem_last = _dec2(net_total - total_main)

    bruto_main = max(gross_unit, unit_base)
    bruto_last = max(gross_unit, rem_last)
    return [
        {
            "cod_item": int(item["cod_item"]),
            "isbn": item["isbn"],
            "description": item["description"],
            "quantity": qty_main,
            "vlr_bruto_item": float(bruto_main),
            "vlr_desconto_item": float(max(Decimal("0.00"), bruto_main - unit_base)),
            "vlr_liquido_item": float(unit_base),
            "vlr_total_liquido": float(total_main),
        },
        {
            "cod_item": int(item["cod_item"]),
            "isbn": item["isbn"],
            "description": item["description"],
            "quantity": 1,
            "vlr_bruto_item": float(bruto_last),
            "vlr_desconto_item": float(max(Decimal("0.00"), bruto_last - rem_last)),
            "vlr_liquido_item": float(rem_last),
            "vlr_total_liquido": float(rem_last),
        },
    ]


def _split_oversized_item(item: Dict[str, Any], cap: Decimal) -> List[Dict[str, Any]]:
    """Se um único SKU exceder o teto do cupom e tiver qty > 1, fatia a quantidade em partes <= cap."""
    net = _dec2(item["net_total"])
    qty = int(item["quantity"])
    if net <= cap or qty <= 1:
        return [item]

    unit_approx = net / Decimal(qty)
    max_qty_per_chunk = max(1, int(cap // unit_approx))
    if max_qty_per_chunk >= qty:
        max_qty_per_chunk = qty - 1

    pieces: List[Dict[str, Any]] = []
    remaining_qty = qty
    remaining_net = net
    while remaining_qty > 0:
        take = min(remaining_qty, max_qty_per_chunk)
        if take == remaining_qty:
            piece_net = remaining_net
        else:
            piece_net = _dec2((net * Decimal(take)) / Decimal(qty))
            if piece_net > cap:
                take = max(1, take - 1)
                piece_net = _dec2((net * Decimal(take)) / Decimal(qty))
        cp = dict(item)
        cp["quantity"] = take
        cp["net_total"] = float(piece_net)
        pieces.append(cp)
        remaining_qty -= take
        remaining_net -= piece_net
    return pieces


def _expand_installments(
    cod_forma: int,
    nom_forma: str,
    amount: Decimal,
    installments: int,
    base_date: date,
    first_due_days: int,
    interval_days: int,
    canonical: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Expande um valor de forma de pagamento em 1 ou N parcelas com DAT_VENCIMENTO
    baseada sempre na data real da venda do evento:
      - À vista (installments=1, first_due_days=0): base_date
      - Crédito 1x (first_due_days=30): base_date + 30d
      - Crédito Nx: base_date + 30d, + 60d, + 90d...
    """
    n = max(1, int(installments or 1))
    if amount <= Decimal("0.00"):
        return []
    if n == 1:
        due = base_date + timedelta(days=int(first_due_days or 0))
        return [{
            "cod_forma": int(cod_forma),
            "nom_forma": nom_forma,
            "canonical": canonical,
            "installment": 1,
            "installments_total": 1,
            "due_date": due.isoformat(),
            "amount": float(amount),
        }]

    base_parcel = (amount / Decimal(n)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    first_d = int(first_due_days if first_due_days is not None else 30)
    step_d = int(interval_days or 30)
    out = []
    acc = Decimal("0.00")
    for k in range(1, n + 1):
        val = (amount - acc) if k == n else base_parcel
        acc += val
        due = base_date + timedelta(days=first_d + (k - 1) * step_d)
        out.append({
            "cod_forma": int(cod_forma),
            "nom_forma": nom_forma,
            "canonical": canonical,
            "installment": k,
            "installments_total": n,
            "due_date": due.isoformat(),
            "amount": float(val),
        })
    return out


def _prorate_payments_across_coupons(
    coupon_totals: List[Decimal],
    payment_entries: List[Dict[str, Any]],
    fallback_date: date,
) -> List[List[Dict[str, Any]]]:
    """
    Rateia proporcionalmente o resumo financeiro entre N cupons com precisão absoluta de centavos.
    Garante que para cada cupom i: SUM(lanctos[i]) == coupon_totals[i] (diferença R$ 0,00).
    """
    grand_total = sum(coupon_totals, Decimal("0.00"))
    if grand_total <= Decimal("0.00") or not payment_entries:
        return [[] for _ in coupon_totals]

    # Filtra pagamentos > 0
    active_p = [p for p in payment_entries if _dec2(p.get("amount")) > Decimal("0.00")]
    if not active_p:
        return [[] for _ in coupon_totals]

    pay_sum = sum((_dec2(p["amount"]) for p in active_p), Decimal("0.00"))
    # Se houver pequena diferença entre soma de pagamentos e soma dos itens, ajusta proporcionalmente
    # (o frontend já alerta e trava diferença > R$ 0,00 antes de gravar)
    n_coupons = len(coupon_totals)
    matrix: List[List[Decimal]] = [[Decimal("0.00")] * len(active_p) for _ in range(n_coupons)]

    for c_idx, c_tot in enumerate(coupon_totals):
        row_acc = Decimal("0.00")
        for p_idx, p in enumerate(active_p):
            p_amt = _dec2(p["amount"])
            if p_idx == len(active_p) - 1:
                share = c_tot - row_acc
            else:
                share = ((c_tot * p_amt) / pay_sum).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                # Garante não passar do total do cupom
                if row_acc + share > c_tot:
                    share = c_tot - row_acc
            if share < Decimal("0.00"):
                share = Decimal("0.00")
            matrix[c_idx][p_idx] = share
            row_acc += share

        # Ajuste fino se ainda faltar centavos na linha do cupom
        diff_row = c_tot - sum(matrix[c_idx], Decimal("0.00"))
        if diff_row != Decimal("0.00"):
            # Aplica no maior pagamento daquele cupom
            best_j = max(range(len(active_p)), key=lambda j: matrix[c_idx][j])
            matrix[c_idx][best_j] += diff_row

    # Expande parcelas e vencimentos para cada cupom
    result: List[List[Dict[str, Any]]] = []
    for c_idx in range(n_coupons):
        lanctos: List[Dict[str, Any]] = []
        for p_idx, p in enumerate(active_p):
            amt = matrix[c_idx][p_idx]
            if amt <= Decimal("0.00"):
                continue
            b_date = _parse_date_flexible(p.get("base_date"), fallback=fallback_date) or fallback_date
            inst = int(p.get("installments") or 1)
            first_days = int(p.get("first_due_days") if p.get("first_due_days") is not None else (30 if inst > 1 else 0))
            interval = int(p.get("interval_days") or 30)
            lanctos.extend(
                _expand_installments(
                    cod_forma=int(p["cod_forma"]),
                    nom_forma=str(p.get("nom_forma") or f"Forma {p['cod_forma']}"),
                    amount=amt,
                    installments=inst,
                    base_date=b_date,
                    first_due_days=first_days,
                    interval_days=interval,
                    canonical=(str(p.get("canonical")).upper().strip() if p.get("canonical") else None),
                )
            )
        result.append(lanctos)
    return result


# ── Schemas Pydantic ─────────────────────────────────────────────────────────

class TemplatePayload(BaseModel):
    name: str = Field(..., min_length=2, max_length=150)
    mode: str = Field(default="CONSOLIDATED")
    sheet_name: Optional[str] = None
    payment_sheet_name: Optional[str] = None
    header_row: int = Field(default=1, ge=1, le=50)
    column_mapping: Dict[str, Any] = Field(default_factory=dict)
    payment_mapping: Dict[str, Any] = Field(default_factory=dict)
    rules_config: Dict[str, Any] = Field(default_factory=dict)
    default_pdve_code: Optional[int] = None
    default_customer_code: Optional[int] = None


class QuickCreateCustomerPayload(BaseModel):
    nom_cli: str = Field(..., min_length=3, max_length=100)
    cpf: Optional[str] = None
    email: Optional[str] = None
    company_id: Optional[int] = None


class ValidateItemsPayload(BaseModel):
    company_id: Optional[int] = None
    cod_empresa: Optional[int] = None
    cod_filial: Optional[int] = None
    cod_local: Optional[int] = None
    valida_saldo: bool = False
    items: List[Dict[str, Any]]


class PlanCouponsPayload(BaseModel):
    company_id: Optional[int] = None
    source_type: str = "SPREADSHEET_CONSOLIDATED"
    split_mode: str = "AUTO_CAP"  # AUTO_CAP | FIXED_COUNT | INDIVIDUAL
    max_coupon_amount: float = Field(default=10000.0, gt=0)
    requested_coupon_count: Optional[int] = None
    event_base_date: Optional[str] = None
    items: List[Dict[str, Any]]
    # Para modos consolidados: resumo financeiro
    payments_summary: List[Dict[str, Any]] = Field(default_factory=list)
    # Para modo INDIVIDUAL (PDV Cronuz ou planilha individual): vendas agrupadas
    individual_sales: List[Dict[str, Any]] = Field(default_factory=list)
    # Mapeamento de nome/canonical -> cod_forma Horus (usado no modo INDIVIDUAL)
    payment_method_map: Dict[str, int] = Field(default_factory=dict)
    payment_method_names: Dict[int, str] = Field(default_factory=dict)
    credit_first_due_days: int = 30
    credit_interval_days: int = 30


class ReconcileFinancialTargetPayload(BaseModel):
    company_id: Optional[int] = None
    target_financial_amount: float = Field(..., gt=0)
    strategy: str = Field(default="SMART_RANDOM")  # SMART_RANDOM | SMART_PROPORTIONAL
    items: List[Dict[str, Any]]


class SavePaymentMappingPayload(BaseModel):
    company_id: Optional[int] = None
    payment_mapping: Dict[str, int] = Field(default_factory=dict)
    credit_first_due_days: int = Field(default=30, ge=0, le=365)
    credit_interval_days: int = Field(default=30, ge=1, le=365)


class SyncCouponsStatusPayload(BaseModel):
    company_id: Optional[int] = None
    cod_empresa: Optional[int] = None
    cod_filial: Optional[int] = None
    pos_session_id: Optional[int] = None
    coupons: List[Dict[str, Any]] = Field(default_factory=list)


class CommitClosingPayload(BaseModel):
    company_id: Optional[int] = None
    title: str = Field(..., min_length=2, max_length=255)
    source_type: str
    source_reference: Optional[str] = None
    pos_session_id: Optional[int] = None
    template_id: Optional[int] = None
    event_base_date: Optional[str] = None
    cod_empresa: int
    cod_filial: int
    cod_pdve: int
    nom_pdve: Optional[str] = None
    cod_pdv: int
    nf_serieparam: int
    cod_local: int
    nro_caixa: int
    tpo_nf: str = "NFCe"
    cod_natureza: str = "5.102"
    cod_cli: int
    nom_cli: Optional[str] = None
    max_coupon_amount: float = 10000.0
    split_mode: str = "AUTO_CAP"
    requested_coupon_count: Optional[int] = None
    coupons: List[Dict[str, Any]]
    is_test_coupon: bool = False
    financial_adjustment_meta: Optional[Dict[str, Any]] = None
    source_pos_sale_ids: Optional[List[int]] = None
    allow_duplicate_pos_sales: bool = False
    existing_batch_id: Optional[int] = None
    skip_already_sent: bool = False
    horus_dispatch_mode: Optional[str] = "AUTO"  # AUTO | DIRECT_PDV | ENVIO_CAIXA_CNF


def _get_closed_pos_sale_map(db: Session, company_id: int) -> Dict[int, Dict[str, Any]]:
    """
    Retorna mapa {pos_sale_id: {batch_id, horus_cod_serie, mode}} unificando:
      1. Vendas enviadas no modo Cupom a Cupom (HorusEventClosingCoupon.source_pos_sale_id)
      2. Vendas enviadas no modo Consolidado / Valor Total (HorusEventClosingBatch.summary_json['closed_pos_sale_ids'])
    """
    closed_map: Dict[int, Dict[str, Any]] = {}

    # 1. Cupom a cupom
    coupon_rows = (
        db.query(
            HorusEventClosingCoupon.source_pos_sale_id,
            HorusEventClosingCoupon.batch_id,
            HorusEventClosingCoupon.horus_cod_serie,
        )
        .filter(
            HorusEventClosingCoupon.company_id == company_id,
            HorusEventClosingCoupon.source_pos_sale_id.isnot(None),
            HorusEventClosingCoupon.status == "SENT",
        )
        .all()
    )
    for sale_id, batch_id, cod_serie in coupon_rows:
        closed_map[int(sale_id)] = {
            "batch_id": int(batch_id),
            "horus_cod_serie": int(cod_serie) if cod_serie is not None else None,
            "mode": "INDIVIDUAL",
        }

    # 2. Fechamento Consolidado (Valor Total)
    batch_rows = (
        db.query(
            HorusEventClosingBatch.id,
            HorusEventClosingBatch.split_mode,
            HorusEventClosingBatch.summary_json,
        )
        .filter(
            HorusEventClosingBatch.company_id == company_id,
            HorusEventClosingBatch.pos_session_id.isnot(None),
            HorusEventClosingBatch.status.in_(["SENT", "PARTIAL_ERROR"]),
        )
        .all()
    )
    for b_id, s_mode, s_json in batch_rows:
        if not isinstance(s_json, dict):
            continue
        if s_json.get("is_test_coupon"):
            continue
        ids = s_json.get("closed_pos_sale_ids") or []
        for sid in ids:
            try:
                sid_int = int(sid)
            except Exception:
                continue
            if sid_int not in closed_map:
                closed_map[sid_int] = {
                    "batch_id": int(b_id),
                    "horus_cod_serie": None,
                    "mode": str(s_mode or "CONSOLIDATED"),
                }

    return closed_map


# ── Endpoints ────────────────────────────────────────────────────────────────

@router.get("/context")
def get_event_closing_context(
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Carrega contexto completo da tela Fechamento de Eventos:
      - Filiais autorizadas do seller (cmp_seller_branch)
      - Parametrizações de PDV do Horus filtradas pelas filiais (CONFIGURACAO_PDVE)
      - Formas de pagamento do Horus (FORMA_PAGTO)
      - Modelos de planilha salvos (horus_event_closing_template)
      - Sessões recentes do PDV Cronuz (pos_session)
    """
    cid = _resolve_company_id(current_user, company_id)
    settings = _ensure_feature_enabled(db, current_user, cid)
    branches, branch_pairs = _get_allowed_branch_pairs(db, cid, settings)

    try:
        client = HorusSQLClient(db, cid)
        pdvs = _fetch_horus_pdvs(client, branch_pairs)
        payment_methods = _fetch_horus_payment_methods(client)
    except HorusSQLConfigError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        log.exception("[EventClosing] Erro ao conectar no Horus company=%s: %s", cid, e)
        raise HTTPException(
            status_code=502,
            detail=_format_horus_friendly_error("conectar e carregar os PDVs do Horus", e, wrote_to_horus=False),
        )

    all_templates = (
        db.query(HorusEventClosingTemplate)
        .filter(HorusEventClosingTemplate.company_id == cid)
        .order_by(HorusEventClosingTemplate.updated_at.desc())
        .all()
    )
    depara_tpl = next(
        (t for t in all_templates if t.mode == PAYMENT_DEPARA_TEMPLATE_MODE),
        None,
    )
    templates = [t for t in all_templates if t.mode != PAYMENT_DEPARA_TEMPLATE_MODE]
    pos_sessions = (
        db.query(POSSession)
        .filter(POSSession.company_id == cid, POSSession.status != "DELETED")
        .order_by(POSSession.opened_at.desc())
        .limit(60)
        .all()
    )

    # Calcula status de fechamento (Aberto / Parcial / Fechado) e range real de datas por sessão
    session_ids = [s.id for s in pos_sessions]
    closed_map = _get_closed_pos_sale_map(db, cid)
    session_stats: Dict[int, Dict[str, Any]] = {}
    if session_ids:
        sale_rows = (
            db.query(POSSale.id, POSSale.session_id, POSSale.sold_at, POSSale.total_amount)
            .filter(
                POSSale.company_id == cid,
                POSSale.session_id.in_(session_ids),
                POSSale.status == "COMPLETED",
            )
            .all()
        )
        for sid_sale, sess_id, sold_at, tot_amt in sale_rows:
            st = session_stats.setdefault(
                int(sess_id),
                {
                    "total_sales": 0,
                    "closed_sales": 0,
                    "pending_sales": 0,
                    "total_amount": 0.0,
                    "closed_amount": 0.0,
                    "pending_amount": 0.0,
                    "first_date": None,
                    "last_date": None,
                },
            )
            amt = round(float(tot_amt or 0.0), 2)
            st["total_sales"] += 1
            st["total_amount"] = round(st["total_amount"] + amt, 2)
            if int(sid_sale) in closed_map:
                st["closed_sales"] += 1
                st["closed_amount"] = round(st["closed_amount"] + amt, 2)
            else:
                st["pending_sales"] += 1
                st["pending_amount"] = round(st["pending_amount"] + amt, 2)
            if sold_at:
                dt_brt = sold_at.astimezone(BRT_TZ) if sold_at.tzinfo else sold_at
                d_iso = dt_brt.date().isoformat()
                if not st["first_date"] or d_iso < st["first_date"]:
                    st["first_date"] = d_iso
                if not st["last_date"] or d_iso > st["last_date"]:
                    st["last_date"] = d_iso

    def _session_closing_status(st: Optional[Dict[str, Any]]) -> str:
        if not st or st["total_sales"] == 0:
            return "EMPTY"
        if st["closed_sales"] == 0:
            return "OPEN"
        if st["pending_sales"] == 0:
            return "CLOSED"
        return "PARTIAL"

    return {
        "company_id": cid,
        "branches": branches,
        "pdvs": pdvs,
        "payment_methods": payment_methods,
        "saved_payment_mapping": {
            str(k).upper(): int(v)
            for k, v in (depara_tpl.payment_mapping or {}).items()
            if v is not None
        } if depara_tpl else {},
        "saved_credit_rules": dict(depara_tpl.rules_config or {}) if depara_tpl else {},
        "templates": [
            {
                "id": t.id,
                "name": t.name,
                "mode": t.mode,
                "sheet_name": t.sheet_name,
                "payment_sheet_name": t.payment_sheet_name,
                "header_row": t.header_row,
                "column_mapping": t.column_mapping or {},
                "payment_mapping": t.payment_mapping or {},
                "rules_config": t.rules_config or {},
                "default_pdve_code": t.default_pdve_code,
                "default_customer_code": t.default_customer_code,
                "updated_at": t.updated_at.isoformat() if t.updated_at else None,
            }
            for t in templates
        ],
        "pos_sessions": [
            {
                "id": s.id,
                "code": s.code,
                "title": s.title,
                "status": s.status,
                "total_sales_count": session_stats.get(s.id, {}).get("total_sales", int(s.total_sales_count or 0)),
                "total_sales_amount": session_stats.get(s.id, {}).get("total_amount", float(s.total_sales_amount or 0)),
                "closed_sales_count": session_stats.get(s.id, {}).get("closed_sales", 0),
                "pending_sales_count": session_stats.get(s.id, {}).get("pending_sales", 0),
                "closed_amount": session_stats.get(s.id, {}).get("closed_amount", 0.0),
                "pending_amount": session_stats.get(s.id, {}).get("pending_amount", 0.0),
                "closing_status": _session_closing_status(session_stats.get(s.id)),
                "first_sale_date": session_stats.get(s.id, {}).get("first_date"),
                "last_sale_date": session_stats.get(s.id, {}).get("last_date"),
                "opened_at": s.opened_at.isoformat() if s.opened_at else None,
                "closed_at": s.closed_at.isoformat() if s.closed_at else None,
            }
            for s in pos_sessions
        ],
    }


@router.get("/customers/search")
def search_horus_customers(
    q: str = Query("", max_length=120),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Pesquisa clientes no Horus por Nome, Código ou CPF/CNPJ (sem exigir CPF)."""
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)
    term = (q or "").strip()

    try:
        client = HorusSQLClient(db, cid)
        if not term:
            rows = client.query(
                """
                SELECT TOP 25 COD_CLI, NOM_CLI, CPF, CNPJ, EMAIL, TPO_PESSOA, STA_ATIVO, STA_APROV_FIN
                FROM CLIENTES
                WHERE COD_CLI = 1
                   OR UPPER(NOM_CLI) LIKE '%CONSUMIDOR%'
                   OR UPPER(NOM_CLI) LIKE '%FEIRA%'
                   OR UPPER(NOM_CLI) LIKE '%EVENTO%'
                ORDER BY CASE WHEN COD_CLI = 1 THEN 0 ELSE 1 END,
                         CASE WHEN ISNULL(STA_APROV_FIN, 'S') = 'S' THEN 0 ELSE 1 END,
                         COD_CLI ASC
                """,
                max_rows=30,
            )
        elif term.isdigit():
            like_doc = f"%{term}%"
            rows = client.query(
                """
                SELECT TOP 30 COD_CLI, NOM_CLI, CPF, CNPJ, EMAIL, TPO_PESSOA, STA_ATIVO, STA_APROV_FIN
                FROM CLIENTES
                WHERE COD_CLI = %s
                   OR CPF LIKE %s
                   OR CNPJ LIKE %s
                   OR NOM_CLI LIKE %s
                ORDER BY CASE WHEN COD_CLI = %s THEN 0 ELSE 1 END,
                         CASE WHEN ISNULL(STA_APROV_FIN, 'S') = 'S' THEN 0 ELSE 1 END,
                         NOM_CLI
                """,
                (int(term), like_doc, like_doc, like_doc, int(term)),
                max_rows=30,
            )
        else:
            like_txt = f"%{term}%"
            rows = client.query(
                """
                SELECT TOP 30 COD_CLI, NOM_CLI, CPF, CNPJ, EMAIL, TPO_PESSOA, STA_ATIVO, STA_APROV_FIN
                FROM CLIENTES
                WHERE NOM_CLI LIKE %s
                   OR CPF LIKE %s
                   OR CNPJ LIKE %s
                ORDER BY CASE WHEN COD_CLI = 1 THEN 0 ELSE 1 END,
                         CASE WHEN ISNULL(STA_APROV_FIN, 'S') = 'S' THEN 0 ELSE 1 END,
                         NOM_CLI
                """,
                (like_txt, like_txt, like_txt),
                max_rows=30,
            )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Erro ao pesquisar clientes no Horus: {e}")

    return {
        "customers": [
            {
                "cod_cli": int(r["COD_CLI"]),
                "nom_cli": (r.get("NOM_CLI") or "").strip(),
                "cpf": (r.get("CPF") or "").strip() or None,
                "cnpj": (r.get("CNPJ") or "").strip() or None,
                "email": (r.get("EMAIL") or "").strip() or None,
                "tpo_pessoa": (r.get("TPO_PESSOA") or "F").strip(),
                "sta_ativo": (r.get("STA_ATIVO") or "S").strip(),
                "sta_aprov_fin": (r.get("STA_APROV_FIN") or "S").strip(),
            }
            for r in rows
        ]
    }


@router.post("/customers/quick-create")
def quick_create_horus_customer(
    payload: QuickCreateCustomerPayload,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Cadastra rapidamente um cliente de evento no Horus usando o modelo COD_CLI = 1
    (CONSUMIDORES DIVERSOS — sem exigência de CPF/endereço).
    """
    cid = _resolve_company_id(current_user, payload.company_id)
    _ensure_feature_enabled(db, current_user, cid)
    nom_cli = payload.nom_cli.strip().upper()[:100]
    cpf_clean = re.sub(r"\D", "", payload.cpf or "") or None
    email_clean = (payload.email or "").strip()[:100] or None
    usu_tag = _horus_user_tag(current_user)

    client = HorusSQLClient(db, cid)
    conn = client.create_dedicated_connection(autocommit=False, timeout=60)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT ISNULL(MAX(COD_CLI), 0) + 1 AS NEXT_COD FROM CLIENTES WITH (UPDLOCK, HOLDLOCK)")
            next_row = cur.fetchone()
            next_cod = int(next_row["NEXT_COD"])

            cur.execute(
                """
                INSERT INTO CLIENTES (
                    COD_CLI, NOM_CLI, CPF, EMAIL, TPO_PESSOA, INSC_ESTADUAL,
                    ASSINANTE_CLI, STA_APROV_FIN, DAT_CADASTRO, DAT_NASCIMENTO,
                    DAT_ULT_ATL, NOM_USUARIO, NOM_RESP, STA_CONTRIBUINTE,
                    COD_RESPONSAVEL, STA_ATIVO, STA_FIDELIDADE, ORGAO_PUBLICO,
                    REVENDA, STATUS, ESTRANGEIRO
                ) VALUES (
                    %s, %s, %s, %s, 'F', 'ISENTO',
                    'N', 'S', GETDATE(), '1900-01-01',
                    GETDATE(), %s, %s, 'N',
                    1, 'S', 'N', 'N',
                    'N', 'C', 'N'
                )
                """,
                (next_cod, nom_cli, cpf_clean, email_clean, usu_tag, usu_tag),
            )
        conn.commit()
        return {
            "cod_cli": next_cod,
            "nom_cli": nom_cli,
            "cpf": cpf_clean,
            "email": email_clean,
            "tpo_pessoa": "F",
            "sta_ativo": "S",
        }
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.exception("[EventClosing] Erro ao criar cliente rapido no Horus company=%s: %s", cid, e)
        raise HTTPException(status_code=502, detail=f"Erro ao cadastrar cliente no Horus: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


# ── CRUD de Modelos de Planilha ──────────────────────────────────────────────

@router.get("/templates")
def list_templates(
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)
    rows = (
        db.query(HorusEventClosingTemplate)
        .filter(
            HorusEventClosingTemplate.company_id == cid,
            HorusEventClosingTemplate.mode != PAYMENT_DEPARA_TEMPLATE_MODE,
        )
        .order_by(HorusEventClosingTemplate.updated_at.desc())
        .all()
    )
    return {
        "templates": [
            {
                "id": t.id,
                "name": t.name,
                "mode": t.mode,
                "sheet_name": t.sheet_name,
                "payment_sheet_name": t.payment_sheet_name,
                "header_row": t.header_row,
                "column_mapping": t.column_mapping or {},
                "payment_mapping": t.payment_mapping or {},
                "rules_config": t.rules_config or {},
                "default_pdve_code": t.default_pdve_code,
                "default_customer_code": t.default_customer_code,
                "updated_at": t.updated_at.isoformat() if t.updated_at else None,
            }
            for t in rows
        ]
    }


@router.post("/templates")
def create_template(
    payload: TemplatePayload,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)
    tpl = HorusEventClosingTemplate(
        company_id=cid,
        created_by_user_id=getattr(current_user, "id", None),
        name=payload.name.strip(),
        mode=payload.mode,
        sheet_name=payload.sheet_name,
        payment_sheet_name=payload.payment_sheet_name,
        header_row=payload.header_row,
        column_mapping=payload.column_mapping,
        payment_mapping=payload.payment_mapping,
        rules_config=payload.rules_config,
        default_pdve_code=payload.default_pdve_code,
        default_customer_code=payload.default_customer_code,
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return {
        "id": tpl.id,
        "name": tpl.name,
        "mode": tpl.mode,
        "sheet_name": tpl.sheet_name,
        "payment_sheet_name": tpl.payment_sheet_name,
        "header_row": tpl.header_row,
        "column_mapping": tpl.column_mapping or {},
        "payment_mapping": tpl.payment_mapping or {},
        "rules_config": tpl.rules_config or {},
        "default_pdve_code": tpl.default_pdve_code,
        "default_customer_code": tpl.default_customer_code,
        "updated_at": tpl.updated_at.isoformat() if tpl.updated_at else None,
    }


@router.put("/templates/{template_id}")
def update_template(
    template_id: int,
    payload: TemplatePayload,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)
    tpl = (
        db.query(HorusEventClosingTemplate)
        .filter(HorusEventClosingTemplate.id == template_id, HorusEventClosingTemplate.company_id == cid)
        .first()
    )
    if not tpl:
        raise HTTPException(status_code=404, detail="Modelo não encontrado.")
    tpl.name = payload.name.strip()
    tpl.mode = payload.mode
    tpl.sheet_name = payload.sheet_name
    tpl.payment_sheet_name = payload.payment_sheet_name
    tpl.header_row = payload.header_row
    tpl.column_mapping = payload.column_mapping
    tpl.payment_mapping = payload.payment_mapping
    tpl.rules_config = payload.rules_config
    tpl.default_pdve_code = payload.default_pdve_code
    tpl.default_customer_code = payload.default_customer_code
    db.commit()
    db.refresh(tpl)
    return {
        "id": tpl.id,
        "name": tpl.name,
        "mode": tpl.mode,
        "sheet_name": tpl.sheet_name,
        "payment_sheet_name": tpl.payment_sheet_name,
        "header_row": tpl.header_row,
        "column_mapping": tpl.column_mapping or {},
        "payment_mapping": tpl.payment_mapping or {},
        "rules_config": tpl.rules_config or {},
        "default_pdve_code": tpl.default_pdve_code,
        "default_customer_code": tpl.default_customer_code,
        "updated_at": tpl.updated_at.isoformat() if tpl.updated_at else None,
    }


@router.delete("/templates/{template_id}")
def delete_template(
    template_id: int,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)
    tpl = (
        db.query(HorusEventClosingTemplate)
        .filter(HorusEventClosingTemplate.id == template_id, HorusEventClosingTemplate.company_id == cid)
        .first()
    )
    if not tpl:
        raise HTTPException(status_code=404, detail="Modelo não encontrado.")
    db.delete(tpl)
    db.commit()
    return {"deleted": True}


# ── Upload & Leitura de Planilhas ────────────────────────────────────────────

@router.post("/spreadsheet/inspect")
async def inspect_spreadsheet(
    file: UploadFile = File(...),
    sheet_name: Optional[str] = Form(None),
    header_row: int = Form(1),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Inspeciona a planilha enviada (.xlsx / .csv — limite 10 MB):
      - Lista abas disponíveis
      - Extrai cabeçalhos + 12 linhas de preview
      - Auto-sugere o mapeamento das colunas obrigatórias (ISBN, Qtd, Valor)
      - Detecta automaticamente aba secundária de resumo financeiro (ex: Planilha2)
    """
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)

    raw_bytes = await file.read(MAX_SPREADSHEET_BYTES + 1)
    if len(raw_bytes) > MAX_SPREADSHEET_BYTES:
        raise HTTPException(
            status_code=413,
            detail="O arquivo excede o limite máximo permitido de 10 MB para planilhas de eventos.",
        )

    sheets = _read_uploaded_spreadsheet(raw_bytes, file.filename or "planilha.xlsx")
    sheet_names = list(sheets.keys())
    if not sheet_names:
        raise HTTPException(status_code=400, detail="Planilha vazia.")

    active_sheet = sheet_name if sheet_name in sheets else sheet_names[0]
    rows = sheets[active_sheet]

    hdr_idx = max(0, int(header_row or 1) - 1)
    headers_raw = rows[hdr_idx] if hdr_idx < len(rows) else []
    headers = [str(c).strip() if c is not None and str(c).strip() else f"Coluna {i + 1}" for i, c in enumerate(headers_raw)]

    preview_rows = []
    for r in rows[hdr_idx + 1 : hdr_idx + 13]:
        row_obj = {}
        for i, h in enumerate(headers):
            val = r[i] if i < len(r) else None
            row_obj[h] = "" if val is None else str(val).strip()
        preview_rows.append(row_obj)

    suggested_mapping = _suggest_column_mapping(headers)

    # Verifica se outra aba possui resumo financeiro (como Planilha2 da Feira POA)
    detected_payment_sheet = None
    detected_payments: List[Dict[str, Any]] = []
    for s_name in sheet_names:
        if s_name == active_sheet:
            continue
        p_sum = _extract_payment_summary_from_sheet(sheets[s_name])
        if p_sum:
            detected_payment_sheet = s_name
            detected_payments = p_sum
            break

    return {
        "filename": file.filename,
        "sheet_names": sheet_names,
        "active_sheet": active_sheet,
        "header_row": hdr_idx + 1,
        "total_rows": max(0, len(rows) - (hdr_idx + 1)),
        "headers": headers,
        "preview_rows": preview_rows,
        "suggested_mapping": suggested_mapping,
        "detected_payment_sheet": detected_payment_sheet,
        "detected_payments": detected_payments,
    }


@router.post("/spreadsheet/parse")
async def parse_and_validate_spreadsheet(
    file: UploadFile = File(...),
    mode: str = Form("CONSOLIDATED"),
    sheet_name: Optional[str] = Form(None),
    payment_sheet_name: Optional[str] = Form(None),
    header_row: int = Form(1),
    column_mapping_json: str = Form("{}"),
    cod_empresa: Optional[int] = Form(None),
    cod_filial: Optional[int] = Form(None),
    cod_local: Optional[int] = Form(None),
    valida_saldo: bool = Form(False),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Faz o parsing completo da planilha usando o mapeamento escolhido e cruza todos os ISBNs
    em lote no Horus ERP, retornando itens enriquecidos + divergências + resumo financeiro detectado.
    """
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)

    raw_bytes = await file.read(MAX_SPREADSHEET_BYTES + 1)
    if len(raw_bytes) > MAX_SPREADSHEET_BYTES:
        raise HTTPException(
            status_code=413,
            detail="O arquivo excede o limite máximo permitido de 10 MB para planilhas de eventos.",
        )

    try:
        col_map = json.loads(column_mapping_json or "{}")
    except Exception:
        raise HTTPException(status_code=400, detail="Mapeamento de colunas JSON inválido.")

    if not col_map.get("isbn") or not col_map.get("quantity") or not col_map.get("net_value"):
        raise HTTPException(
            status_code=400,
            detail="Mapeie obrigatoriamente as colunas de ISBN/EAN, Quantidade e Valor Vendido.",
        )

    sheets = _read_uploaded_spreadsheet(raw_bytes, file.filename or "planilha.xlsx")
    active_sheet = sheet_name if sheet_name in sheets else list(sheets.keys())[0]
    rows = sheets[active_sheet]

    hdr_idx = max(0, int(header_row or 1) - 1)
    if hdr_idx >= len(rows):
        raise HTTPException(status_code=400, detail="Linha de cabeçalho fora do limite da planilha.")

    headers = [str(c).strip() if c is not None and str(c).strip() else f"Coluna {i + 1}" for i, c in enumerate(rows[hdr_idx])]
    idx_by_name = {h: i for i, h in enumerate(headers)}

    def _col_idx(key: str) -> Optional[int]:
        col_name = col_map.get(key)
        if not col_name:
            return None
        return idx_by_name.get(str(col_name).strip())

    i_isbn = _col_idx("isbn")
    i_qty = _col_idx("quantity")
    i_net = _col_idx("net_value")
    i_gross = _col_idx("gross_value")
    i_desc = _col_idx("description")
    i_ret = _col_idx("returned_qty")
    i_cupom = _col_idx("coupon_ref")
    i_date = _col_idx("sale_date")
    i_pay = _col_idx("payment_method")
    i_inst = _col_idx("installments")

    if i_isbn is None or i_qty is None or i_net is None:
        raise HTTPException(status_code=400, detail="Uma ou mais colunas obrigatórias mapeadas não foram encontradas na aba selecionada.")

    net_type = str(col_map.get("net_value_type") or "TOTAL").upper()
    gross_type = str(col_map.get("gross_value_type") or "TOTAL").upper()

    parsed_items: List[Dict[str, Any]] = []
    skipped_zero_rows = 0
    for r_offset, r in enumerate(rows[hdr_idx + 1 :], start=hdr_idx + 2):
        # Ignora linhas totalmente em branco
        if not any(cell is not None and str(cell).strip() != "" for cell in r):
            continue

        raw_isbn = r[i_isbn] if i_isbn < len(r) else None
        isbn = _clean_isbn(raw_isbn)
        desc = str(r[i_desc]).strip() if (i_desc is not None and i_desc < len(r) and r[i_desc] is not None) else ""
        # Ignora linha de rodapé "TOTAL" sem ISBN
        if not isbn and (not desc or "total" in _norm_text(desc)):
            continue

        qty_raw = _parse_br_us_number(r[i_qty] if i_qty < len(r) else 0)
        ret_raw = _parse_br_us_number(r[i_ret] if (i_ret is not None and i_ret < len(r)) else 0)
        qty = int(round(qty_raw - ret_raw))

        net_raw = _parse_br_us_number(r[i_net] if i_net < len(r) else 0)
        net_total = round(net_raw * max(qty, 0), 2) if net_type == "UNIT" else round(net_raw, 2)

        # Em planilhas de consignação/evento (ex: Enviada vs Devolvida = 0 vendida e R$ 0,00),
        # ignora automaticamente linhas completamente sem venda para não poluir divergências nem sobrecarregar o Horus.
        if qty == 0 and abs(net_total) < 0.005:
            skipped_zero_rows += 1
            continue

        gross_unit = 0.0
        if i_gross is not None and i_gross < len(r):
            gross_raw = _parse_br_us_number(r[i_gross])
            if gross_raw > 0:
                gross_unit = round(gross_raw, 2) if gross_type == "UNIT" else (round(gross_raw / qty, 2) if qty > 0 else 0.0)

        coupon_ref = str(r[i_cupom]).strip() if (i_cupom is not None and i_cupom < len(r) and r[i_cupom] is not None) else None
        sale_dt = _parse_date_flexible(r[i_date] if (i_date is not None and i_date < len(r)) else None)
        pay_m = str(r[i_pay]).strip() if (i_pay is not None and i_pay < len(r) and r[i_pay] is not None) else None
        inst_n = int(round(_parse_br_us_number(r[i_inst]))) if (i_inst is not None and i_inst < len(r) and r[i_inst] is not None) else 1

        parsed_items.append({
            "row_id": f"xl-{r_offset}",
            "row_number": r_offset,
            "isbn": isbn,
            "description": desc,
            "quantity": qty,
            "net_total": net_total,
            "gross_unit": gross_unit,
            "coupon_ref": coupon_ref,
            "sale_date": sale_dt.isoformat() if sale_dt else None,
            "payment_method": pay_m,
            "installments": max(1, inst_n or 1),
        })

    if not parsed_items:
        raise HTTPException(status_code=400, detail="Nenhum item válido encontrado na planilha com esse mapeamento.")

    # Cruzamento em lote no Horus
    try:
        client = HorusSQLClient(db, cid)
        isbn_map = _lookup_horus_items_by_isbn(
            client,
            [it["isbn"] for it in parsed_items],
            cod_empresa=cod_empresa,
            cod_filial=cod_filial,
            cod_local=cod_local,
        )
    except Exception as e:
        log.exception("[EventClosing] Erro ao cruzar ISBNs da planilha company=%s: %s", cid, e)
        raise HTTPException(
            status_code=502,
            detail=_format_horus_friendly_error("cruzar os ISBNs da planilha no Horus", e, wrote_to_horus=False),
        )

    enriched_items, summary = _evaluate_item_divergences(parsed_items, isbn_map, valida_saldo=valida_saldo)
    summary["skipped_zero_rows"] = skipped_zero_rows

    # Resumo financeiro da aba 2 (se informada)
    detected_payments: List[Dict[str, Any]] = []
    if payment_sheet_name and payment_sheet_name in sheets:
        detected_payments = _extract_payment_summary_from_sheet(sheets[payment_sheet_name])

    # Se modo INDIVIDUAL_COUPONS, também agrupa preview das vendas individuais
    individual_sales: List[Dict[str, Any]] = []
    if str(mode).upper() == "INDIVIDUAL_COUPONS":
        by_ref: Dict[str, Dict[str, Any]] = {}
        for it in enriched_items:
            ref = it.get("coupon_ref") or f"LINHA-{it['row_number']}"
            if ref not in by_ref:
                by_ref[ref] = {
                    "coupon_ref": ref,
                    "sale_date": it.get("sale_date") or date.today().isoformat(),
                    "payment_method": it.get("payment_method") or "DINHEIRO",
                    "installments": int(it.get("installments") or 1),
                    "items": [],
                    "total_net": 0.0,
                }
            by_ref[ref]["items"].append(it)
            by_ref[ref]["total_net"] = round(by_ref[ref]["total_net"] + float(it["net_total"]), 2)
        individual_sales = list(by_ref.values())

    return {
        "filename": file.filename,
        "mode": mode,
        "items": enriched_items,
        "summary": summary,
        "detected_payments": detected_payments,
        "individual_sales": individual_sales,
    }


# ── Origem: PDV do Cronuz ────────────────────────────────────────────────────

@router.get("/pos-sessions/{session_id}/period-status")
def get_cronuz_pos_session_period_status(
    session_id: int,
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Retorna o status de fechamento de uma sessão/evento do PDV Cronuz,
    quebrado dia a dia e resumido pelo período selecionado (Aberto / Parcial / Fechado).
    """
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)

    session_obj = (
        db.query(POSSession)
        .filter(POSSession.id == session_id, POSSession.company_id == cid)
        .first()
    )
    if not session_obj:
        raise HTTPException(status_code=404, detail="Sessão do PDV B2B não encontrada.")

    sales = (
        db.query(POSSale.id, POSSale.sold_at, POSSale.total_amount)
        .filter(
            POSSale.company_id == cid,
            POSSale.session_id == session_id,
            POSSale.status == "COMPLETED",
        )
        .order_by(POSSale.sold_at.asc(), POSSale.id.asc())
        .all()
    )
    closed_map = _get_closed_pos_sale_map(db, cid)

    d_from = _parse_date_flexible(date_from)
    d_to = _parse_date_flexible(date_to)

    by_day: Dict[str, Dict[str, Any]] = {}
    period_summary = {
        "total_sales": 0,
        "total_amount": 0.0,
        "closed_sales": 0,
        "closed_amount": 0.0,
        "pending_sales": 0,
        "pending_amount": 0.0,
        "status": "EMPTY",
    }

    for sale_id, sold_at, tot_amt in sales:
        dt_brt = sold_at.astimezone(BRT_TZ) if sold_at and sold_at.tzinfo else sold_at
        sale_day = dt_brt.date() if dt_brt else date.today()
        d_iso = sale_day.isoformat()
        amt = round(float(tot_amt or 0.0), 2)
        c_info = closed_map.get(int(sale_id))

        day_rec = by_day.setdefault(
            d_iso,
            {
                "date": d_iso,
                "total_sales": 0,
                "total_amount": 0.0,
                "closed_sales": 0,
                "closed_amount": 0.0,
                "pending_sales": 0,
                "pending_amount": 0.0,
                "batch_ids": set(),
            },
        )
        day_rec["total_sales"] += 1
        day_rec["total_amount"] = round(day_rec["total_amount"] + amt, 2)
        if c_info:
            day_rec["closed_sales"] += 1
            day_rec["closed_amount"] = round(day_rec["closed_amount"] + amt, 2)
            day_rec["batch_ids"].add(c_info["batch_id"])
        else:
            day_rec["pending_sales"] += 1
            day_rec["pending_amount"] = round(day_rec["pending_amount"] + amt, 2)

        # Acumula no resumo do período filtrado
        in_period = True
        if d_from and sale_day < d_from:
            in_period = False
        if d_to and sale_day > d_to:
            in_period = False
        if in_period:
            period_summary["total_sales"] += 1
            period_summary["total_amount"] = round(period_summary["total_amount"] + amt, 2)
            if c_info:
                period_summary["closed_sales"] += 1
                period_summary["closed_amount"] = round(period_summary["closed_amount"] + amt, 2)
            else:
                period_summary["pending_sales"] += 1
                period_summary["pending_amount"] = round(period_summary["pending_amount"] + amt, 2)

    if period_summary["total_sales"] == 0:
        period_summary["status"] = "EMPTY"
    elif period_summary["closed_sales"] == 0:
        period_summary["status"] = "OPEN"
    elif period_summary["pending_sales"] == 0:
        period_summary["status"] = "CLOSED"
    else:
        period_summary["status"] = "PARTIAL"

    days_list = []
    for d_iso in sorted(by_day.keys()):
        rec = by_day[d_iso]
        if rec["closed_sales"] == 0:
            st_day = "OPEN"
        elif rec["pending_sales"] == 0:
            st_day = "CLOSED"
        else:
            st_day = "PARTIAL"
        days_list.append({
            "date": rec["date"],
            "total_sales": rec["total_sales"],
            "total_amount": rec["total_amount"],
            "closed_sales": rec["closed_sales"],
            "closed_amount": rec["closed_amount"],
            "pending_sales": rec["pending_sales"],
            "pending_amount": rec["pending_amount"],
            "status": st_day,
            "batch_ids": sorted(rec["batch_ids"]),
        })

    return {
        "session": {
            "id": session_obj.id,
            "code": session_obj.code,
            "title": session_obj.title,
            "status": session_obj.status,
        },
        "period_summary": period_summary,
        "days": days_list,
    }


@router.get("/pos-sessions/{session_id}/sales")
def load_cronuz_pos_session_sales(
    session_id: int,
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    include_already_sent: bool = Query(False),
    cod_empresa: Optional[int] = Query(None),
    cod_filial: Optional[int] = Query(None),
    cod_local: Optional[int] = Query(None),
    valida_saldo: bool = Query(False),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Carrega as vendas realizadas no PDV do Cronuz para uma sessão/evento,
    com decomposição completa de pagamentos/parcelas/MISTO, trava anti-duplicidade
    e cruzamento em lote com o Horus ERP via ISBN.
    """
    from app.api.pos import _parse_payment_breakdown

    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)

    session_obj = (
        db.query(POSSession)
        .filter(POSSession.id == session_id, POSSession.company_id == cid)
        .first()
    )
    if not session_obj:
        raise HTTPException(status_code=404, detail="Sessão do PDV B2B não encontrada.")

    q = (
        db.query(POSSale)
        .filter(
            POSSale.company_id == cid,
            POSSale.session_id == session_id,
            POSSale.status == "COMPLETED",
        )
        .order_by(POSSale.sold_at.asc(), POSSale.id.asc())
    )
    sales = q.all()

    # Verifica quais vendas já foram enviadas anteriormente (cupom a cupom OU consolidado)
    closed_map = _get_closed_pos_sale_map(db, cid)

    d_from = _parse_date_flexible(date_from)
    d_to = _parse_date_flexible(date_to)

    flat_items: List[Dict[str, Any]] = []
    sales_payload: List[Dict[str, Any]] = []
    loaded_pos_sale_ids: List[int] = []
    skipped_in_period_count = 0
    # Agrupa pagamentos por (sale_date, canonical, installments) para replicar exatamente data + parcelas do Cronuz
    payment_totals_by_date_key: Dict[Tuple[str, str, int], float] = {}
    payment_overview_by_key: Dict[Tuple[str, int], Dict[str, Any]] = {}

    for s in sales:
        sold_dt_brt = s.sold_at.astimezone(BRT_TZ) if s.sold_at and s.sold_at.tzinfo else s.sold_at
        sale_day = sold_dt_brt.date() if sold_dt_brt else date.today()
        sale_day_iso = sale_day.isoformat()
        if d_from and sale_day < d_from:
            continue
        if d_to and sale_day > d_to:
            continue

        closed_info = closed_map.get(s.id)
        already_sent_serie = closed_info.get("horus_cod_serie") if closed_info else None
        if closed_info and not include_already_sent:
            skipped_in_period_count += 1
            continue

        loaded_pos_sale_ids.append(int(s.id))
        total_amt = round(float(s.total_amount or 0.0), 2)
        subtotal_amt = round(float(s.subtotal or total_amt), 2)
        discount_amt = round(float(s.discount or 0.0), 2)

        # Decompõe pagamento com parcelas por perna (inclusive MISTO)
        breakdown_map, display_label, _, installments = _parse_payment_breakdown(
            s.payment_method, s.payment_details, total_amt
        )
        payment_legs: List[Dict[str, Any]] = []
        details_obj = {}
        if s.payment_details:
            try:
                details_obj = json.loads(s.payment_details) if isinstance(s.payment_details, str) else s.payment_details
            except Exception:
                details_obj = {}

        if (s.payment_method or "").upper() == "MISTO" and isinstance(details_obj.get("payments"), list):
            for p in details_obj["payments"]:
                m = str(p.get("method") or "OUTROS").upper().strip()
                a = round(float(p.get("amount") or 0.0), 2)
                raw_inst = p.get("installments") or p.get("parcelas") or 1
                inst = int(raw_inst) if m == "CREDITO" else 1
                if a > 0:
                    canon_key = m if m in ("CREDITO", "DEBITO", "DINHEIRO", "PIX") else "OUTROS"
                    payment_legs.append({"canonical": canon_key, "amount": a, "installments": inst})
                    payment_totals_by_date_key[(sale_day_iso, canon_key, inst)] = round(
                        payment_totals_by_date_key.get((sale_day_iso, canon_key, inst), 0.0) + a, 2
                    )
                    ov = payment_overview_by_key.setdefault((canon_key, inst), {"count": 0, "amount": 0.0})
                    ov["count"] += 1
                    ov["amount"] = round(ov["amount"] + a, 2)
        else:
            for k, v in breakdown_map.items():
                if v > 0:
                    inst = int(installments or 1) if k == "CREDITO" else 1
                    canon_key = k if k in ("CREDITO", "DEBITO", "DINHEIRO", "PIX") else "OUTROS"
                    payment_legs.append({"canonical": canon_key, "amount": round(v, 2), "installments": inst})
                    payment_totals_by_date_key[(sale_day_iso, canon_key, inst)] = round(
                        payment_totals_by_date_key.get((sale_day_iso, canon_key, inst), 0.0) + round(v, 2), 2
                    )
                    ov = payment_overview_by_key.setdefault((canon_key, inst), {"count": 0, "amount": 0.0})
                    ov["count"] += 1
                    ov["amount"] = round(ov["amount"] + round(v, 2), 2)

        # Rateia eventual desconto de cabeçalho proporcionalmente nos itens da venda
        sale_items_raw = list(s.items or [])
        items_gross_sum = sum((float(si.total_price or 0.0) for si in sale_items_raw), 0.0)
        sale_item_ids: List[str] = []

        acc_net = Decimal("0.00")
        target_net = _dec2(total_amt)
        for idx_i, si in enumerate(sale_items_raw):
            qty = int(round(float(si.quantity or 0)))
            item_tot_raw = _dec2(si.total_price or 0)
            if discount_amt > 0 and items_gross_sum > 0:
                if idx_i == len(sale_items_raw) - 1:
                    item_net = max(Decimal("0.00"), target_net - acc_net)
                else:
                    ratio = Decimal(str(float(item_tot_raw) / items_gross_sum))
                    item_net = _dec2(target_net * ratio)
                acc_net += item_net
            else:
                item_net = item_tot_raw
                acc_net += item_net

            rid = f"pos-{s.id}-{si.id}"
            sale_item_ids.append(rid)
            flat_items.append({
                "row_id": rid,
                "row_number": len(flat_items) + 1,
                "isbn": _clean_isbn(si.barcode),
                "description": si.title,
                "quantity": qty,
                "gross_unit": float(si.unit_price or 0),
                "net_total": float(item_net),
                "coupon_ref": s.sale_number,
                "sale_date": sale_day.isoformat(),
                "payment_method": display_label,
                "installments": installments or 1,
                "source_pos_sale_id": s.id,
            })

        sales_payload.append({
            "pos_sale_id": s.id,
            "coupon_ref": s.sale_number,
            "sale_date": sale_day.isoformat(),
            "sold_at": sold_dt_brt.isoformat() if sold_dt_brt else None,
            "customer_name": s.customer_name,
            "customer_document": s.customer_document,
            "payment_display": display_label,
            "payment_legs": payment_legs,
            "subtotal": subtotal_amt,
            "discount": discount_amt,
            "total_net": total_amt,
            "item_row_ids": sale_item_ids,
            "already_sent_cod_serie": already_sent_serie,
        })

    # Cruzamento em lote no Horus
    try:
        client = HorusSQLClient(db, cid)
        isbn_map = _lookup_horus_items_by_isbn(
            client,
            [it["isbn"] for it in flat_items],
            cod_empresa=cod_empresa,
            cod_filial=cod_filial,
            cod_local=cod_local,
        )
    except Exception as e:
        log.exception("[EventClosing] Erro ao cruzar ISBNs da planilha company=%s: %s", cid, e)
        raise HTTPException(
            status_code=502,
            detail=_format_horus_friendly_error("cruzar os ISBNs da planilha no Horus", e, wrote_to_horus=False),
        )

    enriched_items, summary = _evaluate_item_divergences(flat_items, isbn_map, valida_saldo=valida_saldo)

    detected_payments = [
        {
            "label": f"{canon} ({inst}x)" if canon == "CREDITO" and inst > 1 else canon,
            "canonical": canon,
            "installments": inst,
            "sale_date": d_iso,
            "amount": round(v, 2),
        }
        for (d_iso, canon, inst), v in sorted(payment_totals_by_date_key.items())
        if round(v, 2) > 0
    ]

    payments_overview = [
        {
            "label": f"{canon} ({inst}x)" if canon == "CREDITO" and inst > 1 else canon,
            "canonical": canon,
            "installments": inst,
            "count": ov["count"],
            "amount": round(ov["amount"], 2),
        }
        for (canon, inst), ov in sorted(payment_overview_by_key.items())
        if round(ov["amount"], 2) > 0
    ]

    return {
        "session": {
            "id": session_obj.id,
            "code": session_obj.code,
            "title": session_obj.title,
            "status": session_obj.status,
        },
        "items": enriched_items,
        "summary": summary,
        "sales": sales_payload,
        "loaded_pos_sale_ids": loaded_pos_sale_ids,
        "detected_payments": detected_payments,
        "payments_overview": payments_overview,
        "skipped_already_sent_count": skipped_in_period_count,
    }


# ── Re-validação Inline de Divergências ──────────────────────────────────────

@router.post("/validate-items")
def revalidate_items(
    payload: ValidateItemsPayload,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Re-cruza a lista editada pelo usuário contra o Horus (ISBN, Capa e Saldo do Local)."""
    cid = _resolve_company_id(current_user, payload.company_id)
    _ensure_feature_enabled(db, current_user, cid)

    try:
        client = HorusSQLClient(db, cid)
        isbn_map = _lookup_horus_items_by_isbn(
            client,
            [it.get("isbn", "") for it in payload.items],
            cod_empresa=payload.cod_empresa,
            cod_filial=payload.cod_filial,
            cod_local=payload.cod_local,
        )
    except Exception as e:
        log.exception("[EventClosing] Erro ao validar itens editados company=%s: %s", cid, e)
        raise HTTPException(
            status_code=502,
            detail=_format_horus_friendly_error("revalidar os itens no Horus", e, wrote_to_horus=False),
        )

    enriched, summary = _evaluate_item_divergences(payload.items, isbn_map, valida_saldo=payload.valida_saldo)
    return {"items": enriched, "summary": summary}


# ── Conciliação Inteligente pelo Valor Financeiro Efetivado ──────────────────

def _apply_smart_financial_target(
    items: List[Dict[str, Any]],
    target_amount: Decimal,
    strategy: str = "SMART_RANDOM",
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Ajusta os valores líquidos dos itens válidos para fechar EXATAMENTE no valor financeiro efetivado
    (relatório de cartões, PIX, dinheiro), usando critérios inteligentes:
      - Acréscimo (+Δ): prioriza itens com maior folga até o preço de capa Horus (headroom),
        maior desconto atual e maior quantidade vendida (diluindo a média unitária de forma natural),
        sem estourar o preço de capa enquanto houver folga no acervo.
      - Redução (-Δ): distribui o desconto nos itens de maior valor/giro sem zerar nenhum item.
      - Precisão absoluta em Decimal: SUM(items_validos.net_total) == target_amount (diferença R$ 0,00).
    """
    updated = [dict(it) for it in items]
    eligible_indices = [
        i for i, it in enumerate(updated)
        if it.get("status") != "ERROR"
        and it.get("cod_item") is not None
        and int(it.get("quantity") or 0) > 0
        and _dec2(it.get("net_total") or 0) > Decimal("0.00")
    ]
    if not eligible_indices:
        raise HTTPException(
            status_code=400,
            detail="Não há itens válidos para aplicar o ajuste financeiro. Resolva ou remova os erros primeiro.",
        )

    original_total = sum((_dec2(updated[i]["net_total"]) for i in eligible_indices), Decimal("0.00"))
    target_dec = _dec2(target_amount)
    delta = target_dec - original_total

    # Limpa delta anterior antes de aplicar novo
    for it in updated:
        it["financial_adjustment_delta"] = 0.0

    if delta == Decimal("0.00"):
        return updated, {
            "original_total": float(original_total),
            "target_total": float(target_dec),
            "delta": 0.0,
            "adjusted_items_count": 0,
            "exceeded_cover_price": False,
            "strategy": strategy,
        }

    strat = str(strategy or "SMART_RANDOM").upper()
    deltas_by_idx: Dict[int, Decimal] = {i: Decimal("0.00") for i in eligible_indices}
    exceeded_cover = False

    if delta > Decimal("0.00"):
        # Calcula folga até a capa (headroom) e score de naturalidade de cada item elegível
        meta = []
        for i in eligible_indices:
            it = updated[i]
            qty = int(it["quantity"])
            net = _dec2(it["net_total"])
            capa_u = _dec2(it.get("horus_cover_price") or it.get("gross_unit") or 0)
            capa_tot = _dec2(capa_u * Decimal(qty))
            headroom = max(Decimal("0.00"), capa_tot - net)
            disc_pct = float(headroom / capa_tot) if capa_tot > Decimal("0.00") else 0.0
            # Score favorece folga alta, desconto percentual maior e quantidade maior (média unitária mais suave)
            score = float(headroom) * (1.0 + disc_pct * 1.5) * (1.0 + min(qty, 30) / 25.0)
            meta.append({
                "idx": i,
                "qty": qty,
                "net": net,
                "capa_tot": capa_tot,
                "headroom": headroom,
                "score": score,
            })

        total_headroom = sum((m["headroom"] for m in meta), Decimal("0.00"))
        with_headroom = [m for m in meta if m["headroom"] > Decimal("0.00")]

        def _distribute_capped(pool: List[Dict[str, Any]], amount_to_add: Decimal, randomize_weights: bool) -> Decimal:
            rem = amount_to_add
            # Loop iterativo garante que quem bater no teto da capa redistribui o resto nos outros
            active = [dict(m, cap_left=m["headroom"]) for m in pool if m["headroom"] > Decimal("0.00")]
            for _ in range(12):
                if rem <= Decimal("0.00") or not active:
                    break
                weights = []
                for a in active:
                    base_w = float(a["cap_left"]) * (1.0 + min(a["qty"], 25) / 30.0)
                    w = base_w * (random.uniform(0.70, 1.30) if randomize_weights else 1.0)
                    weights.append(max(w, 0.01))
                w_sum = sum(weights)
                next_active = []
                applied_round = Decimal("0.00")
                for a, w in zip(active, weights):
                    share = _dec2(rem * Decimal(str(w / w_sum)))
                    if share > a["cap_left"]:
                        share = a["cap_left"]
                    if share > rem - applied_round:
                        share = rem - applied_round
                    if share > Decimal("0.00"):
                        deltas_by_idx[a["idx"]] += share
                        a["cap_left"] -= share
                        applied_round += share
                    if a["cap_left"] > Decimal("0.00"):
                        next_active.append(a)
                rem -= applied_round
                if applied_round == Decimal("0.00"):
                    # Distribui centavos residuais 1 a 1 em quem ainda tem folga
                    for a in next_active:
                        if rem <= Decimal("0.00"):
                            break
                        take = min(rem, a["cap_left"])
                        deltas_by_idx[a["idx"]] += take
                        a["cap_left"] -= take
                        rem -= take
                    break
                active = next_active
            return rem

        remaining = delta
        if with_headroom:
            if strat == "SMART_RANDOM" and len(with_headroom) > 3 and total_headroom > delta * Decimal("1.15"):
                # Seleciona subconjunto aleatório ponderado pelo score até atingir folga confortável (~1.4x do delta)
                candidates = list(with_headroom)
                chosen: List[Dict[str, Any]] = []
                chosen_hr = Decimal("0.00")
                min_items = min(len(candidates), max(4, int(len(candidates) * 0.30)))
                max_items = min(len(candidates), max(min_items, int(len(candidates) * 0.65)))
                while candidates and (len(chosen) < min_items or (chosen_hr < delta * Decimal("1.40") and len(chosen) < max_items)):
                    scores = [max(c["score"], 0.01) for c in candidates]
                    picked = random.choices(candidates, weights=scores, k=1)[0]
                    chosen.append(picked)
                    chosen_hr += picked["headroom"]
                    candidates.remove(picked)
                # Garante folga suficiente caso sorteio tenha ficado abaixo do delta
                while candidates and chosen_hr < delta:
                    best = max(candidates, key=lambda c: c["headroom"])
                    chosen.append(best)
                    chosen_hr += best["headroom"]
                    candidates.remove(best)
                remaining = _distribute_capped(chosen, remaining, randomize_weights=True)
            else:
                remaining = _distribute_capped(with_headroom, remaining, randomize_weights=(strat == "SMART_RANDOM"))

        # Se ainda sobrar excedente acima de 100% da capa de todos os itens
        if remaining > Decimal("0.00"):
            exceeded_cover = True
            pool_all = sorted(meta, key=lambda m: (m["qty"], float(m["net"])), reverse=True)
            if strat == "SMART_RANDOM" and len(pool_all) > 4:
                k = max(3, int(len(pool_all) * 0.45))
                pool_all = pool_all[:k]
            w_tot = sum((float(m["net"]) * (1.0 + m["qty"] / 20.0) for m in pool_all), 0.0) or 1.0
            acc = Decimal("0.00")
            for idx_p, m in enumerate(pool_all):
                if idx_p == len(pool_all) - 1:
                    share = remaining - acc
                else:
                    w = float(m["net"]) * (1.0 + m["qty"] / 20.0)
                    share = _dec2(remaining * Decimal(str(w / w_tot)))
                if share > Decimal("0.00"):
                    deltas_by_idx[m["idx"]] += share
                    acc += share
    else:
        # Redução / desconto (-Δ): distribui sem zerar nenhum item
        to_subtract = abs(delta)
        max_possible_cut = sum(
            (max(Decimal("0.00"), _dec2(updated[i]["net_total"]) - Decimal("0.50")) for i in eligible_indices),
            Decimal("0.00"),
        )
        if to_subtract > max_possible_cut:
            raise HTTPException(
                status_code=400,
                detail="O valor financeiro efetivado é muito baixo para a quantidade de itens válidos (deixaria itens zerados).",
            )
        pool_cut = []
        for i in eligible_indices:
            it = updated[i]
            net = _dec2(it["net_total"])
            qty = int(it["quantity"])
            # Margem segura de corte preferencial (até 50% do item); fallback até net - 0.50
            safe_cut = max(Decimal("0.00"), min(_dec2(net * Decimal("0.50")), net - Decimal("0.50")))
            hard_cut = max(Decimal("0.00"), net - Decimal("0.50"))
            pool_cut.append({"idx": i, "qty": qty, "net": net, "safe_cut": safe_cut, "hard_cut": hard_cut})

        if strat == "SMART_RANDOM" and len(pool_cut) > 4:
            selected_cut = []
            cands = list(pool_cut)
            sel_cap = Decimal("0.00")
            min_n = max(4, int(len(cands) * 0.35))
            while cands and (len(selected_cut) < min_n or sel_cap < to_subtract * Decimal("1.35")):
                ws = [max(float(c["safe_cut"]) * (1.0 + c["qty"] / 20.0), 0.01) for c in cands]
                pk = random.choices(cands, weights=ws, k=1)[0]
                selected_cut.append(pk)
                sel_cap += pk["safe_cut"]
                cands.remove(pk)
            if sel_cap < to_subtract:
                selected_cut = pool_cut
        else:
            selected_cut = pool_cut

        rem_cut = to_subtract
        for cap_field in ("safe_cut", "hard_cut"):
            if rem_cut <= Decimal("0.00"):
                break
            avail = [c for c in selected_cut if (c[cap_field] - abs(deltas_by_idx[c["idx"]])) > Decimal("0.00")]
            for _ in range(10):
                if rem_cut <= Decimal("0.00") or not avail:
                    break
                ws = [
                    max(float(c[cap_field] - abs(deltas_by_idx[c["idx"]])) * (random.uniform(0.75, 1.25) if strat == "SMART_RANDOM" else 1.0), 0.01)
                    for c in avail
                ]
                ws_sum = sum(ws)
                applied = Decimal("0.00")
                next_avail = []
                for c, w in zip(avail, ws):
                    left = c[cap_field] - abs(deltas_by_idx[c["idx"]])
                    share = _dec2(rem_cut * Decimal(str(w / ws_sum)))
                    if share > left:
                        share = left
                    if share > rem_cut - applied:
                        share = rem_cut - applied
                    if share > Decimal("0.00"):
                        deltas_by_idx[c["idx"]] -= share
                        applied += share
                    if (c[cap_field] - abs(deltas_by_idx[c["idx"]])) > Decimal("0.00"):
                        next_avail.append(c)
                rem_cut -= applied
                if applied == Decimal("0.00"):
                    for c in next_avail:
                        if rem_cut <= Decimal("0.00"):
                            break
                        left = c[cap_field] - abs(deltas_by_idx[c["idx"]])
                        take = min(rem_cut, left)
                        deltas_by_idx[c["idx"]] -= take
                        rem_cut -= take
                    break
                avail = next_avail

    # Aplica os deltas e recalcula campos derivados e divergências de preço
    adjusted_count = 0
    for i in eligible_indices:
        d = deltas_by_idx[i]
        if d == Decimal("0.00"):
            continue
        adjusted_count += 1
        it = updated[i]
        qty = int(it["quantity"])
        old_net = _dec2(it["net_total"])
        new_net = _dec2(old_net + d)
        unit_net = (new_net / Decimal(qty)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        horus_capa = _dec2(it.get("horus_cover_price") or 0)
        eff_capa = horus_capa if horus_capa > Decimal("0.00") else _dec2(unit_net)
        gross_unit_final = max(eff_capa, _dec2(unit_net))
        gross_total_final = _dec2(gross_unit_final * Decimal(qty))
        discount_total = max(Decimal("0.00"), gross_total_final - new_net)

        it["net_total"] = float(new_net)
        it["unit_net"] = float(unit_net)
        it["gross_unit"] = float(gross_unit_final)
        it["gross_total"] = float(gross_total_final)
        it["discount_total"] = float(discount_total)
        it["financial_adjustment_delta"] = float(d)

        # Atualiza alerta ABOVE_COVER_PRICE se necessário
        divs = [dv for dv in (it.get("divergences") or []) if dv.get("code") != "ABOVE_COVER_PRICE"]
        if horus_capa > Decimal("0.00") and unit_net > horus_capa + Decimal("0.01"):
            divs.append({
                "level": "WARNING",
                "code": "ABOVE_COVER_PRICE",
                "message": f"Unitário ajustado (R$ {float(unit_net):.2f}) acima da capa Horus (R$ {float(horus_capa):.2f}). O bruto será igualado ao líquido (desconto 0%).",
            })
        it["divergences"] = divs
        has_err = any(dv.get("level") == "ERROR" for dv in divs)
        has_warn = any(dv.get("level") == "WARNING" for dv in divs)
        it["status"] = "ERROR" if has_err else ("WARNING" if has_warn else "OK")

    final_total = sum((_dec2(updated[i]["net_total"]) for i in eligible_indices), Decimal("0.00"))
    return updated, {
        "original_total": float(original_total),
        "target_total": float(target_dec),
        "final_total": float(final_total),
        "delta": float(delta),
        "adjusted_items_count": adjusted_count,
        "exceeded_cover_price": exceeded_cover,
        "strategy": strat,
    }


@router.post("/reconcile-financial-target")
def reconcile_financial_target(
    payload: ReconcileFinancialTargetPayload,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Ajusta inteligentemente os itens válidos da Etapa 2 para que a soma líquida feche
    exatamente no Valor Financeiro Efetivado (relatório de cartões/PIX/dinheiro).
    """
    cid = _resolve_company_id(current_user, payload.company_id)
    _ensure_feature_enabled(db, current_user, cid)

    updated_items, meta = _apply_smart_financial_target(
        items=payload.items,
        target_amount=_dec2(payload.target_financial_amount),
        strategy=payload.strategy,
    )
    return {
        "items": updated_items,
        "adjustment": meta,
    }


# ── Planejamento / Divisão Inteligente de Cupons e Rateio ────────────────────

@router.post("/plan-coupons")
def plan_event_coupons(
    payload: PlanCouponsPayload,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Gera a prévia completa dos cupons a serem pré-salvos no Horus:
      - AUTO_CAP: menor número de cupons sem ultrapassar max_coupon_amount (padrão R$ 10.000)
      - FIXED_COUNT: divide exatamente em N cupons (ex: 3 vendas), balanceando os valores e respeitando o teto
      - INDIVIDUAL: 1 cupom por venda do PDV Cronuz ou planilha individual (quebrando só se alguma venda > teto)
    """
    cid = _resolve_company_id(current_user, payload.company_id)
    _ensure_feature_enabled(db, current_user, cid)

    cap = _dec2(payload.max_coupon_amount)
    base_date = _parse_date_flexible(payload.event_base_date, fallback=date.today()) or date.today()
    mode = str(payload.split_mode or "AUTO_CAP").upper()

    valid_items = [
        it for it in payload.items
        if it.get("cod_item") and int(it.get("quantity") or 0) > 0 and _dec2(it.get("net_total")) > Decimal("0.00")
    ]
    if not valid_items:
        raise HTTPException(status_code=400, detail="Nenhum item válido para gerar cupons.")

    planned_coupons: List[Dict[str, Any]] = []

    if mode == "INDIVIDUAL" and payload.individual_sales:
        item_by_row_id = {str(it.get("row_id")): it for it in valid_items}
        seq = 0
        for sale in payload.individual_sales:
            sale_dt = _parse_date_flexible(sale.get("sale_date"), fallback=base_date) or base_date
            s_items: List[Dict[str, Any]] = []
            if sale.get("item_row_ids"):
                for rid in sale["item_row_ids"]:
                    if str(rid) in item_by_row_id:
                        s_items.append(item_by_row_id[str(rid)])
            elif sale.get("items"):
                for si in sale["items"]:
                    rid = str(si.get("row_id") or "")
                    if rid in item_by_row_id:
                        s_items.append(item_by_row_id[rid])
            if not s_items:
                continue

            # Constrói pagamentos dessa venda individual
            sale_pay_entries: List[Dict[str, Any]] = []
            legs = sale.get("payment_legs") or []
            if not legs and sale.get("payment_method"):
                legs = [{
                    "canonical": str(sale.get("payment_method")).upper(),
                    "amount": sum(float(x["net_total"]) for x in s_items),
                    "installments": int(sale.get("installments") or 1),
                }]

            for leg in legs:
                canon = str(leg.get("canonical") or "OUTROS").upper()
                cod_f = payload.payment_method_map.get(canon) or payload.payment_method_map.get("OUTROS")
                if not cod_f and payload.payment_method_map:
                    cod_f = next(iter(payload.payment_method_map.values()))
                if not cod_f:
                    raise HTTPException(status_code=400, detail=f"Mapeie a forma de pagamento '{canon}' para um código do Horus.")
                inst = int(leg.get("installments") or 1)
                is_credit = canon in ("CREDITO", "TEF")
                sale_pay_entries.append({
                    "cod_forma": int(cod_f),
                    "nom_forma": payload.payment_method_names.get(int(cod_f), canon),
                    "canonical": canon,
                    "amount": float(leg.get("amount") or 0),
                    "installments": inst if is_credit else 1,
                    "first_due_days": payload.credit_first_due_days if is_credit else 0,
                    "interval_days": payload.credit_interval_days,
                    "base_date": sale_dt.isoformat(),
                })

            # Se a venda individual couber no teto, 1 cupom; senão fatia em sub-cupons
            sub_bins: List[List[Dict[str, Any]]] = []
            sub_totals: List[Decimal] = []
            for raw_it in s_items:
                for piece in _split_oversized_item(raw_it, cap):
                    p_net = _dec2(piece["net_total"])
                    placed = False
                    for b_i in range(len(sub_bins)):
                        if sub_totals[b_i] + p_net <= cap:
                            sub_bins[b_i].append(piece)
                            sub_totals[b_i] += p_net
                            placed = True
                            break
                    if not placed:
                        sub_bins.append([piece])
                        sub_totals.append(p_net)

            prorated_pays = _prorate_payments_across_coupons(sub_totals, sale_pay_entries, sale_dt)
            for b_i, b_items in enumerate(sub_bins):
                seq += 1
                horus_lines = []
                for it in b_items:
                    horus_lines.extend(_expand_item_lines_for_horus(it))
                subtotal_gross = sum((_dec2(Decimal(str(l["vlr_bruto_item"])) * l["quantity"]) for l in horus_lines), Decimal("0.00"))
                total_net = sum((_dec2(l["vlr_total_liquido"]) for l in horus_lines), Decimal("0.00"))
                planned_coupons.append({
                    "coupon_seq": seq,
                    "source_coupon_ref": f"{sale.get('coupon_ref') or seq}" + (f" ({b_i + 1}/{len(sub_bins)})" if len(sub_bins) > 1 else ""),
                    "source_pos_sale_id": sale.get("pos_sale_id"),
                    "sale_date": sale_dt.isoformat(),
                    "items": horus_lines,
                    "items_count": len(horus_lines),
                    "total_qty": sum(int(l["quantity"]) for l in horus_lines),
                    "subtotal_gross": float(subtotal_gross),
                    "total_discount": float(max(Decimal("0.00"), subtotal_gross - total_net)),
                    "total_net": float(total_net),
                    "payments": prorated_pays[b_i],
                    "payments_total": float(sum((_dec2(p["amount"]) for p in prorated_pays[b_i]), Decimal("0.00"))),
                })
    else:
        # Modo Consolidado: AUTO_CAP ou FIXED_COUNT
        # 1. Agrupa mesmo cod_item (opcionalmente preservando linhas já distintas) e fatia itens > cap
        pieces: List[Dict[str, Any]] = []
        for it in valid_items:
            pieces.extend(_split_oversized_item(it, cap))
        # Ordena do maior para o menor (First-Fit Decreasing)
        pieces.sort(key=lambda x: float(x["net_total"]), reverse=True)

        total_all = sum((_dec2(p["net_total"]) for p in pieces), Decimal("0.00"))
        min_needed = max(1, int(math.ceil(float(total_all) / float(cap))))

        bins: List[List[Dict[str, Any]]] = []
        bin_totals: List[Decimal] = []

        if mode == "FIXED_COUNT" and payload.requested_coupon_count and payload.requested_coupon_count >= 1:
            req_n = int(payload.requested_coupon_count)
            if req_n < min_needed:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"O total líquido (R$ {float(total_all):,.2f}) não cabe em {req_n} venda(s) "
                        f"respeitando o teto de R$ {float(cap):,.2f}. Mínimo necessário: {min_needed} venda(s)."
                    ),
                )
            bins = [[] for _ in range(req_n)]
            bin_totals = [Decimal("0.00") for _ in range(req_n)]
            for piece in pieces:
                p_net = _dec2(piece["net_total"])
                # Escolhe o bin com menor total que comporte o item dentro do teto
                candidates = [i for i in range(req_n) if bin_totals[i] + p_net <= cap]
                if candidates:
                    best_i = min(candidates, key=lambda i: bin_totals[i])
                    bins[best_i].append(piece)
                    bin_totals[best_i] += p_net
                else:
                    # Caso de empacotamento apertado: abre novo bin de segurança
                    bins.append([piece])
                    bin_totals.append(p_net)
            # Remove bins eventualmente vazios (caso haja menos itens que cupons pedidos)
            paired = [(b, t) for b, t in zip(bins, bin_totals) if b]
            bins = [x[0] for x in paired]
            bin_totals = [x[1] for x in paired]
        else:
            # AUTO_CAP (First-Fit Decreasing)
            for piece in pieces:
                p_net = _dec2(piece["net_total"])
                placed = False
                for i in range(len(bins)):
                    if bin_totals[i] + p_net <= cap:
                        bins[i].append(piece)
                        bin_totals[i] += p_net
                        placed = True
                        break
                if not placed:
                    bins.append([piece])
                    bin_totals.append(p_net)

        prorated_pays = _prorate_payments_across_coupons(bin_totals, payload.payments_summary, base_date)
        for idx, b_items in enumerate(bins):
            horus_lines = []
            for it in b_items:
                horus_lines.extend(_expand_item_lines_for_horus(it))
            subtotal_gross = sum((_dec2(Decimal(str(l["vlr_bruto_item"])) * l["quantity"]) for l in horus_lines), Decimal("0.00"))
            total_net = sum((_dec2(l["vlr_total_liquido"]) for l in horus_lines), Decimal("0.00"))
            planned_coupons.append({
                "coupon_seq": idx + 1,
                "source_coupon_ref": f"Lote {idx + 1}/{len(bins)}",
                "source_pos_sale_id": None,
                "sale_date": base_date.isoformat(),
                "items": horus_lines,
                "items_count": len(horus_lines),
                "total_qty": sum(int(l["quantity"]) for l in horus_lines),
                "subtotal_gross": float(subtotal_gross),
                "total_discount": float(max(Decimal("0.00"), subtotal_gross - total_net)),
                "total_net": float(total_net),
                "payments": prorated_pays[idx],
                "payments_total": float(sum((_dec2(p["amount"]) for p in prorated_pays[idx]), Decimal("0.00"))),
            })

    return {
        "coupons_count": len(planned_coupons),
        "total_net": float(sum((_dec2(c["total_net"]) for c in planned_coupons), Decimal("0.00"))),
        "total_payments": float(sum((_dec2(c["payments_total"]) for c in planned_coupons), Decimal("0.00"))),
        "coupons": planned_coupons,
    }


# ── Gravação Transacional Atômica no Horus (NF_SERIE / ITENS / LANCTOS) ─────

@router.post("/payment-mapping")
def save_payment_mapping_default(
    payload: SavePaymentMappingPayload,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Salva o De/Para padrão de formas de pagamento (Cronuz -> COD_FORMA Horus)
    e prazos de crédito para a empresa no PostgreSQL, reutilizado em todos os fechamentos.
    """
    cid = _resolve_company_id(current_user, payload.company_id)
    _ensure_feature_enabled(db, current_user, cid)

    clean_map = {
        str(k).upper().strip(): int(v)
        for k, v in (payload.payment_mapping or {}).items()
        if str(k).strip() and v is not None and int(v) > 0
    }
    rules = {
        "credit_first_due_days": int(payload.credit_first_due_days),
        "credit_interval_days": int(payload.credit_interval_days),
    }

    tpl = (
        db.query(HorusEventClosingTemplate)
        .filter(
            HorusEventClosingTemplate.company_id == cid,
            HorusEventClosingTemplate.mode == PAYMENT_DEPARA_TEMPLATE_MODE,
        )
        .first()
    )
    if not tpl:
        tpl = HorusEventClosingTemplate(
            company_id=cid,
            created_by_user_id=getattr(current_user, "id", None),
            name=PAYMENT_DEPARA_TEMPLATE_NAME,
            mode=PAYMENT_DEPARA_TEMPLATE_MODE,
            header_row=1,
            column_mapping={},
            payment_mapping=clean_map,
            rules_config=rules,
        )
        db.add(tpl)
    else:
        tpl.payment_mapping = clean_map
        tpl.rules_config = rules
        flag_modified(tpl, "payment_mapping")
        flag_modified(tpl, "rules_config")

    db.commit()
    return {
        "saved": True,
        "payment_mapping": clean_map,
        "credit_rules": rules,
    }


@router.post("/sync-coupons-status")
def sync_planned_coupons_status(
    payload: SyncCouponsStatusPayload,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Sincroniza em tempo real quais cupons planejados JÁ foram enviados/gravados no Horus:
      1. Verifica no PostgreSQL (horus_event_closing_coupon status='SENT' + lotes consolidados).
      2. Verifica AO VIVO na tabela NF_SERIE do Horus por COD_SERIE_ORIG ('CNF' + cupom original)
         e por COD_SERIE já registrados (ignorando cancelados STA_LANCTO='C').
    Garante que nenhum cupom já existente no Horus possa ser reenviado em duplicidade.
    """
    cid = _resolve_company_id(current_user, payload.company_id)
    _ensure_feature_enabled(db, current_user, cid)

    coupons_in = payload.coupons or []
    if not coupons_in:
        return {
            "synced_at": datetime.now(BRT_TZ).isoformat(),
            "horus_checked": True,
            "active_batch_id": None,
            "locked_count": 0,
            "coupons_status": {},
        }

    # 1. Coleta chaves candidatas de cada cupom planejado
    sale_ids: List[int] = []
    refs_set: set = set()
    cnf_by_seq: Dict[int, str] = {}
    all_cnf_candidates: set = set()

    for c in coupons_in:
        seq = int(c.get("coupon_seq") or 0)
        if seq <= 0:
            continue
        sid = int(c["source_pos_sale_id"]) if c.get("source_pos_sale_id") is not None else None
        ref = str(c.get("source_coupon_ref") or "").strip()
        if sid is not None:
            sale_ids.append(sid)
        if ref and not ref.lower().startswith("lote "):
            refs_set.add(ref)
            cnf = _build_cnf_cod_serie_orig(ref, sid, 0, seq)
            cnf_by_seq[seq] = cnf
            all_cnf_candidates.add(cnf)
        elif sid is not None:
            cnf = _build_cnf_cod_serie_orig(None, sid, 0, seq)
            cnf_by_seq[seq] = cnf
            all_cnf_candidates.add(cnf)

    # 2. Consulta PostgreSQL (cupons SENT + lotes consolidados fechados)
    pg_by_sale_id: Dict[int, HorusEventClosingCoupon] = {}
    pg_by_ref: Dict[str, HorusEventClosingCoupon] = {}
    pg_by_orig: Dict[str, HorusEventClosingCoupon] = {}
    pg_series_to_verify: set = set()
    active_batch_id: Optional[int] = None

    if sale_ids:
        rows_sid = (
            db.query(HorusEventClosingCoupon)
            .filter(
                HorusEventClosingCoupon.company_id == cid,
                HorusEventClosingCoupon.source_pos_sale_id.in_(sorted(set(sale_ids))),
                HorusEventClosingCoupon.status == "SENT",
            )
            .order_by(HorusEventClosingCoupon.id.desc())
            .all()
        )
        for cp in rows_sid:
            if cp.source_pos_sale_id is not None and int(cp.source_pos_sale_id) not in pg_by_sale_id:
                pg_by_sale_id[int(cp.source_pos_sale_id)] = cp
                if cp.horus_cod_serie is not None:
                    pg_series_to_verify.add(int(cp.horus_cod_serie))
                if active_batch_id is None:
                    active_batch_id = int(cp.batch_id)

    if refs_set or all_cnf_candidates:
        q = db.query(HorusEventClosingCoupon).filter(
            HorusEventClosingCoupon.company_id == cid,
            HorusEventClosingCoupon.status == "SENT",
        )
        conds = []
        if refs_set:
            conds.append(HorusEventClosingCoupon.source_coupon_ref.in_(sorted(refs_set)))
        if all_cnf_candidates:
            conds.append(HorusEventClosingCoupon.horus_cod_serie_orig.in_(sorted(all_cnf_candidates)))
        if conds:
            from sqlalchemy import or_
            rows_ref = q.filter(or_(*conds)).order_by(HorusEventClosingCoupon.id.desc()).all()
            for cp in rows_ref:
                if cp.source_coupon_ref and cp.source_coupon_ref not in pg_by_ref:
                    pg_by_ref[cp.source_coupon_ref] = cp
                if cp.horus_cod_serie_orig and cp.horus_cod_serie_orig not in pg_by_orig:
                    pg_by_orig[cp.horus_cod_serie_orig] = cp
                if cp.horus_cod_serie is not None:
                    pg_series_to_verify.add(int(cp.horus_cod_serie))
                if active_batch_id is None:
                    active_batch_id = int(cp.batch_id)

    closed_map = _get_closed_pos_sale_map(db, cid) if sale_ids else {}

    # 3. Consulta AO VIVO no Horus SQL Server (NF_SERIE) por COD_SERIE_ORIG ('CNF...') e COD_SERIE
    horus_by_orig: Dict[str, Dict[str, Any]] = {}
    horus_by_serie: Dict[int, Dict[str, Any]] = {}
    horus_checked = False

    if all_cnf_candidates or pg_series_to_verify:
        try:
            client = HorusSQLClient(db, cid)
            if all_cnf_candidates:
                xml_origs = _build_xml_values_payload(sorted(all_cnf_candidates))
                emp_filter = ""
                params_orig: List[Any] = [xml_origs]
                if payload.cod_empresa and payload.cod_filial:
                    emp_filter = "AND s.COD_EMPRESA = %s AND s.COD_FILIAL = %s"
                    params_orig.extend([int(payload.cod_empresa), int(payload.cod_filial)])
                rows_h = client.query(
                    f"""
                    WITH wanted AS (
                        SELECT DISTINCT T.c.value('.', 'VARCHAR(40)') AS orig
                        FROM (SELECT CAST(%s AS XML) AS x) src
                        CROSS APPLY src.x.nodes('/r/i') AS T(c)
                    )
                    SELECT s.COD_SERIE, s.NF_SERIE, s.COD_SERIE_ORIG, s.TPO_SERIE, s.STA_LANCTO, s.NRO_COO
                    FROM NF_SERIE s WITH (NOLOCK)
                    INNER JOIN wanted w ON s.COD_SERIE_ORIG = w.orig
                    WHERE ISNULL(s.STA_LANCTO, 'N') != 'C'
                      {emp_filter}
                    ORDER BY s.COD_SERIE DESC
                    """,
                    tuple(params_orig),
                    max_rows=2000,
                )
                for r in rows_h:
                    orig_k = str(r.get("COD_SERIE_ORIG") or "").strip()
                    if orig_k and orig_k not in horus_by_orig:
                        horus_by_orig[orig_k] = {
                            "horus_cod_serie": int(r["COD_SERIE"]),
                            "horus_nf_serie_label": (r.get("NF_SERIE") or "").strip(),
                            "tpo_serie": (r.get("TPO_SERIE") or "").strip(),
                            "sta_lancto": (r.get("STA_LANCTO") or "").strip(),
                            "nro_coo": r.get("NRO_COO"),
                        }

            if pg_series_to_verify:
                sorted_series = sorted({int(x) for x in pg_series_to_verify})
                for i in range(0, len(sorted_series), 500):
                    ch = sorted_series[i : i + 500]
                    in_s = ",".join(str(x) for x in ch)
                    rows_hs = client.query(
                        f"""
                        SELECT s.COD_SERIE, s.NF_SERIE, s.TPO_SERIE, s.STA_LANCTO, s.NRO_COO
                        FROM NF_SERIE s WITH (NOLOCK)
                        WHERE s.COD_SERIE IN ({in_s})
                        """,
                        max_rows=2000,
                    )
                    for r in rows_hs:
                        horus_by_serie[int(r["COD_SERIE"])] = {
                            "horus_cod_serie": int(r["COD_SERIE"]),
                            "horus_nf_serie_label": (r.get("NF_SERIE") or "").strip(),
                            "tpo_serie": (r.get("TPO_SERIE") or "").strip(),
                            "sta_lancto": (r.get("STA_LANCTO") or "").strip(),
                            "nro_coo": r.get("NRO_COO"),
                        }
            horus_checked = True
        except Exception as e:
            log.warning("[EventClosing] Falha na consulta ao vivo sync-coupons-status company=%s: %s", cid, e)

    # 4. Consolida trava por coupon_seq
    coupons_status: Dict[str, Dict[str, Any]] = {}
    for c in coupons_in:
        seq = int(c.get("coupon_seq") or 0)
        if seq <= 0:
            continue
        sid = int(c["source_pos_sale_id"]) if c.get("source_pos_sale_id") is not None else None
        ref = str(c.get("source_coupon_ref") or "").strip()
        cnf = cnf_by_seq.get(seq)

        # Prioridade 1: Existe AO VIVO no Horus por COD_SERIE_ORIG ('CNF...')
        live_hit = horus_by_orig.get(cnf) if cnf else None
        pg_cp = (
            (pg_by_sale_id.get(sid) if sid is not None else None)
            or (pg_by_ref.get(ref) if ref else None)
            or (pg_by_orig.get(cnf) if cnf else None)
        )
        closed_hit = closed_map.get(sid) if sid is not None else None

        if live_hit:
            coupons_status[str(seq)] = {
                "status": "SENT",
                "horus_cod_serie": live_hit["horus_cod_serie"],
                "horus_nf_serie_label": live_hit["horus_nf_serie_label"] or (pg_cp.horus_nf_serie_label if pg_cp else None),
                "nro_coo": live_hit.get("nro_coo"),
                "tpo_serie": live_hit.get("tpo_serie"),
                "sta_lancto": live_hit.get("sta_lancto"),
                "batch_id": int(pg_cp.batch_id) if pg_cp else active_batch_id,
                "source": "HORUS_LIVE",
            }
        elif pg_cp:
            hs = horus_by_serie.get(int(pg_cp.horus_cod_serie)) if pg_cp.horus_cod_serie is not None else None
            # Se o Horus respondeu e esse COD_SERIE foi cancelado ('C'), ainda mantemos registro mas informamos
            if hs and hs.get("sta_lancto") == "C":
                continue
            coupons_status[str(seq)] = {
                "status": "SENT",
                "horus_cod_serie": int(pg_cp.horus_cod_serie) if pg_cp.horus_cod_serie is not None else None,
                "horus_nf_serie_label": (hs.get("horus_nf_serie_label") if hs else None) or pg_cp.horus_nf_serie_label,
                "nro_coo": hs.get("nro_coo") if hs else None,
                "tpo_serie": hs.get("tpo_serie") if hs else None,
                "sta_lancto": hs.get("sta_lancto") if hs else None,
                "batch_id": int(pg_cp.batch_id),
                "source": "HORUS_LIVE" if hs else "CRONUZ_DB",
            }
        elif closed_hit:
            coupons_status[str(seq)] = {
                "status": "SENT",
                "horus_cod_serie": closed_hit.get("horus_cod_serie"),
                "horus_nf_serie_label": f"Lote #{closed_hit['batch_id']}",
                "nro_coo": None,
                "tpo_serie": None,
                "sta_lancto": None,
                "batch_id": int(closed_hit["batch_id"]),
                "source": "CRONUZ_DB",
            }

    return {
        "synced_at": datetime.now(BRT_TZ).isoformat(),
        "horus_checked": horus_checked,
        "active_batch_id": active_batch_id,
        "locked_count": len(coupons_status),
        "coupons_status": coupons_status,
    }


def _resolve_horus_dispatch_mode(source_type: str, requested_mode: Optional[str]) -> str:
    """
    Define a dinâmica de envio para NF_SERIE no Horus:
      - ENVIO_CAIXA_CNF: RESPONSAVEL = 'ENVIO_CAIXA' e COD_SERIE_ORIG = 'CNF...' (padrão automático para PDV B2B)
      - DIRECT_PDV:      RESPONSAVEL = usuário e COD_SERIE_ORIG = 'CRZEVT...'   (padrão automático para Planilhas)
    """
    req = str(requested_mode or "AUTO").strip().upper()
    if req in ("DIRECT_PDV", "ENVIO_CAIXA_CNF"):
        return req
    if str(source_type or "").strip().upper() == "CRONUZ_POS":
        return "ENVIO_CAIXA_CNF"
    return "DIRECT_PDV"


def _build_direct_cod_serie_orig(
    source_coupon_ref: Optional[str],
    batch_id: int,
    seq: int,
) -> str:
    """Identificador de rastreio para pré-venda direta no PDV (ex: CRZEVT7-1, igual Lotes #2/#4)."""
    raw_ref = str(source_coupon_ref or "").strip()
    if raw_ref and not raw_ref.lower().startswith("lote "):
        cleaned = re.sub(r"\s+", "", raw_ref)
        if cleaned:
            return f"CRZ{cleaned}"[:40]
    return f"CRZEVT{batch_id}-{seq}"[:40]


def _build_cnf_cod_serie_orig(
    source_coupon_ref: Optional[str],
    source_pos_sale_id: Optional[int],
    batch_id: int,
    seq: int,
) -> str:
    """
    Monta o campo NF_SERIE.COD_SERIE_ORIG seguindo a dinâmica nativa do Horus:
      SUBSTRING(COD_SERIE_ORIG, 1, 3) = 'CNF' -> 'CNF' + número do cupom original.
    """
    raw_ref = str(source_coupon_ref or "").strip()
    if raw_ref and not raw_ref.lower().startswith("lote "):
        # Remove espaços extras e evita duplicar o prefixo CNF caso já venha preenchido
        cleaned = re.sub(r"\s+", "", raw_ref)
        if cleaned.upper().startswith("CNF"):
            cleaned = cleaned[3:]
        if cleaned:
            return f"CNF{cleaned}"[:40]
    if source_pos_sale_id is not None:
        return f"CNF{int(source_pos_sale_id)}"[:40]
    return f"CNF{batch_id:04d}-{seq}"[:40]


def _fetch_ibpt_default_for_branch(client: HorusSQLClient, cod_empresa: int, cod_filial: int) -> Tuple[float, float]:
    """Busca alíquotas IBPT padrão de livros (NCM 4901*) para a UF da filial no Horus."""
    try:
        uf_rows = client.query(
            """
            SELECT TOP 1 u.SIGLA_UF
            FROM FILIAL_GERAL f
            LEFT JOIN TABELA_UF u ON u.COD_UF = f.COD_UF
            WHERE f.COD_EMPRESA = %s AND f.COD_FILIAL = %s
            """,
            (cod_empresa, cod_filial),
            max_rows=1,
        )
        sigla_uf = (uf_rows[0].get("SIGLA_UF") or "SP").strip().upper() if uf_rows else "SP"
        ibpt_rows = client.query(
            """
            SELECT TOP 1 ALIQ_NACIONAL, ALIQ_ESTADUAL
            FROM IBPTAX
            WHERE UF = %s AND NCM LIKE '4901%%'
            """,
            (sigla_uf,),
            max_rows=1,
        )
        if ibpt_rows:
            return (
                float(ibpt_rows[0].get("ALIQ_NACIONAL") or 13.45),
                float(ibpt_rows[0].get("ALIQ_ESTADUAL") or 18.0),
            )
    except Exception as e:
        log.debug("[EventClosing] Fallback IBPTAX: %s", e)
    return (13.45, 18.0)


@router.post("/commit")
def commit_event_closing_to_horus(
    payload: CommitClosingPayload,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Pré-salva os cupons do evento diretamente no Horus SQL Server:
      - NF_SERIE (TPO_SERIE = 'PDVNOV', STA_LANCTO = 'N', NF_SERIE = 'EVENTO: XXXX-Y')
      - NF_SERIE_ITENS (com 4 casas decimais + IBPTAX + COD_NATUREZA)
      - NF_SERIE_LANCTOS (formas de pagamento + parcelas + DAT_VENCIMENTO baseada na data da venda)

    Cada cupom é gravado dentro de transação dedicada com UPDLOCK/HOLDLOCK para COD_SERIE.
    Registra lote e cupons de auditoria no PostgreSQL do Cronuz.
    """
    cid = _resolve_company_id(current_user, payload.company_id)
    _ensure_feature_enabled(db, current_user, cid)

    if not payload.coupons:
        raise HTTPException(status_code=400, detail="Nenhum cupom para gravar no Horus.")

    cap = _dec2(payload.max_coupon_amount)
    # Pré-validações rígidas de integridade financeira e teto
    pos_sale_ids_to_check = []
    for c in payload.coupons:
        c_net = _dec2(c.get("total_net"))
        if c_net <= Decimal("0.00"):
            raise HTTPException(status_code=400, detail=f"Cupom #{c.get('coupon_seq')} possui valor líquido zerado.")
        if c_net > cap:
            raise HTTPException(
                status_code=400,
                detail=f"Cupom #{c.get('coupon_seq')} (R$ {float(c_net):,.2f}) ultrapassa o teto permitido de R$ {float(cap):,.2f}.",
            )
        pays = c.get("payments") or []
        p_sum = sum((_dec2(p.get("amount")) for p in pays), Decimal("0.00"))
        if abs(p_sum - c_net) > Decimal("0.01"):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Divergência financeira no Cupom #{c.get('coupon_seq')}: "
                    f"Itens = R$ {float(c_net):,.2f} vs Pagamentos = R$ {float(p_sum):,.2f}. Ajuste antes de enviar."
                ),
            )
        if not (c.get("items") or []):
            raise HTTPException(status_code=400, detail=f"Cupom #{c.get('coupon_seq')} está sem itens.")
        if c.get("source_pos_sale_id"):
            pos_sale_ids_to_check.append(int(c["source_pos_sale_id"]))

    # Anti-duplicidade de vendas do PDV Cronuz (cobre tanto Cupom a Cupom quanto Valor Total Consolidado)
    all_pos_sale_ids = sorted(
        set(pos_sale_ids_to_check)
        | {int(x) for x in (payload.source_pos_sale_ids or []) if x is not None}
    )
    closed_map = _get_closed_pos_sale_map(db, cid) if (all_pos_sale_ids and not payload.allow_duplicate_pos_sales) else {}
    if all_pos_sale_ids and not payload.allow_duplicate_pos_sales and not payload.skip_already_sent:
        already = [sid for sid in all_pos_sale_ids if sid in closed_map]
        if already:
            first_sid = already[0]
            info = closed_map[first_sid]
            raise HTTPException(
                status_code=409,
                detail=(
                    f"{len(already)} venda(s) do PDV B2B já foram fechadas anteriormente "
                    f"(ex: Venda #{first_sid} no Lote #{info['batch_id']}"
                    + (f", COD_SERIE {info['horus_cod_serie']}" if info.get("horus_cod_serie") else "")
                    + ")."
                ),
            )

    # Reutiliza lote existente (envio incremental: homologação 1 cupom -> selecionados) ou cria novo lote
    batch: Optional[HorusEventClosingBatch] = None
    if payload.existing_batch_id:
        batch = (
            db.query(HorusEventClosingBatch)
            .filter(
                HorusEventClosingBatch.id == int(payload.existing_batch_id),
                HorusEventClosingBatch.company_id == cid,
            )
            .first()
        )
        if not batch:
            raise HTTPException(status_code=404, detail="Lote incremental informado não foi encontrado.")
    else:
        total_qty = sum(int(c.get("total_qty") or 0) for c in payload.coupons)
        total_gross = sum((_dec2(c.get("subtotal_gross")) for c in payload.coupons), Decimal("0.00"))
        total_disc = sum((_dec2(c.get("total_discount")) for c in payload.coupons), Decimal("0.00"))
        total_net = sum((_dec2(c.get("total_net")) for c in payload.coupons), Decimal("0.00"))

        batch = HorusEventClosingBatch(
            company_id=cid,
            user_id=getattr(current_user, "id", None),
            pos_session_id=payload.pos_session_id,
            template_id=payload.template_id,
            title=payload.title.strip(),
            source_type=payload.source_type,
            source_reference=payload.source_reference,
            event_base_date=_parse_date_flexible(payload.event_base_date),
            cod_empresa=payload.cod_empresa,
            cod_filial=payload.cod_filial,
            cod_pdve=payload.cod_pdve,
            nom_pdve=payload.nom_pdve,
            cod_pdv=payload.cod_pdv,
            nf_serieparam=payload.nf_serieparam,
            cod_local=payload.cod_local,
            nro_caixa=payload.nro_caixa,
            tpo_nf=payload.tpo_nf or "NFCe",
            cod_cli=payload.cod_cli,
            nom_cli=payload.nom_cli,
            max_coupon_amount=cap,
            split_mode=payload.split_mode,
            requested_coupon_count=payload.requested_coupon_count,
            total_items_qty=total_qty,
            total_gross_amount=total_gross,
            total_discount_amount=total_disc,
            total_net_amount=total_net,
            coupons_count=len(payload.coupons),
            status="PROCESSING",
            summary_json={
                "is_test_coupon": payload.is_test_coupon,
                "financial_adjustment": payload.financial_adjustment_meta,
                "closed_pos_sale_ids": [],
            },
        )
        db.add(batch)
        db.commit()
        db.refresh(batch)

    client = HorusSQLClient(db, cid)
    # Reconsulta ao vivo a NF_SERIEPARAM vigente do COD_PDV no Horus para impedir gravação
    # com série fiscal desatualizada caso o PDV tenha sido reconfigurado com a tela aberta.
    effective_nf_serieparam = int(payload.nf_serieparam)
    try:
        live_pdv_rows = client.query(
            """
            SELECT TOP 1 NF_SERIEPARAM
            FROM NF_SERIEPARAM_PDV WITH (NOLOCK)
            WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_PDV = %s
            """,
            (int(payload.cod_empresa), int(payload.cod_filial), int(payload.cod_pdv)),
            max_rows=1,
        )
        if live_pdv_rows and live_pdv_rows[0].get("NF_SERIEPARAM") is not None:
            live_sp = int(live_pdv_rows[0]["NF_SERIEPARAM"])
            if live_sp != effective_nf_serieparam:
                log.info(
                    "[EventClosing] NF_SERIEPARAM atualizada ao vivo para COD_PDV=%s: %s -> %s",
                    payload.cod_pdv,
                    effective_nf_serieparam,
                    live_sp,
                )
                effective_nf_serieparam = live_sp
                batch.nf_serieparam = live_sp
                db.commit()
    except Exception as sp_err:
        log.warning("[EventClosing] Falha ao revalidar NF_SERIEPARAM ao vivo: %s", sp_err)

    aliq_nac, aliq_uf = _fetch_ibpt_default_for_branch(client, payload.cod_empresa, payload.cod_filial)
    usu_tag = _horus_user_tag(current_user)
    cod_natureza = (payload.cod_natureza or "5.102").strip()[:10]
    dispatch_mode = _resolve_horus_dispatch_mode(payload.source_type, payload.horus_dispatch_mode)
    responsavel_val = "ENVIO_CAIXA" if dispatch_mode == "ENVIO_CAIXA_CNF" else usu_tag

    conn = client.create_dedicated_connection(autocommit=False, timeout=180)
    results_out: List[Dict[str, Any]] = []
    sent_ok = 0
    sent_err = 0
    skipped_dup = 0
    newly_closed_sale_ids: List[int] = []

    try:
        for idx, c in enumerate(payload.coupons, start=1):
            seq = int(c.get("coupon_seq") or idx)
            c_sale_id = int(c["source_pos_sale_id"]) if c.get("source_pos_sale_id") is not None else None

            # Dupla trava anti-duplicidade por cupom antes de abrir INSERT no Horus
            if c_sale_id is not None and not payload.allow_duplicate_pos_sales:
                existing_cp = (
                    db.query(HorusEventClosingCoupon)
                    .filter(
                        HorusEventClosingCoupon.company_id == cid,
                        HorusEventClosingCoupon.source_pos_sale_id == c_sale_id,
                        HorusEventClosingCoupon.status == "SENT",
                    )
                    .first()
                )
                dup_info = closed_map.get(c_sale_id)
                if existing_cp or dup_info:
                    existing_serie = existing_cp.horus_cod_serie if existing_cp else (dup_info.get("horus_cod_serie") if dup_info else None)
                    skipped_dup += 1
                    results_out.append({
                        "coupon_seq": seq,
                        "source_pos_sale_id": c_sale_id,
                        "horus_cod_serie": existing_serie,
                        "horus_nf_serie_label": existing_cp.horus_nf_serie_label if existing_cp else None,
                        "source_coupon_ref": c.get("source_coupon_ref"),
                        "total_net": float(_dec2(c.get("total_net"))),
                        "items_count": len(c.get("items") or []),
                        "payments_count": len(c.get("payments") or []),
                        "status": "SKIPPED_DUPLICATE",
                        "error_message": f"Já enviado anteriormente (COD_SERIE {existing_serie or 'consolidado'}) — pulado para evitar duplicidade.",
                    })
                    continue

            label_prefix = "TESTE" if payload.is_test_coupon else "EVENTO"
            # Limite varchar(20) em NF_SERIE.NF_SERIE
            nf_serie_label = f"{label_prefix}:{batch.id:04d}-{seq}"[:20]
            # Regra automática por origem:
            #   - PDV B2B (ENVIO_CAIXA_CNF): RESPONSAVEL='ENVIO_CAIXA', SUBSTRING(COD_SERIE_ORIG,1,3)='CNF'
            #   - Planilhas (DIRECT_PDV):    RESPONSAVEL=usu_tag,       COD_SERIE_ORIG='CRZEVT...'
            if dispatch_mode == "ENVIO_CAIXA_CNF":
                cod_serie_orig = _build_cnf_cod_serie_orig(
                    c.get("source_coupon_ref"),
                    c_sale_id,
                    batch.id,
                    seq,
                )
            else:
                cod_serie_orig = _build_direct_cod_serie_orig(
                    c.get("source_coupon_ref"),
                    batch.id,
                    seq,
                )

            # Trava adicional no PostgreSQL por COD_SERIE_ORIG ('CNF...') para planilhas individuais / reenvios
            if not payload.allow_duplicate_pos_sales and c.get("source_coupon_ref") and not str(c.get("source_coupon_ref")).lower().startswith("lote "):
                existing_orig = (
                    db.query(HorusEventClosingCoupon)
                    .filter(
                        HorusEventClosingCoupon.company_id == cid,
                        HorusEventClosingCoupon.horus_cod_serie_orig == cod_serie_orig,
                        HorusEventClosingCoupon.status == "SENT",
                    )
                    .first()
                )
                if existing_orig:
                    skipped_dup += 1
                    results_out.append({
                        "coupon_seq": seq,
                        "source_pos_sale_id": c_sale_id,
                        "horus_cod_serie": existing_orig.horus_cod_serie,
                        "horus_nf_serie_label": existing_orig.horus_nf_serie_label,
                        "source_coupon_ref": c.get("source_coupon_ref"),
                        "total_net": float(_dec2(c.get("total_net"))),
                        "items_count": len(c.get("items") or []),
                        "payments_count": len(c.get("payments") or []),
                        "status": "SKIPPED_DUPLICATE",
                        "error_message": f"Cupom {cod_serie_orig} já enviado anteriormente (COD_SERIE {existing_orig.horus_cod_serie}) — bloqueado contra duplicidade.",
                    })
                    continue

            c_items = c.get("items") or []
            c_pays = c.get("payments") or []

            c_subtotal = _dec2(c.get("subtotal_gross"))
            c_total_net = _dec2(c.get("total_net"))
            c_total_disc = max(Decimal("0.00"), c_subtotal - c_total_net)
            c_vlr_imp_nac = _dec2(c_total_net * Decimal(str(aliq_nac)) / Decimal("100"))
            c_vlr_imp_uf = _dec2(c_total_net * Decimal(str(aliq_uf)) / Decimal("100"))

            horus_cod_serie: Optional[int] = None
            err_msg: Optional[str] = None
            already_in_horus_row: Optional[Dict[str, Any]] = None
            try:
                with conn.cursor() as cur:
                    # 0. Trava AO VIVO no Horus: se já existe NF_SERIE ativa para este COD_SERIE_ORIG ('CNF...'), NUNCA duplica!
                    if not payload.allow_duplicate_pos_sales and (
                        c_sale_id is not None
                        or (c.get("source_coupon_ref") and not str(c.get("source_coupon_ref")).lower().startswith("lote "))
                    ):
                        cur.execute(
                            """
                            SELECT TOP 1 COD_SERIE, NF_SERIE, TPO_SERIE, STA_LANCTO, NRO_COO
                            FROM NF_SERIE WITH (UPDLOCK, HOLDLOCK)
                            WHERE COD_EMPRESA = %s AND COD_FILIAL = %s
                              AND COD_SERIE_ORIG = %s
                              AND ISNULL(STA_LANCTO, 'N') != 'C'
                            ORDER BY COD_SERIE DESC
                            """,
                            (payload.cod_empresa, payload.cod_filial, cod_serie_orig),
                        )
                        already_in_horus_row = cur.fetchone()

                    if already_in_horus_row:
                        conn.rollback()
                        existing_h_serie = int(already_in_horus_row["COD_SERIE"])
                        existing_h_label = (already_in_horus_row.get("NF_SERIE") or "").strip() or nf_serie_label
                        skipped_dup += 1
                        # Sincroniza o registro no PostgreSQL para que o Cronuz também guarde esse COD_SERIE
                        sync_cp = HorusEventClosingCoupon(
                            batch_id=batch.id,
                            company_id=cid,
                            source_pos_sale_id=c_sale_id,
                            coupon_seq=seq,
                            horus_cod_serie=existing_h_serie,
                            horus_nf_serie_label=existing_h_label,
                            horus_cod_serie_orig=cod_serie_orig,
                            source_coupon_ref=c.get("source_coupon_ref"),
                            sale_date=_parse_date_flexible(c.get("sale_date")),
                            items_count=len(c_items),
                            total_qty=int(c.get("total_qty") or sum(int(i["quantity"]) for i in c_items)),
                            subtotal_gross=c_subtotal,
                            total_discount=c_total_disc,
                            total_net=c_total_net,
                            payments_json=c_pays,
                            items_json=c_items,
                            status="SENT",
                            error_message=f"Sincronizado automaticamente: já existia no Horus (COD_SERIE {existing_h_serie}).",
                        )
                        db.add(sync_cp)
                        db.commit()
                        if c_sale_id is not None:
                            newly_closed_sale_ids.append(c_sale_id)
                        results_out.append({
                            "coupon_seq": seq,
                            "source_pos_sale_id": c_sale_id,
                            "horus_cod_serie": existing_h_serie,
                            "horus_nf_serie_label": existing_h_label,
                            "source_coupon_ref": c.get("source_coupon_ref"),
                            "total_net": float(c_total_net),
                            "items_count": len(c_items),
                            "payments_count": len(c_pays),
                            "status": "SKIPPED_DUPLICATE",
                            "error_message": f"Já existe no Horus (COD_SERIE {existing_h_serie}) — bloqueado contra duplicidade e sincronizado no PDV B2B.",
                        })
                        continue

                    # 1. Próximo COD_SERIE global com lock de concorrência
                    cur.execute("SELECT ISNULL(MAX(COD_SERIE), 0) + 1 AS NEXT_SERIE FROM NF_SERIE WITH (UPDLOCK, HOLDLOCK)")
                    next_row = cur.fetchone()
                    horus_cod_serie = int(next_row["NEXT_SERIE"])

                    # 2. Cabeçalho NF_SERIE (TPO_SERIE='PDVNOV', RESPONSAVEL dinâmico conforme origem, STA_LANCTO='N')
                    cur.execute(
                        """
                        INSERT INTO NF_SERIE (
                            COD_EMPRESA, COD_FILIAL, COD_SERIE, NF_SERIE, NF_SERIEPARAM,
                            COD_CLI, COD_LOCAL, DAT_EMISSAO, DAT_LANCTO, STA_LANCTO,
                            DAT_ULT_ATL, NOM_USU, TPO_SERIE, RESPONSAVEL, NF_INTEGRA,
                            NRO_CAIXA, TPO_NF, VLR_TOTAL_LIQUIDO, TPO_DESCONTO,
                            VLR_IMPOSTO, COD_SERIE_ORIG, SUBTOTAL, DESCONTO,
                            COD_PDV, VLR_IMP_UF, VLR_FRETE
                        ) VALUES (
                            %s, %s, %s, %s, %s,
                            %s, %s, GETDATE(), GETDATE(), 'N',
                            GETDATE(), %s, 'PDVNOV', %s, 'N',
                            %s, %s, %s, 'I',
                            %s, %s, %s, 0,
                            %s, %s, 0
                        )
                        """,
                        (
                            payload.cod_empresa,
                            payload.cod_filial,
                            horus_cod_serie,
                            nf_serie_label,
                            effective_nf_serieparam,
                            payload.cod_cli,
                            payload.cod_local,
                            usu_tag,
                            responsavel_val,
                            payload.nro_caixa,
                            (payload.tpo_nf or "NFCe")[:6],
                            float(c_total_net),
                            float(c_vlr_imp_nac),
                            cod_serie_orig,
                            float(c_subtotal),
                            payload.cod_pdv,
                            float(c_vlr_imp_uf),
                        ),
                    )

                    # 3. Itens em NF_SERIE_ITENS em blocos de 25 linhas por INSERT (reduz ~20x round-trips WAN)
                    ITEM_BATCH = 25
                    for b_start in range(0, len(c_items), ITEM_BATCH):
                        batch_items = c_items[b_start : b_start + ITEM_BATCH]
                        val_clauses: List[str] = []
                        batch_params: List[Any] = []
                        for offset_idx, it in enumerate(batch_items):
                            item_idx = b_start + offset_idx + 1
                            it_tot_liq = _dec2(it["vlr_total_liquido"])
                            it_imp_nac = _dec2(it_tot_liq * Decimal(str(aliq_nac)) / Decimal("100"))
                            it_imp_uf = _dec2(it_tot_liq * Decimal(str(aliq_uf)) / Decimal("100"))
                            val_clauses.append(
                                "(%s, %s, %s, %s, %s, %s, %s, %s, GETDATE(), %s, 'A', %s, %s, %s, %s, %s, %s, %s, 0)"
                            )
                            batch_params.extend([
                                payload.cod_empresa,
                                payload.cod_filial,
                                horus_cod_serie,
                                int(it["cod_item"]),
                                int(it["quantity"]),
                                float(_dec4(it["vlr_bruto_item"])),
                                float(_dec4(it["vlr_desconto_item"])),
                                float(_dec4(it["vlr_liquido_item"])),
                                usu_tag,
                                item_idx,
                                float(it_tot_liq),
                                aliq_nac,
                                float(it_imp_nac),
                                aliq_uf,
                                float(it_imp_uf),
                                cod_natureza,
                            ])
                        cur.execute(
                            f"""
                            INSERT INTO NF_SERIE_ITENS (
                                COD_EMPRESA, COD_FILIAL, COD_SERIE, COD_ITEM,
                                QTD_ITENS, VLR_BRUTO_ITEM, VLR_DESCONTO_ITEM, VLR_LIQUIDO_ITEM,
                                DAT_ULT_ATL, NOM_USU, STA_ITEM_SERIE, NUM_ITEM_IMP,
                                VLR_TOTAL_LIQUIDO, ALIQ_IMPOSTO, VLR_IMPOSTO,
                                ALIQ_IMP_UF, VLR_IMP_UF, COD_NATUREZA, ALIQ_ICMS
                            ) VALUES {", ".join(val_clauses)}
                            """,
                            tuple(batch_params),
                        )

                    # 4. Pagamentos / Parcelas em NF_SERIE_LANCTOS em bloco
                    valid_pays: List[Tuple[int, Dict[str, Any], Decimal]] = []
                    for pay_idx, p in enumerate(c_pays, start=1):
                        p_amt = _dec2(p.get("amount"))
                        if p_amt <= Decimal("0.00"):
                            continue
                        valid_pays.append((pay_idx, p, p_amt))
                    PAY_BATCH = 25
                    for p_start in range(0, len(valid_pays), PAY_BATCH):
                        batch_pays = valid_pays[p_start : p_start + PAY_BATCH]
                        p_clauses: List[str] = []
                        p_params: List[Any] = []
                        for pay_idx, p, p_amt in batch_pays:
                            due_dt = _parse_date_flexible(p.get("due_date"), fallback=date.today()) or date.today()
                            p_clauses.append("(%s, %s, %s, %s, %s, %s, %s, GETDATE(), %s)")
                            p_params.extend([
                                payload.cod_empresa,
                                payload.cod_filial,
                                horus_cod_serie,
                                pay_idx,
                                int(p["cod_forma"]),
                                datetime(due_dt.year, due_dt.month, due_dt.day, 0, 0, 0),
                                float(p_amt),
                                usu_tag,
                            ])
                        cur.execute(
                            f"""
                            INSERT INTO NF_SERIE_LANCTOS (
                                COD_EMPRESA, COD_FILIAL, COD_SERIE, NUM_LANCTO,
                                COD_FORMA, DAT_VENCIMENTO, VLR_LANCTO,
                                DAT_ULT_ATL, NOM_USU
                            ) VALUES {", ".join(p_clauses)}
                            """,
                            tuple(p_params),
                        )

                conn.commit()
                sent_ok += 1
                if c_sale_id is not None:
                    newly_closed_sale_ids.append(c_sale_id)
            except Exception as ex:
                try:
                    conn.rollback()
                except Exception:
                    pass
                err_msg = str(ex)
                sent_err += 1
                horus_cod_serie = None
                log.exception("[EventClosing] Falha ao gravar cupom seq=%s batch=%s: %s", seq, batch.id, ex)

            coupon_rec = HorusEventClosingCoupon(
                batch_id=batch.id,
                company_id=cid,
                source_pos_sale_id=c.get("source_pos_sale_id"),
                coupon_seq=seq,
                horus_cod_serie=horus_cod_serie,
                horus_nf_serie_label=nf_serie_label,
                horus_cod_serie_orig=cod_serie_orig,
                source_coupon_ref=c.get("source_coupon_ref"),
                sale_date=_parse_date_flexible(c.get("sale_date")),
                items_count=len(c_items),
                total_qty=int(c.get("total_qty") or sum(int(i["quantity"]) for i in c_items)),
                subtotal_gross=c_subtotal,
                total_discount=c_total_disc,
                total_net=c_total_net,
                payments_json=c_pays,
                items_json=c_items,
                status="SENT" if not err_msg else "FAILED",
                error_message=err_msg,
            )
            db.add(coupon_rec)
            db.commit()

            results_out.append({
                "coupon_seq": seq,
                "source_pos_sale_id": c_sale_id,
                "horus_cod_serie": horus_cod_serie,
                "horus_nf_serie_label": nf_serie_label,
                "source_coupon_ref": c.get("source_coupon_ref"),
                "total_net": float(c_total_net),
                "items_count": len(c_items),
                "payments_count": len(c_pays),
                "status": "SENT" if not err_msg else "FAILED",
                "error_message": err_msg,
            })
    finally:
        try:
            conn.close()
        except Exception:
            pass

    # Recalcula totais acumulados reais do lote (suporta envio incremental em várias chamadas)
    all_batch_coupons = (
        db.query(HorusEventClosingCoupon)
        .filter(HorusEventClosingCoupon.batch_id == batch.id)
        .all()
    )
    sent_coupons = [cp for cp in all_batch_coupons if cp.status == "SENT"]
    failed_coupons = [cp for cp in all_batch_coupons if cp.status == "FAILED"]
    batch.coupons_count = len(sent_coupons)
    batch.total_items_qty = sum(int(cp.total_qty or 0) for cp in sent_coupons)
    batch.total_gross_amount = sum((_dec2(cp.subtotal_gross) for cp in sent_coupons), Decimal("0.00"))
    batch.total_discount_amount = sum((_dec2(cp.total_discount) for cp in sent_coupons), Decimal("0.00"))
    batch.total_net_amount = sum((_dec2(cp.total_net) for cp in sent_coupons), Decimal("0.00"))
    if len(sent_coupons) > 0 and len(failed_coupons) == 0:
        batch.status = "SENT"
    elif len(sent_coupons) > 0 and len(failed_coupons) > 0:
        batch.status = "PARTIAL_ERROR"
    elif len(failed_coupons) > 0:
        batch.status = "FAILED"
    else:
        batch.status = "SENT"

    # Atualiza closed_pos_sale_ids no summary_json (tanto individual quanto consolidado bem-sucedido)
    summary_dict = dict(batch.summary_json or {})
    prev_closed = set(int(x) for x in (summary_dict.get("closed_pos_sale_ids") or []))
    if sent_ok > 0:
        if payload.split_mode != "INDIVIDUAL" and not payload.is_test_coupon:
            prev_closed.update(all_pos_sale_ids)
        else:
            prev_closed.update(newly_closed_sale_ids)
    summary_dict["closed_pos_sale_ids"] = sorted(prev_closed)
    summary_dict["horus_dispatch_mode"] = dispatch_mode
    if not payload.is_test_coupon:
        summary_dict["is_test_coupon"] = False
    batch.summary_json = summary_dict
    flag_modified(batch, "summary_json")
    db.commit()

    return {
        "batch_id": batch.id,
        "status": batch.status,
        "sent_ok": sent_ok,
        "sent_err": sent_err,
        "skipped_dup": skipped_dup,
        "batch_total_sent": len(sent_coupons),
        "coupons": results_out,
    }


# ── Histórico de Lotes, Status ao Vivo & Remoção Segura do PDV Horus ─────────

def _inspect_horus_fiscal_lock(row: Optional[Dict[str, Any]]) -> Tuple[bool, Optional[str]]:
    """
    Avalia ao vivo se um registro em NF_SERIE já possui documento fiscal vinculado
    ou foi finalizado no PDV do Horus.
    Retorna (bloqueado, motivo). Se bloqueado=True, a remoção é ESTRITAMENTE proibida.
    """
    if not row:
        return False, None

    nro_coo = row.get("NRO_COO") if "NRO_COO" in row else row.get("nro_coo")
    cod_chave = row.get("COD_CHAVE") if "COD_CHAVE" in row else row.get("cod_chave")
    nome_arq = (row.get("NOME_ARQUIVO_NFE") if "NOME_ARQUIVO_NFE" in row else row.get("nome_arquivo_nfe")) or ""
    cod_ret = row.get("COD_RETORNO") if "COD_RETORNO" in row else row.get("cod_retorno")
    tpo_serie = str((row.get("TPO_SERIE") if "TPO_SERIE" in row else row.get("tpo_serie")) or "").strip().upper()
    sta_lancto = str((row.get("STA_LANCTO") if "STA_LANCTO" in row else row.get("sta_lancto")) or "").strip().upper()
    dat_proc = row.get("DAT_PROCESSO") if "DAT_PROCESSO" in row else row.get("dat_processo")

    if nro_coo is not None and str(nro_coo).strip() not in ("", "0"):
        return True, f"NFC-e/COO nº {nro_coo} já vinculada no Horus."
    if cod_chave is not None and str(cod_chave).strip() not in ("", "0"):
        return True, "Chave fiscal (COD_CHAVE) já gerada no Horus."
    if str(nome_arq).strip() != "":
        return True, "Arquivo XML fiscal já gerado no Horus."
    if cod_ret is not None and str(cod_ret).strip() == "100":
        return True, "Cupom autorizado na SEFAZ (código 100)."
    if tpo_serie == "PDVFIM" or sta_lancto == "P":
        return True, f"Venda já finalizada no PDV ({tpo_serie}/{sta_lancto})."
    if dat_proc is not None and sta_lancto != "N":
        return True, "Venda já processada no Horus."
    return False, None


def _recalculate_batch_after_removal(
    db: Session,
    batch: HorusEventClosingBatch,
    removed_pos_sale_ids: List[int],
) -> None:
    """Atualiza totais, status e liberação de vendas PDV do lote após remoção segura."""
    all_coupons = (
        db.query(HorusEventClosingCoupon)
        .filter(HorusEventClosingCoupon.batch_id == batch.id)
        .all()
    )
    active_sent = [cp for cp in all_coupons if cp.status == "SENT"]
    active_failed = [cp for cp in all_coupons if cp.status == "FAILED"]
    removed_list = [cp for cp in all_coupons if cp.status == "REMOVED"]

    if len(active_sent) == 0 and len(active_failed) == 0 and len(removed_list) > 0:
        batch.status = "REMOVED"
        batch.coupons_count = 0
        batch.total_items_qty = 0
        batch.total_gross_amount = Decimal("0.00")
        batch.total_discount_amount = Decimal("0.00")
        batch.total_net_amount = Decimal("0.00")
    else:
        batch.coupons_count = len(active_sent)
        batch.total_items_qty = sum(int(cp.total_qty or 0) for cp in active_sent)
        batch.total_gross_amount = sum((_dec2(cp.subtotal_gross) for cp in active_sent), Decimal("0.00"))
        batch.total_discount_amount = sum((_dec2(cp.total_discount) for cp in active_sent), Decimal("0.00"))
        batch.total_net_amount = sum((_dec2(cp.total_net) for cp in active_sent), Decimal("0.00"))
        if len(active_sent) > 0 and len(active_failed) == 0:
            batch.status = "SENT"
        elif len(active_sent) > 0 and len(active_failed) > 0:
            batch.status = "PARTIAL_ERROR"
        elif len(active_failed) > 0:
            batch.status = "FAILED"

    summary_dict = dict(batch.summary_json or {})
    prev_closed = [int(x) for x in (summary_dict.get("closed_pos_sale_ids") or [])]
    if batch.status == "REMOVED":
        # Libera integralmente todas as vendas do PDV Cronuz daquele lote (inclusive consolidado)
        summary_dict["closed_pos_sale_ids"] = []
    elif removed_pos_sale_ids and prev_closed:
        rem_set = set(int(x) for x in removed_pos_sale_ids)
        summary_dict["closed_pos_sale_ids"] = [x for x in prev_closed if x not in rem_set]
    batch.summary_json = summary_dict
    flag_modified(batch, "summary_json")


def _remove_coupons_from_horus_pdv_safe(
    db: Session,
    cid: int,
    batch: HorusEventClosingBatch,
    target_coupons: List[HorusEventClosingCoupon],
    current_user: Any,
) -> Dict[str, Any]:
    """
    Remove de forma atômica e 100% segura os cupons pré-salvos (PDVNOV / STA_LANCTO='N')
    do Horus SQL Server, bloqueando integralmente se QUALQUER cupom já possuir nota/NFC-e
    vinculada no Horus (verificação com UPDLOCK + HOLDLOCK dentro da mesma transação).
    """
    if not target_coupons:
        raise HTTPException(status_code=400, detail="Nenhum cupom elegível para remoção.")

    client = HorusSQLClient(db, cid)
    conn = client.create_dedicated_connection(autocommit=False, timeout=120)
    deleted_in_horus: List[int] = []
    already_absent_in_horus: List[int] = []

    try:
        with conn.cursor() as cur:
            # Fase 1: Lock + verificação quíntupla ao vivo de TODOS os cupons antes de apagar qualquer linha
            existing_series_to_delete: List[int] = []
            for cp in target_coupons:
                if cp.horus_cod_serie is None:
                    continue
                cod_s = int(cp.horus_cod_serie)
                cur.execute(
                    """
                    SELECT COD_SERIE, NF_SERIE, TPO_SERIE, STA_LANCTO, NRO_COO,
                           DAT_PROCESSO, COD_RETORNO, COD_CHAVE, NOME_ARQUIVO_NFE
                    FROM NF_SERIE WITH (UPDLOCK, HOLDLOCK)
                    WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_SERIE = %s
                    """,
                    (batch.cod_empresa, batch.cod_filial, cod_s),
                )
                row = cur.fetchone()
                if not row:
                    already_absent_in_horus.append(cod_s)
                    continue

                blocked, reason = _inspect_horus_fiscal_lock(row)
                if blocked:
                    conn.rollback()
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"Remoção bloqueada por segurança: Cupom #{cp.coupon_seq} "
                            f"(COD_SERIE {cod_s}) não pode ser removido — {reason}"
                        ),
                    )

                sta = str(row.get("STA_LANCTO") or "").strip().upper()
                tpo = str(row.get("TPO_SERIE") or "").strip().upper()
                if sta != "N" or tpo != "PDVNOV":
                    conn.rollback()
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"Remoção bloqueada por segurança: Cupom #{cp.coupon_seq} "
                            f"(COD_SERIE {cod_s}) está com status {tpo}/{sta} no Horus "
                            f"e não é mais uma pré-venda aberta no PDV."
                        ),
                    )
                existing_series_to_delete.append(cod_s)

            # Fase 2: Exclusão na ordem exata de integridade referencial (LANCTOS -> ITENS -> NF_SERIE)
            for cod_s in existing_series_to_delete:
                cur.execute(
                    "DELETE FROM NF_SERIE_LANCTOS WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_SERIE = %s",
                    (batch.cod_empresa, batch.cod_filial, cod_s),
                )
                cur.execute(
                    "DELETE FROM NF_SERIE_ITENS WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_SERIE = %s",
                    (batch.cod_empresa, batch.cod_filial, cod_s),
                )
                cur.execute(
                    """
                    DELETE FROM NF_SERIE
                    WHERE COD_EMPRESA = %s
                      AND COD_FILIAL = %s
                      AND COD_SERIE = %s
                      AND TPO_SERIE = 'PDVNOV'
                      AND STA_LANCTO = 'N'
                      AND (NRO_COO IS NULL OR NRO_COO = 0)
                      AND COD_CHAVE IS NULL
                      AND ISNULL(NOME_ARQUIVO_NFE, '') = ''
                    """,
                    (batch.cod_empresa, batch.cod_filial, cod_s),
                )
                if cur.rowcount != 1:
                    conn.rollback()
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"Remoção abortada: o registro COD_SERIE {cod_s} mudou de status "
                            f"durante a operação (possivelmente finalizado no PDV). Atualize a tela."
                        ),
                    )
                deleted_in_horus.append(cod_s)

        conn.commit()
    except HTTPException:
        raise
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.exception("[EventClosing] Erro ao remover cupons do Horus batch=%s: %s", batch.id, e)
        raise HTTPException(status_code=502, detail=f"Erro ao remover registros pré-salvos do Horus: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

    # Fase 3: Marca trilha auditável no PostgreSQL (sem apagar histórico) e libera vendas do PDV B2B
    usu_tag = _horus_user_tag(current_user)
    now_str = datetime.now(BRT_TZ).strftime("%d/%m/%Y %H:%M")
    removed_pos_ids: List[int] = []
    for cp in target_coupons:
        cp.status = "REMOVED"
        note = f"Removido do PDV Horus por {usu_tag} em {now_str}"
        if cp.horus_cod_serie and int(cp.horus_cod_serie) in already_absent_in_horus:
            note += " (registro já não constava no Horus)"
        cp.error_message = note
        if cp.source_pos_sale_id is not None:
            removed_pos_ids.append(int(cp.source_pos_sale_id))

    _recalculate_batch_after_removal(db, batch, removed_pos_ids)
    db.commit()

    return {
        "batch_id": batch.id,
        "batch_status": batch.status,
        "removed_count": len(target_coupons),
        "deleted_horus_series": deleted_in_horus,
        "already_absent_horus_series": already_absent_in_horus,
    }


@router.post("/batches/{batch_id}/remove-from-pdv")
def remove_batch_from_horus_pdv(
    batch_id: int,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Remove do PDV Horus todos os cupons pré-salvos de um lote, SOMENTE se NENHUM
    cupom do lote possuir número de nota fiscal / NFC-e vinculada.
    """
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)

    batch = (
        db.query(HorusEventClosingBatch)
        .filter(
            HorusEventClosingBatch.id == batch_id,
            HorusEventClosingBatch.company_id == cid,
        )
        .first()
    )
    if not batch:
        raise HTTPException(status_code=404, detail="Lote de fechamento não encontrado.")

    target_coupons = [cp for cp in (batch.coupons or []) if cp.status == "SENT"]
    if not target_coupons:
        raise HTTPException(status_code=400, detail="Este lote não possui cupons ativos pendentes no PDV para remoção.")

    return _remove_coupons_from_horus_pdv_safe(db, cid, batch, target_coupons, current_user)


@router.post("/coupons/{coupon_id}/remove-from-pdv")
def remove_single_coupon_from_horus_pdv(
    coupon_id: int,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Remove um único cupom pré-salvo do PDV Horus, SOMENTE se ele ainda não possuir
    número de nota fiscal / NFC-e vinculada no Horus.
    """
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)

    coupon = (
        db.query(HorusEventClosingCoupon)
        .filter(
            HorusEventClosingCoupon.id == coupon_id,
            HorusEventClosingCoupon.company_id == cid,
        )
        .first()
    )
    if not coupon:
        raise HTTPException(status_code=404, detail="Cupom não encontrado.")
    if coupon.status != "SENT":
        raise HTTPException(status_code=400, detail=f"Cupom já está com status '{coupon.status}' e não pode ser removido novamente.")

    batch = (
        db.query(HorusEventClosingBatch)
        .filter(
            HorusEventClosingBatch.id == coupon.batch_id,
            HorusEventClosingBatch.company_id == cid,
        )
        .first()
    )
    if not batch:
        raise HTTPException(status_code=404, detail="Lote do cupom não encontrado.")

    return _remove_coupons_from_horus_pdv_safe(db, cid, batch, [coupon], current_user)


@router.get("/batches")
def list_event_closing_batches(
    limit: int = Query(30, ge=1, le=100),
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Lista lotes de fechamento enviados e consulta status ao vivo dos cupons no Horus."""
    cid = _resolve_company_id(current_user, company_id)
    _ensure_feature_enabled(db, current_user, cid)

    batches = (
        db.query(HorusEventClosingBatch)
        .filter(HorusEventClosingBatch.company_id == cid)
        .order_by(HorusEventClosingBatch.created_at.desc())
        .limit(limit)
        .all()
    )

    all_series = [
        int(cp.horus_cod_serie)
        for b in batches
        for cp in (b.coupons or [])
        if cp.horus_cod_serie is not None and cp.status == "SENT"
    ]

    horus_status_map: Dict[int, Dict[str, Any]] = {}
    horus_live_ok = True
    if all_series:
        try:
            client = HorusSQLClient(db, cid)
            unique_s = sorted(set(all_series))
            for i in range(0, len(unique_s), 300):
                chunk = unique_s[i : i + 300]
                ph = ",".join(["%s"] * len(chunk))
                rows = client.query(
                    f"""
                    SELECT COD_SERIE, NF_SERIE, TPO_SERIE, STA_LANCTO, NRO_COO,
                           DAT_PROCESSO, COD_RETORNO, COD_CHAVE, NOME_ARQUIVO_NFE,
                           VLR_TOTAL_LIQUIDO
                    FROM NF_SERIE
                    WHERE COD_SERIE IN ({ph})
                    """,
                    tuple(chunk),
                    max_rows=500,
                )
                for r in rows:
                    horus_status_map[int(r["COD_SERIE"])] = {
                        "nf_serie": (r.get("NF_SERIE") or "").strip(),
                        "tpo_serie": (r.get("TPO_SERIE") or "").strip(),
                        "sta_lancto": (r.get("STA_LANCTO") or "").strip(),
                        "nro_coo": r.get("NRO_COO"),
                        "dat_processo": str(r.get("DAT_PROCESSO")) if r.get("DAT_PROCESSO") else None,
                        "cod_retorno": r.get("COD_RETORNO"),
                        "cod_chave": r.get("COD_CHAVE"),
                        "nome_arquivo_nfe": (r.get("NOME_ARQUIVO_NFE") or "").strip() or None,
                    }
        except Exception as e:
            horus_live_ok = False
            log.warning("[EventClosing] Nao foi possivel consultar status ao vivo no Horus: %s", e)

    out = []
    for b in batches:
        c_list = []
        pending_count = 0
        finalized_count = 0
        cancelled_count = 0
        removed_count = 0
        removable_count = 0
        for cp in (b.coupons or []):
            hs = horus_status_map.get(int(cp.horus_cod_serie)) if (cp.horus_cod_serie and cp.status == "SENT") else None
            live_state = "FAILED"
            can_remove = False
            remove_block_reason: Optional[str] = None

            if cp.status == "REMOVED":
                live_state = "REMOVED"
                removed_count += 1
            elif cp.status == "SENT" and hs:
                fiscal_locked, lock_reason = _inspect_horus_fiscal_lock(hs)
                if fiscal_locked:
                    live_state = "FINALIZED"
                    finalized_count += 1
                    can_remove = False
                    remove_block_reason = lock_reason
                elif hs["sta_lancto"] == "C":
                    live_state = "CANCELLED"
                    cancelled_count += 1
                    can_remove = False
                    remove_block_reason = "Cupom já cancelado no Horus."
                else:
                    live_state = "PENDING_PDV"
                    pending_count += 1
                    can_remove = True
                    removable_count += 1
            elif cp.status == "SENT":
                live_state = "NOT_FOUND_HORUS"
                # Só libera remoção se a consulta ao Horus realmente respondeu (evita remover às cegas se SQL cair)
                if horus_live_ok:
                    can_remove = True
                    removable_count += 1
                else:
                    remove_block_reason = "Sem conexão ao vivo com o Horus para validar status fiscal."

            c_list.append({
                "id": cp.id,
                "coupon_seq": cp.coupon_seq,
                "horus_cod_serie": cp.horus_cod_serie,
                "horus_nf_serie_label": cp.horus_nf_serie_label,
                "source_coupon_ref": cp.source_coupon_ref,
                "sale_date": cp.sale_date.isoformat() if cp.sale_date else None,
                "items_count": cp.items_count,
                "total_qty": cp.total_qty,
                "total_net": float(cp.total_net or 0),
                "payments": cp.payments_json or [],
                "status": cp.status,
                "error_message": cp.error_message,
                "live_state": live_state,
                "horus_live": hs,
                "can_remove": can_remove,
                "remove_block_reason": remove_block_reason,
            })

        can_remove_batch = horus_live_ok and removable_count > 0 and finalized_count == 0

        out.append({
            "id": b.id,
            "title": b.title,
            "source_type": b.source_type,
            "source_reference": b.source_reference,
            "event_base_date": b.event_base_date.isoformat() if b.event_base_date else None,
            "cod_empresa": b.cod_empresa,
            "cod_filial": b.cod_filial,
            "nom_pdve": b.nom_pdve,
            "nro_caixa": b.nro_caixa,
            "cod_local": b.cod_local,
            "cod_cli": b.cod_cli,
            "nom_cli": b.nom_cli,
            "total_items_qty": b.total_items_qty,
            "total_net_amount": float(b.total_net_amount or 0),
            "coupons_count": b.coupons_count,
            "status": b.status,
            "pending_count": pending_count,
            "finalized_count": finalized_count,
            "cancelled_count": cancelled_count,
            "removed_count": removed_count,
            "removable_count": removable_count,
            "can_remove_batch": can_remove_batch,
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "coupons": c_list,
        })

    return {"batches": out}
