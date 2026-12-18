import logging
import re
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Any, Dict, List, Optional

from app.db.session import get_db
from app.models.user import User
from app.core.dependencies import get_current_user_optional, get_current_user
from app.models.marketing_showcase import MarketingShowcase, ShowcaseRuleType, ShowcaseProduct
from app.models.product import Product
from app.schemas import marketing_showcase as schemas
from app.schemas.order import OrderResponse, OrderItemCreate, CheckoutRequest
from pydantic import BaseModel
from app.models.company_settings import CompanySettings
from app.models.order import Order, OrderItem
from app.core import security

log = logging.getLogger(__name__)
BRT_TZ = timezone(timedelta(hours=-3))


def _parse_horus_datetime_brt(raw: Any) -> Optional[datetime]:
    """
    Converte datas/horários retornados pelo Horus (ISO com/sem Z ou dd/mm/yyyy HH:MM:SS)
    para datetime timezone-aware no Horário Oficial de Brasília (UTC-3).
    Observação: o TServerB2B do Horus costuma serializar o horário local do SQL Server
    com sufixo 'Z' (ex.: '2026-12-17T08:52:52.680Z' para 08:52 BRT), portanto preserva-se
    a hora de parede em BRT_TZ.
    """
    if not raw:
        return None
    txt = str(raw).strip()
    if not txt:
        return None

    # 1. Formato brasileiro: DD/MM/YYYY HH:MM:SS ou DD/MM/YYYY
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            dt = datetime.strptime(txt, fmt)
            return dt.replace(tzinfo=BRT_TZ)
        except ValueError:
            pass

    # 2. Formato ISO: YYYY-MM-DDTHH:MM:SS(.fff)Z ou YYYY-MM-DD HH:MM:SS
    iso_clean = re.sub(r"Z$", "", txt)
    iso_clean = re.sub(r"[+-]\d{2}:\d{2}$", "", iso_clean)
    iso_clean = iso_clean.replace("T", " ")
    if "." in iso_clean:
        iso_clean = iso_clean.split(".", 1)[0]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(iso_clean.strip(), fmt)
            return dt.replace(tzinfo=BRT_TZ)
        except ValueError:
            pass

    return None


def _is_horus_order_same_recent_attempt(
    horus_order: Optional[Dict[str, Any]],
    cart: Any,
    now_brt: Optional[datetime] = None,
    max_age_days: int = 7,
) -> tuple[bool, Optional[datetime]]:
    """
    Avalia por dia/horário (e assinatura OBS_PEDIDO) se o pedido já existente no Horus
    corresponde de fato a uma tentativa recente deste mesmo carrinho, evitando confundir
    com pedidos antigos históricos que por acaso tinham o mesmo número.
    """
    if not isinstance(horus_order, dict) or not horus_order.get("COD_PED_VENDA"):
        return False, None

    now = now_brt or datetime.now(BRT_TZ)
    nf_dict = horus_order.get("NOTA_FISCAL") if isinstance(horus_order.get("NOTA_FISCAL"), dict) else {}
    h_dt = (
        _parse_horus_datetime_brt(horus_order.get("DAT_PEDIDO"))
        or _parse_horus_datetime_brt(horus_order.get("DAT_ENVIO"))
        or _parse_horus_datetime_brt(nf_dict.get("DAT_EMISSAO_NF"))
    )

    cart_created = getattr(cart, "created_at", None)
    cart_created_brt: Optional[datetime] = None
    if isinstance(cart_created, datetime):
        cart_created_brt = cart_created.astimezone(BRT_TZ) if cart_created.tzinfo else cart_created.replace(tzinfo=BRT_TZ)

    obs_upper = str(horus_order.get("OBS_PEDIDO") or "").upper()
    cart_id = getattr(cart, "id", None)
    matches_b2b_obs = bool(cart_id is not None and f"B2B PEDIDO {cart_id}" in obs_upper)

    if h_dt is not None:
        # 1. Pedido muito antigo (mais de max_age_days dias): NÃO é tentativa recente do carrinho atual
        if (now - h_dt) > timedelta(days=max_age_days):
            return False, h_dt
        # 2. Pedido criado ANTES de o cliente abrir este carrinho (com folga de 2h de relógio/fuso):
        #    é um pedido anterior já encerrado, não uma duplicação deste carrinho
        if cart_created_brt is not None and h_dt < (cart_created_brt - timedelta(hours=2)):
            return False, h_dt
        return True, h_dt

    # Fallback se o Horus não devolveu data: só considera recente se a assinatura bater e o carrinho for recente
    if matches_b2b_obs:
        if cart_created_brt is None or (now - cart_created_brt) <= timedelta(days=max_age_days):
            return True, None
    return False, None


def _horus_status_label_pt(status_code: str) -> str:
    mapping = {
        "NOV": "Em processamento",
        "LAP": "Em aprovação",
        "LEX": "Em separação",
        "IMP": "Em separação",
        "CON": "Em conferência",
        "LFT": "Pronto para faturamento",
        "FAT": "Faturado",
        "CAN": "Cancelado",
    }
    return mapping.get((status_code or "").strip().upper(), "Em andamento")


def _extract_existing_horus_item_quantities(
    horus_order: Optional[Dict[str, Any]],
    horus_items: Optional[List[Dict[str, Any]]] = None,
) -> tuple[bool, Dict[str, int], Dict[str, int]]:
    """
    Extrai os itens já gravados/faturados no pedido existente do Horus:
      1. Prioriza `horus_items` (retorno de `Busca_ItensPedidosVenda`, quando disponível).
      2. Fallback automático para `horus_order['NOTA_FISCAL']['ITENS']` (garante leitura exata
         em pedidos `FAT` mesmo quando `Busca_ItensPedidosVenda` falha por bug interno do Horus).
    Retorna `(items_verified, qty_by_cod_item, qty_by_isbn)`.
    """
    qty_by_cod: Dict[str, int] = {}
    qty_by_isbn: Dict[str, int] = {}

    if isinstance(horus_items, list) and len(horus_items) > 0:
        valid_rows = [r for r in horus_items if isinstance(r, dict) and not r.get("Falha")]
        if valid_rows:
            for hi in valid_rows:
                h_cod = str(hi.get("COD_ITEM") or "").strip()
                h_isbn = _normalize_isbn_key(
                    hi.get("COD_BARRA_ITEM") or hi.get("COD_BARRA_ITEM_ALT") or hi.get("COD_ISBN_ITEM") or hi.get("BARRAS_ISBN")
                )
                raw_q = hi.get("QTD_PEDIDA") if hi.get("QTD_PEDIDA") is not None else hi.get("QT_PEDIDA", 0)
                try:
                    h_qty = int(float(str(raw_q).replace(",", ".")))
                except (ValueError, TypeError):
                    h_qty = 0
                if h_qty <= 0:
                    continue
                if h_cod:
                    qty_by_cod[h_cod] = qty_by_cod.get(h_cod, 0) + h_qty
                if h_isbn:
                    qty_by_isbn[h_isbn] = qty_by_isbn.get(h_isbn, 0) + h_qty
            return True, qty_by_cod, qty_by_isbn

    nf = (horus_order or {}).get("NOTA_FISCAL")
    if isinstance(nf, dict) and isinstance(nf.get("ITENS"), list) and len(nf["ITENS"]) > 0:
        for ni in nf["ITENS"]:
            if not isinstance(ni, dict):
                continue
            h_cod = str(ni.get("COD_ITEM") or "").strip()
            h_isbn = _normalize_isbn_key(
                ni.get("COD_BARRA_ITEM") or ni.get("BARRAS_ISBN") or ni.get("COD_ISBN_ITEM")
            )
            raw_q = ni.get("QTD_ITENS") if ni.get("QTD_ITENS") is not None else ni.get("QTD_ATENDIDA", 0)
            try:
                h_qty = int(float(str(raw_q).replace(",", ".")))
            except (ValueError, TypeError):
                h_qty = 0
            if h_qty <= 0:
                continue
            if h_cod:
                qty_by_cod[h_cod] = qty_by_cod.get(h_cod, 0) + h_qty
            if h_isbn:
                qty_by_isbn[h_isbn] = qty_by_isbn.get(h_isbn, 0) + h_qty
        if qty_by_cod or qty_by_isbn:
            return True, qty_by_cod, qty_by_isbn

    return False, {}, {}


def _compute_complementary_split(
    cart_items: List[Any],
    qty_by_cod: Dict[str, int],
    qty_by_isbn: Dict[str, int],
    best_by_isbn: Optional[Dict[str, Dict[str, Any]]] = None,
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Compara os itens do carrinho atual com os itens já enviados/faturados no 1º pedido,
    separando rigorosamente:
      - `already_sent`: itens que já foram no primeiro pedido (total ou parcialmente)
      - `complementary`: ESTRITAMENTE o que NÃO foi no primeiro pedido (`qtd_carrinho - qtd_ja_enviada`)
    """
    already_sent: List[Dict[str, Any]] = []
    complementary: List[Dict[str, Any]] = []
    best_map = best_by_isbn or {}

    for item in cart_items:
        isbn_key = _normalize_isbn_key(getattr(item, "ean_isbn", None) or getattr(item, "sku", None))
        best_node = best_map.get(isbn_key)
        cand_cods = []
        if best_node and best_node.get("cod_item"):
            cand_cods.append(str(best_node["cod_item"]).strip())
        if getattr(item, "sku", None):
            sku_s = str(item.sku).strip()
            if sku_s not in cand_cods:
                cand_cods.append(sku_s)
        if getattr(item, "product_id", None):
            pid_s = str(item.product_id).strip()
            if pid_s not in cand_cods:
                cand_cods.append(pid_s)

        sent_qty = 0
        for c_code in cand_cods:
            if c_code in qty_by_cod:
                sent_qty = qty_by_cod[c_code]
                break
        if sent_qty == 0 and isbn_key and isbn_key in qty_by_isbn:
            sent_qty = qty_by_isbn[isbn_key]

        cart_qty = int(getattr(item, "quantity", 0) or 0)
        unit_price = float(getattr(item, "unit_price", 0.0) or 0.0)
        remaining_qty = max(0, cart_qty - sent_qty)

        if sent_qty > 0:
            already_sent.append({
                "name": getattr(item, "name", "") or "",
                "isbn": isbn_key,
                "sku": cand_cods[0] if cand_cods else "",
                "qty_in_cart": cart_qty,
                "qty_already_sent": sent_qty,
                "qty_remaining": remaining_qty,
            })

        if remaining_qty > 0:
            complementary.append({
                "item": item,
                "name": getattr(item, "name", "") or "",
                "isbn": isbn_key,
                "sku": cand_cods[0] if cand_cods else (getattr(item, "sku", "") or ""),
                "qty_complementary": remaining_qty,
                "unit_price": unit_price,
                "total_price": round(remaining_qty * unit_price, 2),
            })

    return already_sent, complementary


def _normalize_isbn_key(val: Any) -> str:
    """Normaliza ISBN/EAN para chave de comparação sem espaços e em caixa alta."""
    if val is None:
        return ""
    return str(val).strip().upper()


def _parse_horus_stock_qty(val: Any) -> float:
    """Converte SALDO_DISPONIVEL do Horus (int, float ou string pt-BR) com segurança."""
    if val is None:
        return 0.0
    try:
        return float(str(val).strip().replace(",", "."))
    except (ValueError, TypeError):
        return 0.0


def _horus_candidate_score(prod: Dict[str, Any], preferred_sku: Optional[str] = None) -> tuple:
    """
    Critério determinístico para desempatar ISBN duplicado no Horus ERP:
      1. Maior SALDO_DISPONIVEL (prioridade máxima — nunca derrubar venda por cadastro duplicado zerado)
      2. Situação comercial vendável (não ES/FC/FE)
      3. Possui preço > 0 (VLR_LIQ_CLI ou VLR_CAPA)
      4. Correspondência com o COD_ITEM/SKU já presente no carrinho
    """
    from app.core.utils import parse_horus_price

    saldo = _parse_horus_stock_qty(prod.get("SALDO_DISPONIVEL", 0))
    situacao = str(
        prod.get("SITUACAO_ITEM") or prod.get("STA_ITEM") or prod.get("COD_SITUACAO") or ""
    ).strip().upper()
    is_sellable_status = 0 if situacao in ("ES", "FC", "FE") else 1

    vlr_liq = parse_horus_price(prod.get("VLR_LIQ_CLI", prod.get("VLR_LIQ_DESCONTO_PDV", "0")))
    vlr_capa = parse_horus_price(prod.get("VLR_CAPA", "0"))
    has_price = 1 if (vlr_liq > 0 or vlr_capa > 0) else 0

    cod_item = str(prod.get("COD_ITEM") or "").strip()
    matches_preferred = 1 if (preferred_sku and cod_item and cod_item == str(preferred_sku).strip()) else 0

    return (saldo, is_sellable_status, has_price, matches_preferred)


def _pick_best_horus_items_by_isbn(
    stock_data: Any,
    preferred_skus: Optional[Dict[str, str]] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    Resolve ISBNs duplicados no retorno do Horus (`Busca_AcervoB2B`), selecionando
    SEMPRE o cadastro (COD_ITEM) de maior SALDO_DISPONIVEL para cada ISBN.
    """
    best_by_isbn: Dict[str, Dict[str, Any]] = {}
    if not stock_data or not isinstance(stock_data, list):
        return best_by_isbn

    pref_map = preferred_skus or {}
    for prod in stock_data:
        if not isinstance(prod, dict) or prod.get("Falha"):
            continue
        raw_isbn = prod.get("COD_BARRA_ITEM") or prod.get("BARRAS_ISBN") or prod.get("ISBN")
        isbn_key = _normalize_isbn_key(raw_isbn)
        if not isbn_key:
            continue

        saldo = _parse_horus_stock_qty(prod.get("SALDO_DISPONIVEL", 0))
        situacao = str(
            prod.get("SITUACAO_ITEM") or prod.get("STA_ITEM") or prod.get("COD_SITUACAO") or ""
        ).strip().upper()
        cod_item = str(prod.get("COD_ITEM") or "").strip()
        score = _horus_candidate_score(prod, preferred_sku=pref_map.get(isbn_key))

        current = best_by_isbn.get(isbn_key)
        if current is None:
            best_by_isbn[isbn_key] = {
                "isbn": isbn_key,
                "cod_item": cod_item,
                "saldo": saldo,
                "situacao": situacao,
                "score": score,
                "duplicate_count": 1,
                "raw": prod,
            }
        else:
            dup_count = current["duplicate_count"] + 1
            if score > current["score"]:
                best_by_isbn[isbn_key] = {
                    "isbn": isbn_key,
                    "cod_item": cod_item,
                    "saldo": saldo,
                    "situacao": situacao,
                    "score": score,
                    "duplicate_count": dup_count,
                    "raw": prod,
                }
            else:
                current["duplicate_count"] = dup_count

    return best_by_isbn


def _dedupe_horus_products_by_isbn(horus_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Deduplica resultados de pesquisa/vitrine do Horus quando o mesmo ISBN possui
    múltiplos COD_ITEM, preservando a ordem relativa e mantendo o de maior saldo.
    """
    if not horus_items:
        return []
    best_map = _pick_best_horus_items_by_isbn(horus_items)
    seen_isbns: set[str] = set()
    deduped: List[Dict[str, Any]] = []
    for item in horus_items:
        if not isinstance(item, dict) or item.get("Falha"):
            continue
        isbn_key = _normalize_isbn_key(
            item.get("COD_BARRA_ITEM") or item.get("BARRAS_ISBN") or item.get("ISBN")
        )
        if not isbn_key:
            deduped.append(item)
            continue
        if isbn_key in seen_isbns:
            continue
        seen_isbns.add(isbn_key)
        winner = best_map.get(isbn_key)
        deduped.append(winner["raw"] if winner else item)
    return deduped


def _is_horus_duplicate_origin_error(msg: Any) -> bool:
    txt = str(msg or "").upper()
    return (
        ("COD_PEDIDO_ORIGEM" in txt and ("DUPLIC" in txt or "EXISTE" in txt or "PERMITIDO" in txt))
        or "NAO E PERMITIDO DUPLICAR COD_PEDIDO_ORIGEM" in txt
        or "NÃO É PERMITIDO DUPLICAR COD_PEDIDO_ORIGEM" in txt
        or "PEDIDO ORIGEM JA EXISTE" in txt
        or "PEDIDO ORIGEM JÁ EXISTE" in txt
    )


def _is_horus_duplicate_isbn_error(msg: Any) -> bool:
    txt = str(msg or "").upper()
    return any(
        needle in txt
        for needle in (
            "MORE THAN 1 VALUE",
            "MAIS DE UM",
            "DUPLIC",
            "SUBQUERY",
            "AMBIGU",
            "VARIOS ITENS",
            "VÁRIOS ITENS",
            "BARRAS_ISBN",
        )
    )


def _is_horus_item_already_in_order_error(msg: Any) -> bool:
    txt = str(msg or "").upper()
    return any(
        needle in txt
        for needle in (
            "JA CADASTRADO NO PEDIDO",
            "JÁ CADASTRADO NO PEDIDO",
            "ITEM JA EXISTE",
            "ITEM JÁ EXISTE",
            "JA EXISTE NO PEDIDO",
            "JÁ EXISTE NO PEDIDO",
            "PRIMARY KEY",
            "CHAVE PRIMARIA",
            "CHAVE PRIMÁRIA",
            "PK_ITENS_PEDIDO",
            "DUPLICATE KEY",
        )
    )


def _extract_horus_response_message(res: Any) -> tuple[bool, str]:
    """
    Analisa resposta do Horus (lista de dicts ou dict) e retorna (is_success, message).
    """
    if not res:
        return True, ""
    if isinstance(res, list) and len(res) > 0 and isinstance(res[0], dict):
        first = res[0]
        msg = str(first.get("Mensagem") or first.get("MENSAGEM") or first.get("error") or "").strip()
        if first.get("Falha"):
            return False, msg or "Falha retornada pelo ERP."
        if msg and msg.upper() != "REGISTRO ENVIADO COM SUCESSO!":
            return False, msg
        return True, msg
    if isinstance(res, dict):
        msg = str(res.get("Mensagem") or res.get("MENSAGEM") or res.get("error") or "").strip()
        if res.get("Falha") or res.get("error"):
            return False, msg or "Falha retornada pelo ERP."
    return True, ""


def _format_clean_checkout_error(raw_msg: Any) -> str:
    """
    Regra 12 (AGENTS.md): remove URLs internas, stacktraces FireDAC/SQL Server e
    jargões técnicos da mensagem exibida ao comprador final no checkout.
    """
    txt = str(raw_msg or "").strip()
    if not txt:
        return "Não foi possível concluir o envio do seu pedido neste momento. Tente novamente em instantes."
    upper = txt.upper()
    if _is_horus_duplicate_origin_error(txt):
        return (
            "Este número de referência de pedido já foi utilizado em um pedido anterior. "
            "Informe outro número em 'Meu Pedido' ou deixe o campo em branco e tente novamente."
        )
    if "TIMEOUT" in upper or "TIMED OUT" in upper or "CONNECTERROR" in upper or "CONNECTION REFUSED" in upper:
        return "O sistema de faturamento demorou para responder. Aguarde alguns segundos e clique em finalizar novamente."
    # Remove URLs internas e prefixos técnicos FireDAC/ODBC
    cleaned = re.sub(r"https?://\S+", "", txt)
    cleaned = re.sub(r"\[FireDAC\].*?\[SQL Server\]", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"Hórus HTTP \d+\s*em\s*\[\s*\]\s*:?", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" :;-")
    if not cleaned or len(cleaned) > 220 or "{" in cleaned:
        return "Não foi possível validar todos os itens do seu pedido neste momento. Tente novamente ou contate o atendimento."
    return cleaned

class PasswordUpdate(BaseModel):
    current_password: str
    new_password: str
router = APIRouter(prefix="/storefront", tags=["storefront"])

def calculate_product_availability(stock_qty: int, situacao: str = None, is_pre_sale: bool = False, is_out_of_print: bool = False, allow_backorder: bool = False):
    allow_purchase = False
    status_label = "DISPONÍVEL"
    
    if situacao == 'ES' or is_out_of_print:
        allow_purchase = False
        status_label = "ESGOTADA"
    elif situacao == 'IP' or is_pre_sale:
        allow_purchase = True
        status_label = "PRÉ-VENDA"
    elif stock_qty > 0:
        allow_purchase = True
    else:
        if allow_backorder:
            allow_purchase = True
            status_label = "ENCOMENDA"
        else:
            allow_purchase = False
            status_label = "SEM ESTOQUE"
            
    return allow_purchase, status_label

def map_horus_product(
    item: dict,
    company_id: int,
    allow_backorder: bool,
    customer_discount_pct: float = 0.0,
    use_cronuz_discount: bool = False
) -> dict:
    from app.core.utils import parse_horus_price
    vlr_capa = parse_horus_price(item.get("VLR_CAPA", "0")) if "VLR_CAPA" in item else 0.0

    # Se o seller usa desconto do Cronuz no B2B Horus, ignora VLR_LIQ_CLI
    # e calcula o valor líquido aplicando o desconto fixo do customer sobre o preço de capa.
    if use_cronuz_discount and customer_discount_pct > 0 and vlr_capa > 0:
        vlr_liq = round(vlr_capa * (1 - customer_discount_pct / 100), 2)
    else:
        vlr_liq = parse_horus_price(item.get("VLR_LIQ_CLI", item.get("VLR_LIQ_DESCONTO_PDV", "0")))
    
    stock_quantity = int(item.get("SALDO_DISPONIVEL", 0))
    situacao = str(item.get("SITUACAO_ITEM") or item.get("STA_ITEM") or item.get("COD_SITUACAO") or "").strip().upper()
    
    allow_purchase, status_label = calculate_product_availability(
        stock_qty=stock_quantity,
        situacao=situacao,
        is_pre_sale=(situacao == "IP"),
        is_out_of_print=(situacao in ("FC", "FE", "ES")),
        allow_backorder=allow_backorder
    )
    
    cat_id = item.get("COD_SECAO") or item.get("COD_GENERO") or item.get("ID_GENERO") or 0
    if isinstance(cat_id, str) and cat_id.isdigit():
        cat_id = int(cat_id)
    
    try:
        r = item.get("REMESSA")
        cd = int(float(str(r).replace(',', '.'))) if r else 0
    except (ValueError, TypeError):
        cd = 0

    return {
        "id": int(item.get("COD_ITEM", 0)),
        "company_id": company_id,
        "sku": str(item.get("COD_ITEM", "")),
        "horus_situacao_item": situacao or None,
        "ean_gtin": str(item.get("BARRAS_ISBN") or item.get("COD_BARRA_ITEM") or item.get("ISBN") or ""),
        "name": item.get("NOM_ITEM", ""),
        "author": item.get("NOM_AUTOR", ""),
        "base_price": vlr_capa,
        "promotional_price": vlr_liq if (0 < vlr_liq < vlr_capa) else None,
        "stock_quantity": stock_quantity,
        "consigned_balance": cd,
        "status": "ACTIVE",
        "short_description": item.get("DESC_SINOPSE", ""),
        "long_description": item.get("DESC_SINOPSE", ""),
        "brand": item.get("NOM_EDITORA", ""),
        "category": {"id": int(cat_id), "name": item.get("GENERO_NIVEL_1", item.get("DSC_GENERO", "")), "company_id": company_id, "active": True},
        "weight_kg": None,
        "width_cm": None,
        "height_cm": None,
        "length_cm": None,
        "allow_purchase": allow_purchase,
        "stock_status_label": status_label,
        "created_at": None,
        "updated_at": None
    }

@router.get("/domain/{domain_name}")
def get_storefront_domain_info(
    domain_name: str,
    db: Session = Depends(get_db)
):
    from app.models.company import Company
    from app.models.company_settings import CompanySettings
    import re as _re

    clean_domain = domain_name.split(":")[0].lower().strip()
    is_b2c_domain = False

    # 1. Check dedicated B2C custom domain first
    company = db.query(Company).filter(
        Company.b2c_custom_domain == clean_domain,
        Company.active == True
    ).first()
    if company:
        is_b2c_domain = True

    # 1b. Support standardized B2C subdomains: b2c-{seller}.horusb2b.com.br | b2c.{seller}.horusb2b.com.br | b2c-{seller}.cronuzb2b.com.br
    if not company and (clean_domain.startswith("b2c.") or clean_domain.startswith("b2c-")):
        b2c_match = _re.match(
            r"^b2c[.-]([a-z0-9_-]+)\.(horusb2b\.com\.br|cronuzb2b\.com\.br|cronuz\.com\.br|localhost|horusb2b\.localhost|cronuzb2b\.localhost)$",
            clean_domain,
        )
        if b2c_match:
            seller_slug = b2c_match.group(1)
            from app.api.b2c_storefront import _slugify_store_name, _build_b2c_appearance_config
            if seller_slug.isdigit():
                company = db.query(Company).filter(Company.id == int(seller_slug), Company.active == True).first()
            if not company:
                company = db.query(Company).filter(
                    Company.active == True,
                    (Company.domain == seller_slug) | (Company.b2c_custom_domain == seller_slug)
                ).first()
            if not company:
                compact_slug = _re.sub(r"[^a-z0-9]", "", seller_slug)
                for c in db.query(Company).filter(Company.active == True).all():
                    s_cfg = db.query(CompanySettings).filter(CompanySettings.company_id == c.id).first()
                    app_cfg = _build_b2c_appearance_config(c, s_cfg, db)
                    cfg_slug = (app_cfg.get("branding", {}).get("store_slug") or "").strip().lower()
                    name_slug = _slugify_store_name(c.name, c.id)
                    raw_dom = _re.sub(r"^https?://", "", (c.domain or "").strip().lower())
                    raw_dom_no_www = _re.sub(r"^www\.", "", raw_dom)
                    dom_prefix = raw_dom_no_www.split("@")[0].split(".")[0] if raw_dom_no_www else ""
                    cands = [x for x in (cfg_slug, name_slug, raw_dom, raw_dom_no_www, dom_prefix) if x]
                    compact_cands = [_re.sub(r"[^a-z0-9]", "", x) for x in cands]
                    if seller_slug in cands or (compact_slug and compact_slug in compact_cands):
                        company = c
                        break
            if company:
                is_b2c_domain = True

    # 2. Check custom_domain
    if not company:
        company = db.query(Company).filter(
            Company.custom_domain == clean_domain,
            Company.active == True
        ).first()
    
    # 3. Fallback to internal app domain
    if not company:
        company = db.query(Company).filter(
            Company.domain == clean_domain,
            Company.active == True
        ).first()
        
    if not company:
        raise HTTPException(status_code=404, detail="Domínio não encontrado")
        
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company.id).first()
    business_model = settings.business_model if settings else "B2B_CRONUZ"
    b2c_open = bool(getattr(settings, "b2c_storefront_open", False)) if settings else False
    if is_b2c_domain or business_model == "B2C_STOREFRONT":
        is_b2c_domain = True
        
    return {
        "company_id": company.id,
        "name": company.name,
        "domain": company.domain,
        "custom_domain": company.custom_domain,
        "b2c_custom_domain": getattr(company, "b2c_custom_domain", None),
        "is_b2c_domain": is_b2c_domain,
        "module_b2c_storefront": bool(getattr(company, "module_b2c_storefront", False)),
        "b2c_storefront_open": b2c_open,
        "b2c_checkout_mode": getattr(settings, "b2c_checkout_mode", "NATIVE_GATEWAY") if settings else "NATIVE_GATEWAY",
        "tray_enabled": bool(getattr(settings, "tray_enabled", False)) if settings else False,
        "login_background_url": company.login_background_url,
        "logo": company.logo,
        "tenant_id": company.tenant_id,
        "favicon_url": company.favicon_url,
        "seo_title": company.seo_title,
        "seo_description": company.seo_description,
        "business_model": business_model
    }

@router.get("/config")
def get_storefront_config(
    company_id: int = Query(1, description="ID da empresa"),
    db: Session = Depends(get_db)
):
    from app.models.company_settings import CompanySettings
    from app.models.company import Company
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    company = db.query(Company).filter(Company.id == company_id).first()
    
    return {
        "cover_image_base_url": settings.cover_image_base_url if settings else None,
        "cover_image_secondary_base_url": settings.cover_image_secondary_base_url if settings else None,
        "uses_horus": settings.horus_enabled if settings else False,
        "horus_api_mode": settings.horus_api_mode if settings else 'B2B',
        "business_model": settings.business_model if settings else 'B2B_CRONUZ',
        "b2b_showcases_config": settings.b2b_showcases_config if settings else None,
        "b2b_show_stock_quantity": settings.b2b_show_stock_quantity if settings else True,
        "logo": company.logo if company else None,
        "name": company.name if company else None,
        "horus_use_cronuz_discount": settings.horus_use_cronuz_discount if settings else False,
        "module_b2c_storefront": bool(getattr(company, "module_b2c_storefront", False)) if company else False,
        "b2c_storefront_open": bool(getattr(settings, "b2c_storefront_open", False)) if settings else False,
        "b2c_checkout_mode": getattr(settings, "b2c_checkout_mode", "NATIVE_GATEWAY") if settings else "NATIVE_GATEWAY",
        "tray_enabled": bool(getattr(settings, "tray_enabled", False)) if settings else False,
    }

from pydantic import BaseModel
class B2BShowcaseConfigUpdate(BaseModel):
    b2b_showcases_config: dict

@router.put("/config")
def update_storefront_config(
    data: B2BShowcaseConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if not current_user.company_id:
        raise HTTPException(status_code=400, detail="Usuário sem empresa")
        
    from app.models.company_settings import CompanySettings
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    
    if not settings:
        settings = CompanySettings(company_id=current_user.company_id)
        db.add(settings)
        
    settings.b2b_showcases_config = data.b2b_showcases_config
    
    try:
        db.commit()
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail="Erro ao salvar configurações")
        
    return {"message": "Configurações atualizadas", "b2b_showcases_config": settings.b2b_showcases_config}

@router.get("/home", response_model=List[schemas.StorefrontShowcase])
def get_storefront_home(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_optional)
):
    # Customer belongs to a company if logged in, otherwise default to Company 1
    company_id = 1
    if current_user and current_user.company_id:
         company_id = current_user.company_id

    # Fetch top 3 active showcases for this company
    showcases = db.query(MarketingShowcase).filter(
        MarketingShowcase.company_id == company_id,
        MarketingShowcase.display_on_home == True
    ).order_by(MarketingShowcase.display_order).limit(3).all()

    from app.models.company_settings import CompanySettings
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    allow_backorder = settings.allow_backorder if settings else False

    result = []
    
    for sc in showcases:
        showcase_data = schemas.StorefrontShowcase.model_validate(sc)
        
        # Execute Rule Engine
        products_query = db.query(Product).filter(
            Product.company_id == company_id,
            Product.status == "ACTIVE"
        )
        
        # Apply Sorting Logic if not MANUAL (Manual handles its own position)
        if sc.rule_type != ShowcaseRuleType.MANUAL:
            if hasattr(sc, 'sort_by') and sc.sort_by:
                from app.models.marketing_showcase import ShowcaseSortBy
                if sc.sort_by == ShowcaseSortBy.ALPHA_ASC:
                    products_query = products_query.order_by(Product.name.asc())
                elif sc.sort_by == ShowcaseSortBy.ALPHA_DESC:
                    products_query = products_query.order_by(Product.name.desc())
                elif sc.sort_by == ShowcaseSortBy.PRICE_ASC:
                    products_query = products_query.order_by(Product.price.asc())
                elif sc.sort_by == ShowcaseSortBy.PRICE_DESC:
                    products_query = products_query.order_by(Product.price.desc())
                elif sc.sort_by == ShowcaseSortBy.SALES_DESC:
                    products_query = products_query.order_by(Product.stock_quantity.asc()) # Proxy for most sold
            
            # Apply specific rule overrides
            if sc.rule_type == ShowcaseRuleType.RECENT:
                 # Primary sort by id desc, secondary by sort_by
                 products_query = products_query.order_by(Product.id.desc())
            elif sc.rule_type == ShowcaseRuleType.HIGH_STOCK:
                 products_query = products_query.order_by(Product.stock_quantity.desc())
            elif sc.rule_type == ShowcaseRuleType.CATEGORY and sc.reference_id:
                 products_query = products_query.filter(Product.category_id == sc.reference_id)
            elif sc.rule_type == ShowcaseRuleType.BRAND and sc.reference_id:
                 products_query = products_query.filter(Product.brand_id == sc.reference_id)
                 
            # Finalize limit
            showcase_data.products = products_query.limit(20).all()
             
        elif sc.rule_type == ShowcaseRuleType.MANUAL:
             # Fetch from bridge table
             sp_links = db.query(ShowcaseProduct).filter(ShowcaseProduct.showcase_id == sc.id).order_by(ShowcaseProduct.position).limit(20).all()
             manual_product_ids = [sp.product_id for sp in sp_links]
             
             if manual_product_ids:
                 prods = products_query.filter(Product.id.in_(manual_product_ids)).all()
                 # Sort them back based on manual position
                 prod_dict = {p.id: p for p in prods}
                 sorted_prods = [prod_dict[p_id] for p_id in manual_product_ids if p_id in prod_dict]
                 showcase_data.products = sorted_prods
             else:
                 showcase_data.products = []
        
        # Apply availability logic to each product
        for p in showcase_data.products:
            allow, label = calculate_product_availability(p.stock_quantity, None, p.is_pre_sale, p.is_out_of_print, allow_backorder)
            setattr(p, "allow_purchase", allow)
            setattr(p, "stock_status_label", label)
            
        result.append(showcase_data)
        
    return result

async def _fetch_from_horus_storefront(
    db: Session,
    company_id: int,
    current_user: User,
    term: str,
    search_type: str,
    skip: int,
    limit: int,
    settings: CompanySettings,
    search_filter: str = "default"
) -> list[dict]:
    """
    Centralized point to fetch products from Horus for the Storefront.
    """
    from fastapi import HTTPException
    from app.models.company import Company
    
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company or not company.document:
        raise HTTPException(status_code=403, detail="Empresa não configurada para Horus.")
        
    from app.integrators.horus_products import HorusProducts
    horus_client = HorusProducts(db, company_id)
    
    is_customer = current_user and current_user.type == "CUSTOMER"
    
    try:
        if is_customer:
            from app.models.customer import Customer
            customer = db.query(Customer).filter(Customer.document == current_user.document, Customer.company_id == company_id).first()
            if not customer or not customer.id_guid:
                raise HTTPException(status_code=403, detail="Cadastro de cliente incompleto para Horus.")
                
            if search_type == "SEARCH":
                if search_filter == "NOM_AUTOR":
                    search_option = "NOM_AUTOR"
                elif search_filter == "NOM_EDITORA":
                    search_option = "NOM_EDITORA"
                elif search_filter == "COD_GENERO":
                    search_option = "COD_GENERO"
                else:
                    search_option = "BARRAS_ISBN" if term.isdigit() and len(term) >= 10 else "NOM_ITEM"
            else: # PRODUCT
                search_option = "BARRAS_ISBN" if term.isdigit() and len(term) >= 10 else "COD_ITEM"
                
            # ══════════════════════════════════════════════════════════════════
            # REGRA ARQUITETURAL — PESQUISA STOREFRONT COM OCULTAR SALDO ZERADO
            # ══════════════════════════════════════════════════════════════════
            # Quando `horus_hide_zero_balance=True` na empresa (ex: Editora Compor / Grupo LE),
            # a pesquisa da Storefront (`search_type == "SEARCH"`) DEVE enviar os parâmetros
            # de filtro de Acervo (`AC_COD_EMPRESA`, `AC_COD_FILIAL`, `AC_LOCAL_ESTOQUE`)
            # em conjunto com os parâmetros de cálculo de saldo (`SD_*` já enviados pelo
            # `busca_acervo_b2b`).
            # - `SD_*`: calcula o `SALDO_DISPONIVEL` exato da empresa/filial/local.
            # - `AC_*`: restringe o resultado da busca no Horus apenas aos itens com saldo
            #   naquela unidade, impedindo que livros zerados ou de outras editoras do
            #   mesmo banco compartilhado apareçam na busca da loja.
            # ATENÇÃO: Aplicado EXCLUSIVAMENTE em `search_type == "SEARCH"` da Storefront
            # para não afetar sincronizações internas, Dropship, Intake ou Bookinfo.
            # ══════════════════════════════════════════════════════════════════
            extra_ac_params = {}
            if search_type == "SEARCH" and getattr(settings, "horus_hide_zero_balance", False):
                if getattr(settings, "horus_company", None):
                    extra_ac_params["AC_COD_EMPRESA"] = settings.horus_company
                if getattr(settings, "horus_branch", None):
                    extra_ac_params["AC_COD_FILIAL"] = settings.horus_branch
                if getattr(settings, "horus_stock_local", None):
                    extra_ac_params["AC_LOCAL_ESTOQUE"] = settings.horus_stock_local

            horus_response = await horus_client.busca_acervo_b2b(
                id_doc=company.document,
                id_guid=customer.id_guid,
                term=term,
                search_option=search_option,
                offset=skip,
                limit=limit,
                **extra_ac_params
            )
        else:
            default_guid = getattr(settings, "horus_default_b2b_guid", None) if settings else None
            if default_guid and getattr(settings, "horus_api_mode", "B2B") == "B2B":
                if search_type == "SEARCH":
                    if search_filter == "NOM_AUTOR":
                        search_option = "NOM_AUTOR"
                    elif search_filter == "NOM_EDITORA":
                        search_option = "NOM_EDITORA"
                    elif search_filter == "COD_GENERO":
                        search_option = "COD_GENERO"
                    else:
                        search_option = "BARRAS_ISBN" if term.isdigit() and len(term) >= 10 else "NOM_ITEM"
                else:
                    search_option = "BARRAS_ISBN" if term.isdigit() and len(term) >= 10 else "COD_ITEM"

                extra_ac_params = {}
                if search_type == "SEARCH" and getattr(settings, "horus_hide_zero_balance", False):
                    if getattr(settings, "horus_company", None):
                        extra_ac_params["AC_COD_EMPRESA"] = settings.horus_company
                    if getattr(settings, "horus_branch", None):
                        extra_ac_params["AC_COD_FILIAL"] = settings.horus_branch
                    if getattr(settings, "horus_stock_local", None):
                        extra_ac_params["AC_LOCAL_ESTOQUE"] = settings.horus_stock_local

                horus_response = await horus_client.busca_acervo_b2b(
                    id_doc=company.document,
                    id_guid=default_guid,
                    term=term,
                    search_option=search_option,
                    offset=skip,
                    limit=limit,
                    **extra_ac_params
                )
            else:
                if search_type == "SEARCH":
                    if search_filter == "NOM_AUTOR":
                        search_option = "NOM_AUTOR"
                    elif search_filter == "NOM_EDITORA":
                        search_option = "NOM_EDITORA"
                    else:
                        search_option = "BARRAS_ISBN" if term.isdigit() and len(term) >= 10 else "NOME"
                else: # PRODUCT
                    search_option = "BARRAS_ISBN" if term.isdigit() and len(term) >= 10 else "NOME"
                    
                horus_response = await horus_client.busca_acervo_padrao(
                    id_doc=company.document,
                    term=term,
                    search_option=search_option,
                    offset=skip,
                    limit=limit
                )
        
        if isinstance(horus_response, list) and len(horus_response) > 0 and horus_response[0].get("Falha"):
            return []
            
        horus_items = horus_response if isinstance(horus_response, list) else []
        # Deduplica ISBNs repetidos no Horus preservando sempre o registro de MAIOR saldo disponível
        horus_items = _dedupe_horus_products_by_isbn(horus_items)
        
        mapped_items = []
        allow_backorder = settings.allow_backorder if settings else False
        hide_zero_in_search = (search_type == "SEARCH" and bool(getattr(settings, "horus_hide_zero_balance", False)))

        # Regra de negócio: desconto Cronuz no B2B Horus
        # Ativo quando: cliente logado + modo Horus B2B + flag horus_use_cronuz_discount=True
        use_cronuz_discount = (
            is_customer
            and getattr(settings, "horus_api_mode", "") == "B2B"
            and getattr(settings, "horus_use_cronuz_discount", False)
        )
        customer_discount_pct = 0.0
        if use_cronuz_discount and is_customer:
            # customer já foi carregado acima para obter id_guid
            if customer and customer.discount and customer.discount > 0:
                customer_discount_pct = float(customer.discount)

        for item in horus_items:
            if hide_zero_in_search:
                try:
                    raw_saldo = item.get("SALDO_DISPONIVEL", 0)
                    saldo_val = int(float(str(raw_saldo or 0).replace(",", ".")))
                except (ValueError, TypeError):
                    saldo_val = 0
                if saldo_val <= 0:
                    continue

            mapped_item = map_horus_product(
                item, company_id, allow_backorder,
                customer_discount_pct=customer_discount_pct,
                use_cronuz_discount=use_cronuz_discount
            )
            mapped_items.append(mapped_item)
            
        return mapped_items
    except Exception as e:
        print(f"Horus Fetch Error: {e}")
        return []
    finally:
        await horus_client.close()


@router.get("/search", response_model=dict)
async def search_storefront(
    q: str = Query(..., min_length=1),
    filter: str = Query("default"),
    skip: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=100),
    company_id_param: int = Query(None, alias="company_id"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_optional)
):
    from sqlalchemy import or_
    from app.models.catalog_support import Brand
    from app.models.company_settings import CompanySettings
    from app.schemas.product import ProductResponse
    from app.models.company import Company

    company_id = company_id_param or 1
    if current_user and getattr(current_user, "company_id", None):
         company_id = current_user.company_id

    # Check if this company has Horus enabled
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    
    if settings and settings.horus_enabled:
        try:
            mapped_items = await _fetch_from_horus_storefront(db, company_id, current_user, q, "SEARCH", skip, limit, settings, filter)
            return {
                "items": mapped_items,
                "total": skip + len(mapped_items),
                "page": (skip // limit) + 1,
                "pages": ((skip // limit) + 1) if len(mapped_items) < limit else ((skip // limit) + 2)
            }
        except HTTPException:
            return {"items": [], "total": 0, "page": 1, "pages": 0}

    # Local Database Search Path
    query = db.query(Product).outerjoin(Brand, Product.brand_id == Brand.id).filter(
        Product.company_id == company_id,
        Product.status == "ACTIVE"
    )

    search_filter = f"%{q}%"
    query = query.filter(
        or_(
            Product.name.ilike(search_filter),
            Product.ean_gtin.ilike(search_filter),
            Product.sku.ilike(search_filter),
            Product.brand.ilike(search_filter),
            Brand.name.ilike(search_filter)
        )
    )

    total = query.count()
    products = query.order_by(Product.name.asc()).offset(skip).limit(limit).all()

    allow_backorder = settings.allow_backorder if settings else False
    for p in products:
        allow, label = calculate_product_availability(p.stock_quantity, None, getattr(p, "is_pre_sale", False), getattr(p, "is_out_of_print", False), allow_backorder)
        setattr(p, "allow_purchase", allow)
        setattr(p, "stock_status_label", label)

    return {
        "items": [ProductResponse.model_validate(p) for p in products],
        "total": total,
        "page": (skip // limit) + 1,
        "pages": (total + limit - 1) // limit
    }

@router.get("/product/{id_or_isbn}", response_model=dict)
async def get_storefront_product(
    id_or_isbn: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_optional)
):
    from sqlalchemy import or_
    from app.models.catalog_support import Brand
    from app.models.company_settings import CompanySettings
    from app.schemas.product import ProductResponse
    from app.models.company import Company

    company_id = 1
    if current_user and getattr(current_user, "company_id", None):
         company_id = current_user.company_id

    # Check if this company has Horus enabled
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    
    if settings and settings.horus_enabled:
        mapped_items = await _fetch_from_horus_storefront(db, company_id, current_user, id_or_isbn, "PRODUCT", 0, 1, settings)
        if not mapped_items:
            raise HTTPException(status_code=404, detail="Produto não encontrado no Horus.")
        return mapped_items[0]

    # Local Database Search Path
    query = db.query(Product).outerjoin(Brand, Product.brand_id == Brand.id).filter(
        Product.company_id == company_id,
        Product.status == "ACTIVE"
    )

    if id_or_isbn.isdigit():
        # First try exact ID, then EAN
        query = query.filter(or_(Product.id == int(id_or_isbn), Product.ean_gtin == id_or_isbn))
    else:
        query = query.filter(Product.sku == id_or_isbn)

    product = query.first()
    if not product:
        raise HTTPException(status_code=404, detail="Produto não encontrado.")
        
    allow_backorder = settings.allow_backorder if settings else False
    allow, label = calculate_product_availability(product.stock_quantity, None, getattr(product, "is_pre_sale", False), getattr(product, "is_out_of_print", False), allow_backorder)
    setattr(product, "allow_purchase", allow)
    setattr(product, "stock_status_label", label)
        
    return ProductResponse.model_validate(product).model_dump()

@router.get("/customer/me", response_model=dict)
def get_storefront_customer_me(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.customer import Customer
    
    if current_user.type != "CUSTOMER":
        raise HTTPException(status_code=403, detail="Apenas clientes podem acessar esta rota do storefront.")

    # We match the customer based on document or email
    customer = db.query(Customer).filter(
        Customer.company_id == current_user.company_id,
        (Customer.document == current_user.document) | (Customer.email == current_user.email)
    ).first()

    if not customer:
        raise HTTPException(status_code=404, detail="Cadastro de cliente não encontrado.")

    from app.schemas.customer import Customer as CustomerSchema
    return CustomerSchema.model_validate(customer).model_dump()


def _get_or_create_cart(db: Session, company_id: int, customer_document: str) -> Order:
    from app.models.customer import Customer
    customer = db.query(Customer).filter(
        Customer.company_id == company_id,
        Customer.document == customer_document
    ).first()
    
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente não encontrado no sistema.")
        
    order = db.query(Order).filter(
        Order.company_id == company_id,
        Order.customer_id == customer.id,
        Order.status == "NEW"
    ).order_by(Order.created_at.desc()).first()
    
    if not order:
        order = Order(
            company_id=company_id,
            customer_id=customer.id,
            status="NEW",
            origin="store",
            subtotal=0,
            discount=0,
            total=0
        )
        db.add(order)
        db.commit()
        db.refresh(order)
        
    return order


@router.get("/cart", response_model=OrderResponse)
def get_cart(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != "CUSTOMER":
        raise HTTPException(status_code=403, detail="Acesso restrito a clientes.")
        
    cart = _get_or_create_cart(db, current_user.company_id, current_user.document)
    return OrderResponse.model_validate(cart)


@router.post("/cart/items", response_model=OrderResponse)
def add_or_update_cart_item(
    item_data: OrderItemCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != "CUSTOMER":
        raise HTTPException(status_code=403, detail="Acesso restrito a clientes.")
        
    cart = _get_or_create_cart(db, current_user.company_id, current_user.document)
    
    # Check if item already exists in cart based on ean_isbn or sku or product_id
    existing_item = None
    for item in cart.items:
        if item_data.ean_isbn and item.ean_isbn == item_data.ean_isbn:
            existing_item = item
            break
        elif item_data.sku and item.sku == item_data.sku:
            existing_item = item
            break
        elif item_data.product_id and item.product_id == item_data.product_id:
            existing_item = item
            break
    if existing_item:
        if item_data.quantity <= 0 or item_data.unit_price <= 0:
            db.delete(existing_item)
        else:
            existing_item.quantity = item_data.quantity
            existing_item.quantity_requested = item_data.quantity
            existing_item.unit_price = item_data.unit_price
            existing_item.total_price = item_data.quantity * item_data.unit_price
    else:
        if item_data.quantity > 0 and item_data.unit_price > 0:
            # Prevent Foreign Key constraint violations if product_id is an external Horus ID
            from app.models.product import Product
            actual_product_id = None
            if item_data.product_id:
                 local_prod = db.query(Product).filter(Product.id == item_data.product_id).first()
                 if local_prod:
                     actual_product_id = local_prod.id

            new_item = OrderItem(
                order_id=cart.id,
                product_id=actual_product_id,
                ean_isbn=item_data.ean_isbn,
                sku=item_data.sku,
                name=item_data.name,
                brand=item_data.brand,
                quantity=item_data.quantity,
                quantity_requested=item_data.quantity,
                unit_price=item_data.unit_price,
                total_price=item_data.quantity * item_data.unit_price
            )
            db.add(new_item)
        
    db.commit()
    db.refresh(cart)
    
    # Recalculate totals
    subtotal = sum(i.total_price for i in cart.items)
    cart.subtotal = subtotal
    cart.total = subtotal - (cart.discount or 0.0)
    db.commit()
    db.refresh(cart)
    
    return OrderResponse.model_validate(cart)


@router.delete("/cart/items/{item_id}", response_model=OrderResponse)
def remove_cart_item(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != "CUSTOMER":
        raise HTTPException(status_code=403, detail="Acesso restrito a clientes.")
        
    cart = _get_or_create_cart(db, current_user.company_id, current_user.document)
    
    item_to_remove = next((item for item in cart.items if item.id == item_id), None)
    
    if not item_to_remove:
        raise HTTPException(status_code=404, detail="Item não encontrado no carrinho.")
        
    db.delete(item_to_remove)
    db.commit()
    db.refresh(cart)
    
    # Recalculate totals
    subtotal = sum(i.total_price for i in cart.items)
    cart.subtotal = subtotal
    cart.total = subtotal - (cart.discount or 0.0)
    db.commit()
    db.refresh(cart)
    
    return OrderResponse.model_validate(cart)

@router.get("/cart/validate_stock")
async def validate_cart_stock(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.company_settings import CompanySettings
    from app.models.company import Company
    from app.models.customer import Customer
    from app.models.product import Product
    from app.integrators.horus_products import HorusProducts

    cart = _get_or_create_cart(db, current_user.company_id, current_user.document)
    if not cart.items:
        return {"out_of_stock": []}

    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    if not settings or not settings.horus_enabled:
        return {"out_of_stock": []}

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    customer = db.query(Customer).filter(Customer.id == cart.customer_id).first()
    
    if not customer or not customer.id_guid:
        return {"out_of_stock": []}

    allow_backorder = settings.allow_backorder
    max_backorder_qty = settings.max_backorder_qty

    horus_products_client = HorusProducts(db, current_user.company_id)
    out_of_stock_msgs = []
    
    try:
        isbns_to_check = [{"BARRAS_ISBN": item.ean_isbn or item.sku} for item in cart.items]
        if isbns_to_check:
            stock_data = await horus_products_client.busca_acervo_b2b(
                id_doc=company.document,
                id_guid=customer.id_guid,
                isbns=isbns_to_check
            )
            
            preferred_skus = {
                _normalize_isbn_key(it.ean_isbn or it.sku): str(it.sku or "").strip()
                for it in cart.items
                if (it.ean_isbn or it.sku)
            }
            best_by_isbn = _pick_best_horus_items_by_isbn(stock_data, preferred_skus=preferred_skus)

            for item in cart.items:
                key = _normalize_isbn_key(item.ean_isbn or item.sku)
                local_prod = None
                if item.product_id:
                    local_prod = db.query(Product).filter(Product.id == item.product_id).first()
                
                is_oop = local_prod.is_out_of_print if local_prod else False
                is_pre = local_prod.is_pre_sale if local_prod else False

                horus_node = best_by_isbn.get(key) or {"saldo": 0.0, "situacao": ""}
                available = int(horus_node["saldo"])
                situacao = horus_node["situacao"]
                if situacao in ("ES", "FC", "FE"):
                    is_oop = True
                elif situacao == "IP":
                    is_pre = True
                
                requested = item.quantity
                allowed = True
                status_label = "DISPONÍVEL"
                msg = ""

                # 1. Pre-sale
                if situacao == "IP" or is_pre:
                    status_label = "PRÉ-VENDA"
                    allowed = True
                    msg = "Item em pré-venda."
                
                # 2. Out of print -> cannot be backordered
                elif is_oop:
                    if requested > available:
                        status_label = "ESGOTADA"
                        allowed = False
                        msg = f"Item esgotado no editor/fornecedor. Saldo disponível: {available}."
                    else:
                        status_label = "DISPONÍVEL"
                        allowed = True
                
                # 3. Regular items
                else:
                    if requested <= available:
                        status_label = "DISPONÍVEL"
                        allowed = True
                    else:
                        # Missing stock context
                        if allow_backorder:
                            backorder_needed = requested - available
                            if max_backorder_qty > 0 and backorder_needed > max_backorder_qty:
                                status_label = "ERRO_LIMITE_ENCOMENDA"
                                allowed = False
                                msg = f"Limite de encomenda excedido. (Máx: {max_backorder_qty} un). Reduza a quantidade."
                            else:
                                if available > 0:
                                    status_label = f"{available} DISPONÍVEL / {backorder_needed} ENCOMENDA"
                                else:
                                    status_label = "ENCOMENDA"
                                allowed = True
                                msg = "Parte ou total do pedido será processado como encomenda."
                        else:
                            status_label = "SEM ESTOQUE"
                            allowed = False
                            msg = f"Estoque insuficiente. Saldo disponível: {available}."

                if not allowed or status_label != "DISPONÍVEL":
                    out_of_stock_msgs.append({
                        "id": getattr(item, 'id', None),
                        "product_id": item.product_id,
                        "isbn": key,
                        "name": item.name,
                        "requested": requested,
                        "available": available,
                        "label": status_label,
                        "message": msg,
                        "allowed": allowed
                    })
    except Exception as e:
        print(f"Error validating cart stock on checkout page: {e}")
    finally:
        await horus_products_client.close()

    return {"out_of_stock": out_of_stock_msgs}


@router.post("/cart/checkout", response_model=dict)
async def checkout_cart(
    payload: CheckoutRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.company_settings import CompanySettings
    from app.models.company import Company
    
    if current_user.type != "CUSTOMER":
        raise HTTPException(status_code=403, detail="Acesso restrito a clientes.")
        
    cart = _get_or_create_cart(db, current_user.company_id, current_user.document)
    
    if not cart.items:
        raise HTTPException(status_code=400, detail="O carrinho está vazio.")
        
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    from app.models.customer import Customer
    customer = db.query(Customer).filter(Customer.id == cart.customer_id).first()
    
    # Send to Horus Flow
    if settings and settings.horus_enabled:
        from app.integrators.horus_orders import HorusOrders
        
        if not customer or not customer.id_guid:
            raise HTTPException(status_code=400, detail="Cliente não sincronizado com o Horus.")
            
        horus_client = HorusOrders(db, current_user.company_id)

        # 0.0 Consolida eventuais linhas duplicadas de mesmo ISBN dentro do próprio carrinho
        seen_cart_items: Dict[str, OrderItem] = {}
        duplicate_cart_rows: List[OrderItem] = []
        for c_item in list(cart.items):
            c_key = _normalize_isbn_key(c_item.ean_isbn or c_item.sku)
            if not c_key:
                continue
            if c_key in seen_cart_items:
                primary = seen_cart_items[c_key]
                primary.quantity = int(primary.quantity or 0) + int(c_item.quantity or 0)
                primary.quantity_requested = primary.quantity
                primary.total_price = primary.quantity * (primary.unit_price or 0.0)
                duplicate_cart_rows.append(c_item)
            else:
                seen_cart_items[c_key] = c_item
        if duplicate_cart_rows:
            for dup_row in duplicate_cart_rows:
                db.delete(dup_row)
            db.commit()
            db.refresh(cart)

        # 0. Validate Stock Before Checkout (resolvendo ISBN duplicado pelo item de MAIOR SALDO)
        from app.integrators.horus_products import HorusProducts
        horus_products_client = HorusProducts(db, current_user.company_id)
        best_by_isbn: Dict[str, Dict[str, Any]] = {}
        
        try:
            isbns_to_check = [{"BARRAS_ISBN": item.ean_isbn or item.sku} for item in cart.items]
            if isbns_to_check:
                log.info(f"[StorefrontCheckout] Pedido #{cart.id}: validando {len(isbns_to_check)} ISBN(s) no Horus")
                stock_data = await horus_products_client.busca_acervo_b2b(
                    id_doc=company.document,
                    id_guid=customer.id_guid,
                    isbns=isbns_to_check
                )
                
                if stock_data and isinstance(stock_data, list):
                    preferred_skus = {
                        _normalize_isbn_key(it.ean_isbn or it.sku): str(it.sku or "").strip()
                        for it in cart.items
                        if (it.ean_isbn or it.sku)
                    }
                    best_by_isbn = _pick_best_horus_items_by_isbn(stock_data, preferred_skus=preferred_skus)

                    for isbn_k, info in best_by_isbn.items():
                        if info.get("duplicate_count", 1) > 1:
                            log.info(
                                f"[StorefrontCheckout] Pedido #{cart.id}: ISBN duplicado {isbn_k} "
                                f"({info['duplicate_count']} cadastros no Horus) -> selecionado COD_ITEM={info['cod_item']} "
                                f"com maior saldo={info['saldo']}"
                            )

                    # Validate cart requirements and auto-adjust respecting company business rules
                    allow_backorder = settings.allow_backorder if settings else False
                    max_backorder_qty = settings.max_backorder_qty if settings else 0
                    
                    items_to_remove = []
                    for item in cart.items:
                        key = _normalize_isbn_key(item.ean_isbn or item.sku)
                        local_prod = None
                        if item.product_id:
                            from app.models.product import Product
                            local_prod = db.query(Product).filter(Product.id == item.product_id).first()
                        
                        best_node = best_by_isbn.get(key)
                        available = float(best_node["saldo"]) if best_node else 0.0
                        situacao = str(best_node.get("situacao") or "").upper() if best_node else ""

                        # Atualiza o SKU para o COD_ITEM vencedor (maior saldo) quando houver duplicidade no Horus
                        if best_node and best_node.get("cod_item"):
                            if best_node.get("duplicate_count", 1) > 1 or not item.sku:
                                item.sku = best_node["cod_item"]

                        is_oop = (local_prod.is_out_of_print if local_prod else False) or (situacao in ("ES", "FC", "FE"))
                        is_pre = (local_prod.is_pre_sale if local_prod else False) or (situacao == "IP")
                        
                        # Determine if adjustment is needed based on available
                        allowed = True
                        if is_oop:
                            if item.quantity > available:
                                allowed = False
                        elif not is_pre:
                            if item.quantity > available:
                                if allow_backorder:
                                    backorder_needed = item.quantity - available
                                    if max_backorder_qty > 0 and backorder_needed > max_backorder_qty:
                                        allowed = False
                                else:
                                    allowed = False
                                    
                        if item.unit_price is None or item.unit_price <= 0:
                            if item not in items_to_remove:
                                items_to_remove.append(item)
                            continue
                            
                        if not allowed:
                            if available > 0:
                                # Adjust to remaining stock
                                item.quantity = int(available)
                                item.quantity_requested = int(available)
                                item.total_price = item.quantity * item.unit_price
                            else:
                                if item not in items_to_remove:
                                    items_to_remove.append(item)
                                
                    if items_to_remove:
                        for it in items_to_remove:
                            db.delete(it)
                    
                    db.commit()
                    db.refresh(cart)
                    
                    # Recalculate totals after adjustments
                    subtotal = sum(i.total_price for i in cart.items)
                    cart.subtotal = subtotal
                    cart.total = subtotal - (cart.discount or 0.0)
                    db.commit()
                    db.refresh(cart)
                    
                    if not cart.items:
                        raise HTTPException(status_code=400, detail="Todos os itens do seu carrinho estavam sem estoque e não permitiam encomenda. O pedido foi esvaziado automaticamente.")
        except HTTPException:
            raise
        except Exception as e:
            log.warning(f"[StorefrontCheckout] Aviso ao validar estoque no Horus para pedido #{cart.id}: {e}")
        finally:
            await horus_products_client.close()
        
        try:
            # 1. Start or Recover Order in Horus (Idempotência + Recuperação de COD_PEDIDO_ORIGEM existente)
            cart.type_order = payload.type_order
            user_provided_ref = bool(payload.customer_order_ref and payload.customer_order_ref.strip())
            if user_provided_ref:
                cart.customer_order_ref = payload.customer_order_ref.strip().upper()
            
            origem: Any = cart.customer_order_ref if cart.customer_order_ref else cart.id
            obs_text = (
                f"B2B PEDIDO {cart.id} - MEU PEDIDO: {cart.customer_order_ref}"
                if cart.customer_order_ref
                else f"B2B PEDIDO {cart.id}"
            )

            horus_ped_venda: Optional[str] = str(cart.horus_pedido_venda).strip() if cart.horus_pedido_venda else None
            existing_horus_order: Optional[Dict[str, Any]] = None
            reconciling_existing_order = False
            editable_statuses = {"", "NOV", "LAP"}

            if horus_ped_venda:
                log.info(
                    f"[StorefrontCheckout] Pedido #{cart.id} já possui horus_pedido_venda={horus_ped_venda}. "
                    f"Verificando status no Horus para reconciliar itens faltantes."
                )
                try:
                    found = await horus_client.get_order(
                        id_doc=customer.document,
                        id_guid=customer.id_guid,
                        cnpj_destino=company.document,
                        cod_pedido_origem=origem,
                        cod_ped_venda=horus_ped_venda,
                    )
                    if isinstance(found, dict) and found.get("COD_PED_VENDA"):
                        existing_horus_order = found
                        reconciling_existing_order = True
                except Exception as e_chk:
                    log.warning(f"[StorefrontCheckout] Erro ao consultar pedido existente #{horus_ped_venda}: {e_chk}")
                    reconciling_existing_order = True
            else:
                duplicate_origin_detected = False
                send_err_msg = ""
                try:
                    order_res = await horus_client.send_order(
                        id_doc=customer.document,
                        id_guid=customer.id_guid,
                        cnpj_destino=company.document,
                        cod_pedido_origem=origem,
                        type_order=cart.type_order,
                        obs=obs_text,
                    )
                    if order_res.get("error"):
                        send_err_msg = str(order_res.get("msg") or "")
                        if _is_horus_duplicate_origin_error(send_err_msg):
                            duplicate_origin_detected = True
                        else:
                            log.error(f"[StorefrontCheckout] InsPedidoVenda erro pedido #{cart.id}: {send_err_msg}")
                            raise HTTPException(status_code=400, detail=_format_clean_checkout_error(send_err_msg))
                    else:
                        raw_cod = order_res.get("COD_PED_VENDA")
                        horus_ped_venda = str(raw_cod).strip() if raw_cod else None
                        # CHECKPOINT IMEDIATO: grava horus_pedido_venda antes de enviar itens!
                        if horus_ped_venda:
                            cart.horus_pedido_venda = horus_ped_venda
                            db.commit()
                except HTTPException:
                    raise
                except Exception as e_send:
                    send_err_msg = str(e_send)
                    if _is_horus_duplicate_origin_error(send_err_msg):
                        duplicate_origin_detected = True
                    else:
                        raise

                # Recuperação automática quando COD_PEDIDO_ORIGEM já existe no Horus
                if duplicate_origin_detected:
                    log.warning(
                        f"[StorefrontCheckout] Pedido #{cart.id}: COD_PEDIDO_ORIGEM={origem} já existe no Horus. "
                        f"Buscando pedido existente para sincronizar itens faltantes."
                    )
                    found = await horus_client.get_order(
                        id_doc=customer.document,
                        id_guid=customer.id_guid,
                        cnpj_destino=company.document,
                        cod_pedido_origem=origem,
                    )
                    found_status = ""
                    if isinstance(found, dict) and found.get("COD_PED_VENDA"):
                        found_status = str(found.get("STATUS_PEDIDO_VENDA") or "").strip().upper()

                    if isinstance(found, dict) and found.get("COD_PED_VENDA") and found_status in editable_statuses:
                        # Pedido ainda em aberto (NOV/LAP): adota o pedido existente e atualiza itens faltantes!
                        existing_horus_order = found
                        horus_ped_venda = str(found["COD_PED_VENDA"]).strip()
                        cart.horus_pedido_venda = horus_ped_venda
                        db.commit()
                        reconciling_existing_order = True
                        log.info(
                            f"[StorefrontCheckout] Pedido #{cart.id} vinculado ao pedido aberto existente "
                            f"COD_PED_VENDA={horus_ped_venda} (status={found_status or 'NOV'}). Sincronizando itens."
                        )
                    else:
                        # Pedido encontrado no Horus já está encerrado/em andamento (FAT/LEX/IMP/CON/LFT/CAN).
                        # Avalia DIA E HORÁRIO para distinguir tentativa recente deste carrinho vs pedido antigo!
                        is_same_recent, h_order_dt = _is_horus_order_same_recent_attempt(found, cart)
                        found_cod_ped = str(found.get("COD_PED_VENDA")).strip() if isinstance(found, dict) and found.get("COD_PED_VENDA") else ""
                        nf_info = found.get("NOTA_FISCAL") if isinstance(found, dict) and isinstance(found.get("NOTA_FISCAL"), dict) else {}
                        nf_number = str(nf_info.get("NRO_NOTA_FISCAL") or "").strip() or None
                        date_br_str = h_order_dt.strftime("%d/%m/%Y às %H:%M") if h_order_dt else None

                        if is_same_recent and found_status in ("FAT", "LEX", "IMP", "CON", "LFT"):
                            # É o MESMO pedido recente que já entrou em faturamento/separação no Horus!
                            # NUNCA alterar o pedido faturado nem duplicar itens que já foram no 1º pedido!
                            horus_items_for_diff: Optional[List[Dict[str, Any]]] = None
                            if found_cod_ped:
                                try:
                                    hi_res = await horus_client.get_order_items(found_cod_ped)
                                    if isinstance(hi_res, list) and len(hi_res) > 0 and isinstance(hi_res[0], dict) and not hi_res[0].get("Falha"):
                                        horus_items_for_diff = hi_res
                                except Exception as e_diff_hi:
                                    log.warning(
                                        f"[StorefrontCheckout] Busca_ItensPedidosVenda indisponível p/ #{found_cod_ped} "
                                        f"(usando fallback NOTA_FISCAL.ITENS se disponível): {e_diff_hi}"
                                    )

                            items_verified, qty_by_cod, qty_by_isbn = _extract_existing_horus_item_quantities(
                                found, horus_items_for_diff
                            )

                            status_mapped_local = "INVOICED" if found_status == "FAT" else "DISPATCH"
                            existing_summary = {
                                "cod_ped_venda": found_cod_ped,
                                "status": found_status,
                                "status_label": _horus_status_label_pt(found_status),
                                "date_br": date_br_str,
                                "nf_number": nf_number,
                            }

                            if not items_verified:
                                # Pedido recente já está em separação (LEX/LFT/CON/IMP) sem NF ainda e
                                # não foi possível listar os itens no Horus -> bloqueia duplicidade às cegas!
                                cart.horus_pedido_venda = found_cod_ped
                                cart.status = status_mapped_local
                                cart.confirmed_at = cart.confirmed_at or datetime.utcnow()
                                db.commit()
                                return {
                                    "status": "ALREADY_IN_PROGRESS",
                                    "message": (
                                        f"Seu pedido já foi recebido anteriormente"
                                        f"{f' em {date_br_str}' if date_br_str else ''} "
                                        f"(Pedido #{found_cod_ped} — {_horus_status_label_pt(found_status)}). "
                                        f"Para evitar duplicidade, acompanhe-o em 'Meus Pedidos' ou fale com nosso atendimento."
                                    ),
                                    "order_id": cart.id,
                                    "horus_id": found_cod_ped,
                                    "existing_order": existing_summary,
                                }

                            already_sent_items, comp_entries = _compute_complementary_split(
                                list(cart.items), qty_by_cod, qty_by_isbn, best_by_isbn=best_by_isbn
                            )

                            if len(comp_entries) == 0:
                                # 100% dos itens do carrinho já foram atendidos/faturados no 1º pedido!
                                cart.horus_pedido_venda = found_cod_ped
                                cart.status = status_mapped_local
                                cart.confirmed_at = cart.confirmed_at or datetime.utcnow()
                                if nf_info.get("XML_Base64"):
                                    cart.invoice_xml = nf_info["XML_Base64"]
                                db.commit()
                                return {
                                    "status": "ALREADY_PROCESSED",
                                    "message": (
                                        f"Todos os itens deste carrinho já foram processados no Pedido #{found_cod_ped}"
                                        f"{f' (NF {nf_number})' if nf_number else ''}"
                                        f"{f' em {date_br_str}' if date_br_str else ''}. "
                                        f"Nenhum pedido duplicado foi gerado."
                                    ),
                                    "order_id": cart.id,
                                    "horus_id": found_cod_ped,
                                    "existing_order": existing_summary,
                                    "already_sent_items": already_sent_items,
                                }

                            comp_total = round(sum(c["total_price"] for c in comp_entries), 2)

                            # OPÇÃO 1: Pede confirmação explícita do cliente listando o que já foi no 1º pedido
                            # e estritamente os itens complementares que faltaram!
                            if not payload.confirm_complementary:
                                return {
                                    "status": "NEEDS_COMPLEMENTARY_CONFIRMATION",
                                    "message": (
                                        f"Identificamos que parte deste pedido já está em andamento/faturada "
                                        f"(Pedido #{found_cod_ped}"
                                        f"{f' • NF {nf_number}' if nf_number else ''}"
                                        f"{f' • {date_br_str}' if date_br_str else ''}). "
                                        f"Confirme abaixo para enviar apenas os itens complementares que não entraram no primeiro pedido."
                                    ),
                                    "order_id": cart.id,
                                    "existing_order": existing_summary,
                                    "already_sent_items": already_sent_items,
                                    "complementary_items": [
                                        {
                                            "name": c["name"],
                                            "isbn": c["isbn"],
                                            "sku": c["sku"],
                                            "qty_complementary": c["qty_complementary"],
                                            "unit_price": c["unit_price"],
                                            "total_price": c["total_price"],
                                        }
                                        for c in comp_entries
                                    ],
                                    "complementary_total": comp_total,
                                }

                            # Cliente CONFIRMOU envio complementar:
                            # 1. Fecha o pedido original (#cart.id) espelhando o pedido já faturado/em andamento no Horus
                            original_cart_id = cart.id
                            cart.horus_pedido_venda = found_cod_ped
                            cart.status = status_mapped_local
                            cart.confirmed_at = cart.confirmed_at or datetime.utcnow()
                            if nf_info.get("XML_Base64"):
                                cart.invoice_xml = nf_info["XML_Base64"]

                            # 2. Cria um novo pedido limpo no Cronuz contendo ESTRITAMENTE os itens complementares
                            comp_order = Order(
                                company_id=cart.company_id,
                                customer_id=cart.customer_id,
                                status="NEW",
                                origin=cart.origin or "store",
                                type_order=cart.type_order,
                                subtotal=comp_total,
                                discount=0.0,
                                total=comp_total,
                            )
                            db.add(comp_order)
                            db.flush()

                            for c_entry in comp_entries:
                                src_it = c_entry["item"]
                                db.add(OrderItem(
                                    order_id=comp_order.id,
                                    product_id=src_it.product_id,
                                    ean_isbn=src_it.ean_isbn,
                                    sku=c_entry["sku"] or src_it.sku,
                                    name=src_it.name,
                                    brand=src_it.brand,
                                    quantity=c_entry["qty_complementary"],
                                    quantity_requested=c_entry["qty_complementary"],
                                    unit_price=c_entry["unit_price"],
                                    total_price=c_entry["total_price"],
                                ))
                            db.commit()
                            db.refresh(comp_order)

                            # Troca o alvo do envio para o novo pedido complementar (COD_PEDIDO_ORIGEM = "{orig}-C1")
                            cart = comp_order
                            created_comp = False
                            for rev in range(1, 10):
                                comp_origem = f"{original_cart_id}-C{rev}"
                                comp_obs = f"COMPLEMENTO B2B PEDIDO {original_cart_id} (PED. HORUS {found_cod_ped})"
                                try:
                                    rev_res = await horus_client.send_order(
                                        id_doc=customer.document,
                                        id_guid=customer.id_guid,
                                        cnpj_destino=company.document,
                                        cod_pedido_origem=comp_origem,
                                        type_order=cart.type_order,
                                        obs=comp_obs,
                                    )
                                    if not rev_res.get("error") and rev_res.get("COD_PED_VENDA"):
                                        origem = comp_origem
                                        cart.customer_order_ref = comp_origem
                                        horus_ped_venda = str(rev_res["COD_PED_VENDA"]).strip()
                                        cart.horus_pedido_venda = horus_ped_venda
                                        db.commit()
                                        created_comp = True
                                        log.info(
                                            f"[StorefrontCheckout] Pedido complementar #{cart.id} criado p/ pedido original "
                                            f"#{original_cart_id} (Horus #{found_cod_ped}) -> COD_PEDIDO_ORIGEM={comp_origem}, "
                                            f"COD_PED_VENDA={horus_ped_venda}, {len(comp_entries)} item(ns) complementares."
                                        )
                                        break
                                    if not _is_horus_duplicate_origin_error(rev_res.get("msg")):
                                        raise HTTPException(status_code=400, detail=_format_clean_checkout_error(rev_res.get("msg")))
                                except HTTPException:
                                    raise
                                except Exception as e_comp:
                                    if _is_horus_duplicate_origin_error(str(e_comp)):
                                        continue
                                    raise

                            if not created_comp:
                                raise HTTPException(
                                    status_code=400,
                                    detail="Não foi possível criar a referência do pedido complementar. Tente novamente ou informe um número em 'Meu Pedido'.",
                                )
                        else:
                            # Pedido anterior no Horus é ANTIGO (fora da janela/anterior ao carrinho) OU foi CANCELADO (CAN).
                            # Não faz sentido misturar como complementar: gera revisão automática ou orienta ref manual.
                            if user_provided_ref:
                                date_hint = f" de {date_br_str}" if date_br_str else ""
                                cod_info = f" (Pedido #{found_cod_ped}{date_hint})" if found_cod_ped else ""
                                raise HTTPException(
                                    status_code=400,
                                    detail=(
                                        f"O número de referência '{origem}' já foi utilizado em um pedido anterior{cod_info}. "
                                        f"Informe outro número em 'Meu Pedido' ou deixe em branco para finalizar."
                                    ),
                                )

                            created_with_revision = False
                            for rev in range(1, 10):
                                rev_origem = f"{cart.id}-R{rev}"
                                rev_obs = f"B2B PEDIDO {cart.id} (REV {rev})"
                                try:
                                    rev_res = await horus_client.send_order(
                                        id_doc=customer.document,
                                        id_guid=customer.id_guid,
                                        cnpj_destino=company.document,
                                        cod_pedido_origem=rev_origem,
                                        type_order=cart.type_order,
                                        obs=rev_obs,
                                    )
                                    if not rev_res.get("error") and rev_res.get("COD_PED_VENDA"):
                                        origem = rev_origem
                                        cart.customer_order_ref = rev_origem
                                        horus_ped_venda = str(rev_res["COD_PED_VENDA"]).strip()
                                        cart.horus_pedido_venda = horus_ped_venda
                                        db.commit()
                                        created_with_revision = True
                                        log.info(
                                            f"[StorefrontCheckout] Pedido #{cart.id}: colisão com pedido antigo/cancelado "
                                            f"(status={found_status}, data={date_br_str}). Criado com COD_PEDIDO_ORIGEM={rev_origem} -> COD_PED_VENDA={horus_ped_venda}."
                                        )
                                        break
                                    if not _is_horus_duplicate_origin_error(rev_res.get("msg")):
                                        raise HTTPException(status_code=400, detail=_format_clean_checkout_error(rev_res.get("msg")))
                                except HTTPException:
                                    raise
                                except Exception as e_rev:
                                    if _is_horus_duplicate_origin_error(str(e_rev)):
                                        continue
                                    raise

                            if not created_with_revision:
                                raise HTTPException(
                                    status_code=400,
                                    detail="Não foi possível gerar uma referência disponível para o pedido. Informe um número em 'Meu Pedido' e tente novamente.",
                                )

            # Se o pedido já existente vinculado ao carrinho estava fechado no Horus (FAT/LEX/etc.)
            existing_status = str((existing_horus_order or {}).get("STATUS_PEDIDO_VENDA") or "").strip().upper()
            if reconciling_existing_order and existing_status and existing_status not in editable_statuses:
                log.info(
                    f"[StorefrontCheckout] Pedido #{cart.id} (Horus #{horus_ped_venda}) já está em status={existing_status}. "
                    f"Finalizando localmente sem alterar itens no ERP."
                )
                items_to_send: List[OrderItem] = []
            else:
                # 2. Reconciliação de Itens (envia apenas os faltantes ou sincroniza 100% com o portal)
                items_to_send = list(cart.items)
                if reconciling_existing_order and horus_ped_venda:
                    horus_items_loaded = False
                    horus_existing_items: List[Dict[str, Any]] = []
                    try:
                        h_items_res = await horus_client.get_order_items(horus_ped_venda)
                        if isinstance(h_items_res, list):
                            if len(h_items_res) == 0:
                                horus_items_loaded = True
                            elif isinstance(h_items_res[0], dict) and not h_items_res[0].get("Falha"):
                                horus_existing_items = h_items_res
                                horus_items_loaded = True
                    except Exception as e_hi:
                        log.warning(
                            f"[StorefrontCheckout] Busca_ItensPedidosVenda indisponível p/ pedido Horus #{horus_ped_venda}: {e_hi}"
                        )

                    if horus_items_loaded:
                        # Mapeia itens existentes no Horus por ISBN normalizado e por COD_ITEM
                        horus_by_isbn: Dict[str, int] = {}
                        horus_by_cod: Dict[str, int] = {}
                        for hi in horus_existing_items:
                            h_isbn = _normalize_isbn_key(
                                hi.get("COD_BARRA_ITEM") or hi.get("COD_BARRA_ITEM_ALT") or hi.get("COD_ISBN_ITEM") or hi.get("BARRAS_ISBN")
                            )
                            h_cod = str(hi.get("COD_ITEM") or "").strip()
                            raw_q = hi.get("QTD_PEDIDA") if hi.get("QTD_PEDIDA") is not None else hi.get("QT_PEDIDA", 0)
                            try:
                                h_qty = int(float(str(raw_q).replace(",", ".")))
                            except (ValueError, TypeError):
                                h_qty = 0
                            if h_isbn:
                                horus_by_isbn[h_isbn] = horus_by_isbn.get(h_isbn, 0) + h_qty
                            if h_cod:
                                horus_by_cod[h_cod] = horus_by_cod.get(h_cod, 0) + h_qty

                        # Verifica se o que já está no Horus é subconjunto exato (mesma qtd) do carrinho do portal
                        cart_keys_qty: Dict[str, int] = {}
                        cart_cods_qty: Dict[str, int] = {}
                        for ci in cart.items:
                            ik = _normalize_isbn_key(ci.ean_isbn or ci.sku)
                            if ik:
                                cart_keys_qty[ik] = int(ci.quantity or 0)
                            if ci.sku:
                                cart_cods_qty[str(ci.sku).strip()] = int(ci.quantity or 0)

                        needs_full_resync = False
                        for hi in horus_existing_items:
                            h_isbn = _normalize_isbn_key(
                                hi.get("COD_BARRA_ITEM") or hi.get("COD_BARRA_ITEM_ALT") or hi.get("COD_ISBN_ITEM") or hi.get("BARRAS_ISBN")
                            )
                            h_cod = str(hi.get("COD_ITEM") or "").strip()
                            raw_q = hi.get("QTD_PEDIDA") if hi.get("QTD_PEDIDA") is not None else hi.get("QT_PEDIDA", 0)
                            try:
                                h_qty = int(float(str(raw_q).replace(",", ".")))
                            except (ValueError, TypeError):
                                h_qty = 0
                            expected_q = cart_keys_qty.get(h_isbn) if h_isbn in cart_keys_qty else cart_cods_qty.get(h_cod)
                            if expected_q is None or expected_q != h_qty:
                                needs_full_resync = True
                                break

                        if needs_full_resync and horus_existing_items:
                            log.info(
                                f"[StorefrontCheckout] Pedido Horus #{horus_ped_venda} difere do carrinho local. "
                                f"Executando LimpaItensPedidoVenda para sincronizar 100% com o portal."
                            )
                            try:
                                await horus_client.clear_order_items(
                                    id_doc=customer.document,
                                    id_guid=customer.id_guid,
                                    cnpj_destino=company.document,
                                    cod_ped_venda=horus_ped_venda,
                                )
                                items_to_send = list(cart.items)
                            except Exception as e_clr:
                                log.warning(f"[StorefrontCheckout] LimpaItensPedidoVenda falhou p/ #{horus_ped_venda}: {e_clr}")
                                items_to_send = [
                                    ci for ci in cart.items
                                    if _normalize_isbn_key(ci.ean_isbn or ci.sku) not in horus_by_isbn
                                    and str(ci.sku or "").strip() not in horus_by_cod
                                ]
                        else:
                            # Apenas os itens faltantes que ainda não constam no pedido do Horus
                            items_to_send = [
                                ci for ci in cart.items
                                if _normalize_isbn_key(ci.ean_isbn or ci.sku) not in horus_by_isbn
                                and str(ci.sku or "").strip() not in horus_by_cod
                            ]
                            log.info(
                                f"[StorefrontCheckout] Pedido Horus #{horus_ped_venda}: {len(horus_existing_items)} item(ns) já presentes, "
                                f"{len(items_to_send)} item(ns) faltante(s) para inserir."
                            )
                    else:
                        # Fallback quando o servidor Horus não suporta Busca_ItensPedidosVenda (ex.: erro IECOD_ISSN_ITEM)
                        existing_qty_total = 0
                        try:
                            existing_qty_total = int(float(str((existing_horus_order or {}).get("QTD_ITENS_TOTAL") or 0).replace(",", ".")))
                        except (ValueError, TypeError):
                            existing_qty_total = 0
                        if existing_qty_total > 0 and existing_status in ("", "NOV"):
                            log.info(
                                f"[StorefrontCheckout] Busca_ItensPedidosVenda indisponível e pedido #{horus_ped_venda} "
                                f"tem {existing_qty_total} un. em status NOV -> limpando e reenviando itens do portal."
                            )
                            try:
                                await horus_client.clear_order_items(
                                    id_doc=customer.document,
                                    id_guid=customer.id_guid,
                                    cnpj_destino=company.document,
                                    cod_ped_venda=horus_ped_venda,
                                )
                            except Exception as e_clr2:
                                log.warning(f"[StorefrontCheckout] Aviso LimpaItensPedidoVenda fallback: {e_clr2}")

            # 2b. Envio dos itens (com fallback automático por COD_ITEM de maior saldo se ISBN for duplicado no Horus)
            for item in items_to_send:
                isbn_key = _normalize_isbn_key(item.ean_isbn or item.sku)
                best_node = best_by_isbn.get(isbn_key)
                resolved_cod_item = (best_node.get("cod_item") if best_node else None) or (str(item.sku).strip() if item.sku else None)
                is_dup_isbn = bool(best_node and best_node.get("duplicate_count", 1) > 1)

                # Quando sabemos de antemão que o ISBN está duplicado no Horus, já temos o COD_ITEM de maior saldo pronto p/ fallback
                send_attempts: List[Optional[str]] = [None]
                if resolved_cod_item and resolved_cod_item.isdigit():
                    if is_dup_isbn:
                        # Tenta primeiro o COD_ITEM de maior saldo; se o Horus B2B exigir BARRAS_ISBN, cai p/ BARRAS_ISBN
                        send_attempts = [resolved_cod_item, None]
                    else:
                        # Tenta BARRAS_ISBN padrão; se o Horus reclamar de ISBN duplicado, cai p/ COD_ITEM de maior saldo
                        send_attempts = [None, resolved_cod_item]

                item_sent = False
                last_item_err = ""
                for attempt_idx, attempt_cod_item in enumerate(send_attempts):
                    try:
                        res_item = await horus_client.send_order_item(
                            id_doc=customer.document,
                            id_guid=customer.id_guid,
                            cnpj_destino=company.document,
                            cod_pedido_origem=origem,
                            isbn=isbn_key,
                            qty=item.quantity,
                            price=item.unit_price,
                            cod_item=attempt_cod_item,
                        )
                        ok_item, msg_item = _extract_horus_response_message(res_item)
                        if ok_item:
                            item_sent = True
                            break
                        if _is_horus_item_already_in_order_error(msg_item):
                            log.info(
                                f"[StorefrontCheckout] Item {isbn_key} já consta no pedido Horus #{horus_ped_venda}. Seguindo."
                            )
                            item_sent = True
                            break
                        last_item_err = msg_item
                        has_next_attempt = attempt_idx < len(send_attempts) - 1
                        if has_next_attempt and (attempt_cod_item is not None or _is_horus_duplicate_isbn_error(msg_item)):
                            log.warning(
                                f"[StorefrontCheckout] Tentativa {attempt_idx + 1} p/ item {isbn_key} "
                                f"(cod_item={attempt_cod_item}) recusada ({msg_item}). Tentando fallback."
                            )
                            continue
                        break
                    except Exception as e_item:
                        err_str = str(e_item)
                        if _is_horus_item_already_in_order_error(err_str):
                            log.info(
                                f"[StorefrontCheckout] Item {isbn_key} já consta no pedido Horus #{horus_ped_venda} (via exceção). Seguindo."
                            )
                            item_sent = True
                            break
                        last_item_err = err_str
                        has_next_attempt = attempt_idx < len(send_attempts) - 1
                        if has_next_attempt and (attempt_cod_item is not None or _is_horus_duplicate_isbn_error(err_str)):
                            log.warning(
                                f"[StorefrontCheckout] Tentativa {attempt_idx + 1} p/ item {isbn_key} "
                                f"(cod_item={attempt_cod_item}) erro ({err_str}). Tentando fallback."
                            )
                            continue
                        break

                if not item_sent:
                    log.error(
                        f"[StorefrontCheckout] Falha definitiva ao inserir item ISBN={isbn_key} "
                        f"(COD_ITEM={resolved_cod_item}) no pedido #{cart.id} / Horus #{horus_ped_venda}: {last_item_err}"
                    )
                    # IMPORTANTE: mantém cart.horus_pedido_venda salvo no banco (checkpoint) para que a próxima
                    # tentativa do cliente recupere o pedido existente e insira apenas os itens faltantes!
                    raise HTTPException(
                        status_code=400,
                        detail=f"Não foi possível integrar o item '{item.name}' (ISBN {isbn_key}): {_format_clean_checkout_error(last_item_err)}",
                    )
                
            # 3. Atualiza status do pedido no Horus (somente se ainda em NOV / recém-criado)
            if existing_status in ("", "NOV"):
                try:
                    await horus_client.alt_status_pedido(
                        id_doc=customer.document,
                        id_guid=customer.id_guid,
                        cnpj_destino=company.document,
                        cod_pedido_origem=origem
                    )
                except Exception as e:
                    log.warning(f"[StorefrontCheckout] Aviso ao chamar AltStatus_Pedido pedido #{cart.id}: {e}")
                
            cart.horus_pedido_venda = str(horus_ped_venda).strip() if horus_ped_venda else None
            cart.status = "SENT_TO_HORUS"
            from datetime import datetime
            cart.confirmed_at = datetime.utcnow()
            db.commit()
            
            # Generate Financial Transactions
            from app.core.financial_service import generate_financial_for_order
            generate_financial_for_order(
                db=db, 
                company_id=current_user.company_id, 
                customer=customer, 
                order=cart, 
                provided_payment_condition=None
            )
            
            return {"status": "success", "message": "Pedido enviado para o Horus", "order_id": cart.id, "horus_id": cart.horus_pedido_venda}
            
        except HTTPException as he:
            raise he
        except Exception as e:
            log.exception(f"[StorefrontCheckout] Erro ao finalizar pedido #{cart.id} no Horus: {e}")
            raise HTTPException(status_code=500, detail=_format_clean_checkout_error(str(e)))
        finally:
            await horus_client.close()
            
    # Default local branch
    cart.type_order = payload.type_order
    if payload.customer_order_ref:
        cart.customer_order_ref = payload.customer_order_ref
    cart.status = "PROCESSING"
    from datetime import datetime
    cart.confirmed_at = datetime.utcnow()
    db.commit()
    
    # Generate Financial Transactions
    from app.core.financial_service import generate_financial_for_order
    generate_financial_for_order(
        db=db, 
        company_id=current_user.company_id, 
        customer=customer, 
        order=cart, 
        provided_payment_condition=None # Customer will use their default linked condition
    )
    
    return {"status": "success", "message": "Pedido local finalizado com sucesso", "order_id": cart.id}


@router.get("/orders", response_model=List[OrderResponse])
def get_customer_orders(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.customer import Customer
    
    if current_user.type != "CUSTOMER":
        raise HTTPException(status_code=403, detail="Acesso restrito a clientes.")
        
    customer = db.query(Customer).filter(
        Customer.company_id == current_user.company_id,
        (Customer.document == current_user.document) | (Customer.email == current_user.email)
    ).first()

    if not customer:
        return []
        
    orders = db.query(Order).filter(
        Order.company_id == current_user.company_id,
        Order.customer_id == customer.id,
        Order.status != "NEW"  # Don't show active carts
    ).order_by(Order.created_at.desc()).all()
    
    return [OrderResponse.model_validate(o) for o in orders]


@router.get("/orders/{order_id}", response_model=dict)
async def get_customer_order_detail(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.customer import Customer
    from app.models.company_settings import CompanySettings
    from app.models.company import Company
    
    if current_user.type != "CUSTOMER":
        raise HTTPException(status_code=403, detail="Acesso restrito a clientes.")
        
    order = db.query(Order).filter(
        Order.id == order_id,
        Order.company_id == current_user.company_id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
        
    # Sincronização em tempo real com o Horus, se ativado e se já enviado
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == current_user.company_id).first()
    
    # Do not sync if order is from bookinfo or already completed/invoiced
    skip_sync = order.origin == "bookinfo" or order.status in ["INVOICED", "COMPLETED", "DELIVERED", "CANCELLED"]
    
    if settings and settings.horus_enabled and order.horus_pedido_venda and not skip_sync:
        company = db.query(Company).filter(Company.id == current_user.company_id).first()
        customer = db.query(Customer).filter(Customer.id == order.customer_id).first()
        
        if company and customer and customer.id_guid:
            from app.integrators.horus_orders import HorusOrders
            horus_client = HorusOrders(db, current_user.company_id)
            try:
                # Poll Horus API logic
                # cod_pedido_origem in Horus is our local order.id for B2B or customer_order_ref if exists
                origem = order.customer_order_ref if order.customer_order_ref else order.id
                horus_data = await horus_client.get_order(
                    id_doc=customer.document,
                    id_guid=customer.id_guid,
                    cnpj_destino=company.document,
                    cod_pedido_origem=origem
                )
                
                if horus_data and isinstance(horus_data, list) and len(horus_data) > 0:
                    horus_data = horus_data[0]

                if not horus_data or (isinstance(horus_data, dict) and horus_data.get("Falha")):
                    # Se não encontrou o pedido (pode ter sido excluído no Horus) ou deu falha na busca, marca como cancelado.
                    new_status = "CANCELLED"
                elif horus_data and isinstance(horus_data, dict):
                    status_api = horus_data.get("STATUS_PEDIDO_VENDA", "")
                    
                    status_mapping = {
                        "LEX": "DISPATCH",
                        "IMP": "DISPATCH",
                        "CON": "DISPATCH",
                        "LFT": "DISPATCH",
                        "NOV": "SENT_TO_HORUS",
                        "LAP": "SENT_TO_HORUS",
                        "FAT": "INVOICED",
                        "CAN": "CANCELLED"
                    }
                    
                    new_status = status_mapping.get(status_api, order.status)
                else:
                    new_status = order.status
                    
                changed = False
                if new_status != order.status:
                    from app.models.order_log import OrderLog
                    
                    log_entry = OrderLog(
                        order_id=order.id,
                        old_status=order.status,
                        new_status=new_status
                    )
                    db.add(log_entry)
                    order.status = new_status
                    changed = True
                    
                if horus_data and isinstance(horus_data, dict):
                    # Handle Nota Fiscal (Invoice XML)
                    nf = horus_data.get("NOTA_FISCAL")
                    if nf and isinstance(nf, dict):
                        xml_base64 = nf.get("XML_Base64")
                        if xml_base64 and order.invoice_xml != xml_base64:
                            order.invoice_xml = xml_base64
                            changed = True
                            
                if changed:
                    db.commit()
                    db.refresh(order)
                        
                # Sync Items strictly with Horus (Add, Update, Remove)
                horus_items = await horus_client.get_order_items(order.horus_pedido_venda)
                
                if horus_items and isinstance(horus_items, list):
                    items_changed = False
                    
                    # Track what we saw from Horus
                    h_seen_identifiers = set()
                    
                    for h_item in horus_items:
                        h_isbn = h_item.get("COD_BARRA_ITEM") or h_item.get("COD_BARRA_ITEM_ALT") or h_item.get("COD_ISBN_ITEM")
                        h_sku = str(h_item.get("COD_ITEM", ""))
                        
                        try:
                            # Horus numbers. Check QTD_PEDIDA mainly, fallback to QT_PEDIDA.
                            h_qty_req_raw = h_item.get("QTD_PEDIDA") if h_item.get("QTD_PEDIDA") is not None else h_item.get("QT_PEDIDA", 0)
                            h_qty_req = int(float(h_qty_req_raw))
                            h_qty_f = int(float(h_item.get("QTD_ATENDIDA", 0)))
                            
                            from app.core.utils import parse_horus_price
                            h_unit_price = parse_horus_price(h_item.get("VLR_LIQUIDO", "0"))
                        except (ValueError, TypeError):
                            continue
                            
                        # Identify local item
                        local_match = None
                        for local_item in order.items:
                            if (h_isbn and local_item.ean_isbn == h_isbn) or (h_sku and local_item.sku == h_sku):
                                local_match = local_item
                                break
                                
                        if local_match:
                            identifier = h_isbn or h_sku
                            h_seen_identifiers.add(identifier)
                            
                            # Update existing
                            # Fix floating point comparison using precise rounding
                            local_price_rnd = round(local_match.unit_price, 2)
                            h_price_rnd = round(h_unit_price, 2)
                            
                            if local_match.quantity != h_qty_req or \
                               local_match.quantity_requested != h_qty_req or \
                               local_match.quantity_fulfilled != h_qty_f or \
                               local_price_rnd != h_price_rnd:
                                
                                local_match.quantity = h_qty_req
                                local_match.quantity_requested = h_qty_req 
                                local_match.quantity_fulfilled = h_qty_f
                                local_match.unit_price = h_unit_price
                                local_match.total_price = h_qty_req * h_unit_price
                                items_changed = True
                        else:
                            # Item exists in Horus but not locally. Add it.
                            from app.models.order import OrderItem
                            identifier = h_isbn or h_sku
                            h_seen_identifiers.add(identifier)
                            
                            new_item = OrderItem(
                                order_id=order.id,
                                ean_isbn=h_isbn,
                                sku=h_sku,
                                name=h_item.get("NOM_ITEM", "Produto Horus"),
                                quantity=h_qty_req,
                                quantity_requested=h_qty_req,
                                quantity_fulfilled=h_qty_f,
                                unit_price=h_unit_price,
                                total_price=h_qty_req * h_unit_price
                            )
                            db.add(new_item)
                            items_changed = True
                            
                    # Remove local items not returned by Horus anymore
                    for local_item in list(order.items):
                        identifier = local_item.ean_isbn or local_item.sku
                        if identifier not in h_seen_identifiers:
                            db.delete(local_item)
                            items_changed = True
                            
                    if items_changed:
                        order.sync_status = "SYNCED"
                        # Recalculate totals
                        db.commit() # commit once so order.items is refreshed if we added/removed
                        db.refresh(order)
                        
                        new_subtotal = sum(i.total_price for i in order.items)
                        order.subtotal = new_subtotal
                        order.total = new_subtotal - (order.discount or 0)
                        
                        db.commit()
                        db.refresh(order)
            except Exception as e:
                print(f"Error syncing order {order.id} with Horus: {e}")
            finally:
                await horus_client.close()

    # Format the response manually to include our extra fields since OrderResponse doesn't have invoice_xml explicitly mapped yet in Pydantic
    order_dict = OrderResponse.model_validate(order).model_dump()
    order_dict["invoice_xml_available"] = bool(order.invoice_xml)
    order_dict["tracking_code"] = order.tracking_code
    order_dict["external_id"] = order.external_id
    
    return order_dict

from app.schemas.order import OrderInteractionCreate, OrderInteractionResponse
from app.models.order_interaction import OrderInteraction

@router.post("/orders/{order_id}/interactions", response_model=OrderInteractionResponse)
def add_customer_interaction(
    order_id: int,
    interaction_in: OrderInteractionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.customer import Customer
    if current_user.type != "CUSTOMER":
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    customer = db.query(Customer).filter(
        Customer.company_id == current_user.company_id,
        (Customer.document == current_user.document) | (Customer.email == current_user.email)
    ).first()
    
    if not customer:
        raise HTTPException(status_code=403, detail="Cliente não encontrado.")
        
    order = db.query(Order).filter(
        Order.id == order_id,
        Order.company_id == current_user.company_id,
        Order.customer_id == customer.id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
        
    if order.status in ["INVOICED", "CANCELLED"]:
        raise HTTPException(status_code=400, detail="Não é possível interagir com pedido faturado ou cancelado.")
        
    interaction = OrderInteraction(
        order_id=order.id,
        user_type="CUSTOMER",
        user_id=current_user.id,
        customer_id=customer.id,
        message=interaction_in.message
    )
    
    db.add(interaction)
    db.commit()
    db.refresh(interaction)
    
    return interaction

@router.put("/orders/{order_id}/interactions/{interaction_id}/read", response_model=OrderInteractionResponse)
def mark_interaction_read(
    order_id: int,
    interaction_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.customer import Customer
    if current_user.type != "CUSTOMER":
        raise HTTPException(status_code=403, detail="Acesso restrito.")
        
    customer = db.query(Customer).filter(
        Customer.company_id == current_user.company_id,
        (Customer.document == current_user.document) | (Customer.email == current_user.email)
    ).first()
    
    if not customer:
        raise HTTPException(status_code=403, detail="Cliente não encontrado.")

    # Verify order belongs to customer
    order = db.query(Order).filter(
        Order.id == order_id,
        Order.customer_id == customer.id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
        
    from app.models.order_interaction import OrderInteraction
    interaction = db.query(OrderInteraction).filter(
        OrderInteraction.id == interaction_id,
        OrderInteraction.order_id == order.id
    ).first()
    
    if not interaction:
        raise HTTPException(status_code=404, detail="Mensagem não encontrada.")
        
    from datetime import datetime, timezone
    interaction.read_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(interaction)
    
    return interaction

@router.put("/profile/password")
def update_customer_password(
    password_data: PasswordUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != "CUSTOMER":
        raise HTTPException(status_code=403, detail="Acesso não autorizado")
        
    if not security.verify_password(password_data.current_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="Senha atual incorreta")
        
    if len(password_data.new_password) < 6:
        raise HTTPException(status_code=400, detail="Nova senha deve ter pelo menos 6 caracteres")
        
    current_user.password_hash = security.get_password_hash(password_data.new_password)
    db.commit()
    
    return {"message": "Senha atualizada com sucesso"}

@router.get("/navigation")
async def get_navigation_tree(
    company_id: int,
    db: Session = Depends(get_db)
):
    """
    Returns the store's top-level navigation elements: Categories and Brands.
    If the company acts as a hybrid Horus B2B, it streams from the ERP APIs.
    Otherwise, returns local catalog representations.
    """
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    if not settings:
        raise HTTPException(status_code=404, detail="Configurações da empresa não encontradas")
        
    categories = []
    brands = []
    
    import unicodedata
    def _alpha_key(item: dict) -> str:
        raw = str(item.get("name") or "").strip()
        norm = unicodedata.normalize("NFKD", raw).encode("ASCII", "ignore").decode("ASCII")
        return norm.lower()

    # 1. Custom Menu explicitly defined in Marketing Dashboard
    try:
        from app.models.marketing_navigation import NavigationMenuItem, NavigationMenuType
        menu_items = db.query(NavigationMenuItem).filter(
            NavigationMenuItem.company_id == company_id,
            NavigationMenuItem.is_active == True
        ).order_by(NavigationMenuItem.position.asc()).all()
        
        if menu_items:
            categories = sorted(
                [{"id": i.external_id, "name": i.label} for i in menu_items if i.item_type == NavigationMenuType.CATEGORY],
                key=_alpha_key
            )
            brands = sorted(
                [{"id": i.external_id, "name": i.label} for i in menu_items if i.item_type == NavigationMenuType.BRAND],
                key=_alpha_key
            )
            return {"categories": categories, "brands": brands}
    except Exception as e:
        print("Erro ao carregar menu customizado:", e)
    
    # 2. Legacy / Fallback Automatic Horus Sync
    if settings.horus_enabled:
        try:
            from app.integrators.horus_products import HorusProducts
            client = HorusProducts(db=db, company_id=company_id)
            
            # Default ID_DOC fallback (could be parametrized based on specific logic)
            id_doc = "0"
            if settings.horus_company and settings.horus_branch:
                id_doc = f"{settings.horus_company}{settings.horus_branch}"
                
            horus_generos = await client.arvore_generos(id_doc=id_doc)
            horus_editoras = await client.busca_editoras(id_doc=id_doc)
            
            # Map horus arrays to standard format safely
            if isinstance(horus_generos, list) and len(horus_generos) > 0 and not horus_generos[0].get("Falha"):
                for gen in horus_generos:
                    # Common keys in Horus taxonomy:
                    cat_id = gen.get("COD_SECAO") or gen.get("COD_GENERO") or gen.get("ID_GENERO") or gen.get("ID")
                    cat_nome = gen.get("DESCRICAO") or gen.get("NOM_SECAO") or gen.get("NOM_GENERO") or gen.get("NOME")
                    if cat_id and cat_nome:
                        categories.append({"id": str(cat_id), "name": str(cat_nome).title()})
                        
            if isinstance(horus_editoras, list) and len(horus_editoras) > 0 and not horus_editoras[0].get("Falha"):
                for ed in horus_editoras:
                    # Common keys in Horus publishers/brands:
                    ed_id = ed.get("COD_EDITORA") or ed.get("ID_EDITORA") or ed.get("ID")
                    ed_nome = ed.get("NOM_FANTASIA") or ed.get("NOM_EDITORA") or ed.get("NOME")
                    if ed_id and ed_nome:
                        brands.append({"id": str(ed_id), "name": str(ed_nome).title()})
                        
        except Exception as e:
            print("Horus navigation fetch error:", e)
            # if API fails, we gracefully fallback to local definitions
            pass
            
    # Default to local catalog entries if not using Horus or if the ERP sync yielded nothing
    if not categories and not brands:
        from app.models.catalog_support import Category, Brand
        local_cats = db.query(Category).filter(Category.company_id == company_id).all()
        categories = [{"id": str(c.id), "name": c.name} for c in local_cats]
        
        local_brands = db.query(Brand).filter(Brand.company_id == company_id).all()
        brands = [{"id": str(b.id), "name": b.name} for b in local_brands]
        
    categories.sort(key=_alpha_key)
    brands.sort(key=_alpha_key)

    return {
        "categories": categories,
        "brands": brands
    }

class FavoriteCreate(BaseModel):
    product_id: int = None
    sku: str = None
    name: str = None

@router.post("/favorites")
def add_favorite(
    data: FavoriteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != "CUSTOMER":
        raise HTTPException(status_code=403, detail="Apenas clientes podem favoritar protudos no portal")
        
    from app.models.customer import CustomerFavorite
    
    # Check if already exists
    query = db.query(CustomerFavorite).filter(CustomerFavorite.customer_id == current_user.id)
    if data.product_id:
        query = query.filter(CustomerFavorite.product_id == data.product_id)
    elif data.sku:
        query = query.filter(CustomerFavorite.sku == data.sku)
    else:
        raise HTTPException(status_code=400, detail="Forneça product_id ou sku")
        
    existing = query.first()
    if existing:
        return {"message": "Já está nos favoritos", "id": existing.id}
        
    fav = CustomerFavorite(
        customer_id=current_user.id,
        product_id=data.product_id,
        sku=data.sku,
        name=data.name
    )
    db.add(fav)
    db.commit()
    db.refresh(fav)
    return {"message": "Adicionado aos favoritos", "id": fav.id}

@router.delete("/favorites/{fav_id}")
def remove_favorite(
    fav_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.customer import CustomerFavorite
    fav = db.query(CustomerFavorite).filter(CustomerFavorite.id == fav_id, CustomerFavorite.customer_id == current_user.id).first()
    if not fav:
        raise HTTPException(status_code=404, detail="Favorito não encontrado")
        
    db.delete(fav)
    db.commit()
    return {"message": "Removido dos favoritos"}

@router.get("/favorites")
def get_favorites(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.type != "CUSTOMER":
        raise HTTPException(status_code=403, detail="Apenas clientes possuem favoritos no portal")
        
    from app.models.customer import CustomerFavorite
    favs = db.query(CustomerFavorite).filter(CustomerFavorite.customer_id == current_user.id).order_by(CustomerFavorite.created_at.desc()).all()
    # Optional: fetch full product details or horus integration logic here in the future
    return favs

class NotifyCreate(BaseModel):
    company_id: int
    email: str
    product_id: int = None
    sku: str = None
    name: str = None

@router.post("/notify-me")
def add_notify_me(
    data: NotifyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_optional)
):
    from app.models.customer import CustomerNotify
    
    # Check if a pending notification already exists for this email+product
    query = db.query(CustomerNotify).filter(
        CustomerNotify.company_id == data.company_id,
        CustomerNotify.email == data.email,
        CustomerNotify.notified_at == None
    )
    if data.product_id:
        query = query.filter(CustomerNotify.product_id == data.product_id)
    elif data.sku:
        query = query.filter(CustomerNotify.sku == data.sku)
    else:
        raise HTTPException(status_code=400, detail="Forneça product_id ou sku")
        
    existing = query.first()
    if existing:
        return {"message": "Aviso já cadastrado", "id": existing.id}
        
    notify = CustomerNotify(
        company_id=data.company_id,
        customer_id=current_user.id if current_user and current_user.type == "CUSTOMER" else None,
        email=data.email,
        product_id=data.product_id,
        sku=data.sku,
        name=data.name
    )
    db.add(notify)
    db.commit()
    db.refresh(notify)
    return {"message": "Você será avisado quando o item voltar ao estoque", "id": notify.id}
