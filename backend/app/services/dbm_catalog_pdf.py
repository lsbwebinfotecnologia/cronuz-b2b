"""
backend/app/services/dbm_catalog_pdf.py
---------------------------------------
Gerador nativo de PDF Catálogo / Apresentação Editorial em A4 (fpdf2)
exclusivo do módulo DBM (Orçamentos & Propostas — /proposals/desk).

Layout fiel aos modelos da Editora Olhares (DBM):
- Cabeçalho em todas as páginas: Logo da editora à esquerda | Título/Cliente + Cidade e Data por extenso à direita + linha divisória.
- Bloco opcional de texto introdutório formatado (HTML rico: negrito, itálico, sublinhado, listas, parágrafos) no topo da página 1.
- Grade editorial de livros em 3 colunas (sem quebra de item entre páginas):
  1. Capa do livro (carregada em paralelo do disco local ou URL configurada, convertida via Pillow).
  2. Ficha técnica (Mês/Ano, Dimensões cm, Páginas, ISBN, Acabamento, Preço Capa e opcionalmente Qtd/Desc/Líquido).
  3. Título em negrito + Sinopse completa.
- Bloco de Totalizadores alinhado em 4 colunas ao final (opcional).
- Rodapé fixo em todas as páginas alinhado em 4 colunas na folha A4:
  Site | E-mail | Telefone | Página X de Y.
"""

from __future__ import annotations

import html
import io
import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fpdf import FPDF
from PIL import Image

log = logging.getLogger(__name__)

# Cache leve em memória (TTL 24h, teto 2000 ISBNs) para evitar chamadas repetidas à Bookinfo
_BOOKINFO_META_CACHE: Dict[str, Tuple[float, Optional[Dict[str, Any]]]] = {}
_BOOKINFO_CACHE_TTL_SEC = 86400.0
_BOOKINFO_CACHE_MAX_SIZE = 2000

_PT_MONTHS_FULL = [
    "",
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
]

# Caminhos candidatos de fontes Sans-Serif Unicode (Linux Ubuntu produção + macOS local)
_FONT_CANDIDATES: List[Dict[str, str]] = [
    {
        "regular": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "bold": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "italic": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
        "bold_italic": "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf",
    },
    {
        "regular": "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "bold": "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "italic": "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf",
        "bold_italic": "/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf",
    },
    {
        "regular": "/System/Library/Fonts/Supplemental/Arial.ttf",
        "bold": "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "italic": "/System/Library/Fonts/Supplemental/Arial Italic.ttf",
        "bold_italic": "/System/Library/Fonts/Supplemental/Arial Bold Italic.ttf",
    },
]

# Diretórios raiz onde podem estar uploads locais
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _resolve_unicode_font_set() -> Optional[Dict[str, str]]:
    for cand in _FONT_CANDIDATES:
        if os.path.isfile(cand["regular"]) and os.path.isfile(cand["bold"]):
            return cand
    return None


def _clean_text(text: Any, unicode_enabled: bool = True) -> str:
    if text is None:
        return ""
    s = str(text)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    if not unicode_enabled:
        replacements = {
            "—": "-",
            "–": "-",
            "“": '"',
            "”": '"',
            "‘": "'",
            "’": "'",
            "•": "-",
            "…": "...",
            "\u00a0": " ",
        }
        for k, v in replacements.items():
            s = s.replace(k, v)
        s = s.encode("latin-1", "replace").decode("latin-1")
    return s


def _strip_html_to_plain(raw: Any) -> str:
    if not raw:
        return ""
    s = str(raw)
    s = re.sub(r"<\s*br\s*/?\s*>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"</\s*(p|div|li|h[1-6])\s*>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = s.replace("\u00a0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    # Preserva parágrafos sem acumular linhas vazias excessivas
    out_lines: List[str] = []
    blank_streak = 0
    for ln in lines:
        if not ln:
            blank_streak += 1
            if blank_streak <= 1 and out_lines:
                out_lines.append("")
        else:
            blank_streak = 0
            out_lines.append(ln)
    return "\n".join(out_lines).strip()


def _sanitize_intro_html(raw_html: str, unicode_enabled: bool = True) -> str:
    """
    Normaliza HTML oriundo de editores contentEditable para o subconjunto
    suportado com máxima fidelidade pelo fpdf2.write_html().
    """
    if not raw_html or not raw_html.strip():
        return ""

    s = str(raw_html)
    # Remove scripts/styles caso venham colados do Word/Google Docs
    s = re.sub(r"<\s*(script|style)[^>]*>.*?<\s*/\s*\1\s*>", "", s, flags=re.IGNORECASE | re.DOTALL)
    # Converte <span style="...font-weight:bold..."> e italic/underline se existirem
    s = re.sub(
        r"<span[^>]*font-weight\s*:\s*(bold|700|600)[^>]*>(.*?)</span>",
        r"<b>\2</b>",
        s,
        flags=re.IGNORECASE | re.DOTALL,
    )
    s = re.sub(
        r"<span[^>]*font-style\s*:\s*italic[^>]*>(.*?)</span>",
        r"<i>\1</i>",
        s,
        flags=re.IGNORECASE | re.DOTALL,
    )
    s = re.sub(
        r"<span[^>]*text-decoration\s*:\s*underline[^>]*>(.*?)</span>",
        r"<u>\1</u>",
        s,
        flags=re.IGNORECASE | re.DOTALL,
    )
    # Normaliza strong/em/div
    s = re.sub(r"<\s*strong\b[^>]*>", "<b>", s, flags=re.IGNORECASE)
    s = re.sub(r"</\s*strong\s*>", "</b>", s, flags=re.IGNORECASE)
    s = re.sub(r"<\s*em\b[^>]*>", "<i>", s, flags=re.IGNORECASE)
    s = re.sub(r"</\s*em\s*>", "</i>", s, flags=re.IGNORECASE)
    s = re.sub(r"<\s*div\b[^>]*>", "<p>", s, flags=re.IGNORECASE)
    s = re.sub(r"</\s*div\s*>", "</p>", s, flags=re.IGNORECASE)

    # Remove atributos de tags (class, style, data-*) mantendo tags limpas
    allowed_tags = {"b", "i", "u", "p", "br", "ul", "ol", "li", "h1", "h2", "h3", "h4"}

    def _clean_tag(match: re.Match[str]) -> str:
        slash = match.group(1) or ""
        tag = (match.group(2) or "").lower()
        if tag not in allowed_tags:
            return ""
        if tag == "br":
            return "<br>"
        return f"<{slash}{tag}>"

    s = re.sub(r"<\s*(/?)\s*([a-zA-Z0-9]+)(?:\s+[^>]*)?>", _clean_tag, s)
    s = s.replace("&nbsp;", " ")
    s = html.unescape(s)
    # Re-escapa & soltos que não sejam entidades
    s = re.sub(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;)", "&amp;", s)
    return _clean_text(s, unicode_enabled=unicode_enabled).strip()


def _format_brl(val: float) -> str:
    formatted = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatted}"


def _format_dim(w: Optional[float], h: Optional[float]) -> Optional[str]:
    if not w and not h:
        return None
    def _num(n: Optional[float]) -> str:
        if n is None:
            return ""
        f = float(n)
        if f.is_integer():
            return str(int(f))
        return f"{f:.1f}".replace(".", ",")
    ws = _num(w)
    hs = _num(h)
    if ws and hs:
        return f"{ws}x{hs} cm"
    return f"{ws or hs} cm"


def _load_image_bytes(
    candidates: List[str],
    max_width_px: int = 320,
    max_height_px: int = 440,
    as_png: bool = False,
    timeout_sec: float = 3.5,
) -> Optional[Tuple[bytes, int, int, str]]:
    """
    Carrega a primeira imagem válida (disco local ou HTTP/HTTPS), normaliza via Pillow
    e retorna (bytes, width_px, height_px, fmt 'PNG'|'JPEG').
    """
    for src in candidates:
        if not src:
            continue
        raw_bytes: Optional[bytes] = None
        src_clean = str(src).strip()

        # 1. Caminho local em uploads/ (incluindo /api/uploads/)
        if src_clean.startswith("/api/uploads/"):
            src_clean = src_clean[4:]  # remove prefixo /api
        if src_clean.startswith("/uploads/") or src_clean.startswith("uploads/"):
            rel = src_clean.lstrip("/")
            for base in (_BACKEND_ROOT, _PROJECT_ROOT, Path.cwd()):
                p = base / rel
                if p.is_file():
                    try:
                        raw_bytes = p.read_bytes()
                        break
                    except Exception:
                        pass
        elif os.path.isfile(src_clean):
            try:
                raw_bytes = Path(src_clean).read_bytes()
            except Exception:
                pass
        elif src_clean.startswith("http://") or src_clean.startswith("https://"):
            try:
                req = Request(
                    src_clean,
                    headers={"User-Agent": "CronuzDBM-CatalogPDF/1.0"},
                )
                with urlopen(req, timeout=timeout_sec) as resp:
                    if getattr(resp, "status", 200) < 400:
                        data = resp.read(5 * 1024 * 1024)  # teto seguro de 5MB
                        if data:
                            raw_bytes = data
            except Exception:
                continue

        if not raw_bytes:
            continue

        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                img.thumbnail((max_width_px, max_height_px), Image.Resampling.LANCZOS)
                out = io.BytesIO()
                if as_png:
                    if img.mode not in ("RGB", "RGBA"):
                        img = img.convert("RGBA")
                    img.save(out, format="PNG", optimize=True)
                    return out.getvalue(), img.width, img.height, "PNG"
                else:
                    if img.mode in ("RGBA", "LA", "P"):
                        bg = Image.new("RGB", img.size, (255, 255, 255))
                        if img.mode == "P":
                            img = img.convert("RGBA")
                        alpha = img.split()[-1] if img.mode in ("RGBA", "LA") else None
                        bg.paste(img, mask=alpha)
                        img = bg
                    elif img.mode != "RGB":
                        img = img.convert("RGB")
                    img.save(out, format="JPEG", quality=86, optimize=True)
                    return out.getvalue(), img.width, img.height, "JPEG"
        except Exception:
            continue

    return None


class DbmCatalogPDF(FPDF):
    def __init__(
        self,
        *,
        brand_name: str,
        logo_image: Optional[Tuple[bytes, int, int, str]],
        header_title: str,
        header_date_line: str,
        footer_website: str,
        footer_email: str,
        footer_phone: str,
    ):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.brand_name = brand_name
        self.logo_image = logo_image
        self.header_title = header_title
        self.header_date_line = header_date_line
        self.footer_website = footer_website
        self.footer_email = footer_email
        self.footer_phone = footer_phone

        self.set_margins(left=14, top=29, right=14)
        self.set_auto_page_break(auto=True, margin=20)
        self.alias_nb_pages()

        # Configura fonte Unicode (DejaVu / Liberation / Arial) ou fallback Helvetica
        font_set = _resolve_unicode_font_set()
        if font_set:
            self.unicode_enabled = True
            self.font_family_name = "CatalogSans"
            self.add_font("CatalogSans", "", font_set["regular"])
            self.add_font("CatalogSans", "B", font_set["bold"])
            if os.path.isfile(font_set["italic"]):
                self.add_font("CatalogSans", "I", font_set["italic"])
            else:
                self.add_font("CatalogSans", "I", font_set["regular"])
            if os.path.isfile(font_set["bold_italic"]):
                self.add_font("CatalogSans", "BI", font_set["bold_italic"])
            else:
                self.add_font("CatalogSans", "BI", font_set["bold"])
        else:
            self.unicode_enabled = False
            self.font_family_name = "Helvetica"

    def _txt(self, text: Any) -> str:
        return _clean_text(text, unicode_enabled=self.unicode_enabled)

    def header(self) -> None:
        # Esquerda: Logo da editora ou nome em destaque
        if self.logo_image:
            img_bytes, w_px, h_px, fmt = self.logo_image
            max_w = 54.0
            max_h = 12.5
            ratio = w_px / max(1, h_px)
            draw_h = max_h
            draw_w = draw_h * ratio
            if draw_w > max_w:
                draw_w = max_w
                draw_h = draw_w / max(0.01, ratio)
            y_logo = 10.0 + (max_h - draw_h) / 2.0
            try:
                self.image(io.BytesIO(img_bytes), x=14, y=y_logo, w=draw_w, h=draw_h, type=fmt)
            except Exception:
                self._draw_text_brand()
        else:
            self._draw_text_brand()

        # Direita: Título / Nome do Cliente + Cidade e Data por extenso
        self.set_xy(80, 10.5)
        self.set_font(self.font_family_name, "B", 11.5)
        self.set_text_color(15, 23, 42)
        self.cell(116, 5.5, self._txt(self.header_title), align="R")

        self.set_xy(80, 16.5)
        self.set_font(self.font_family_name, "", 8.8)
        self.set_text_color(51, 65, 85)
        self.cell(116, 4.8, self._txt(self.header_date_line), align="R")

        # Linha horizontal divisória do cabeçalho
        self.set_draw_color(15, 23, 42)
        self.set_line_width(0.45)
        self.line(14, 24.5, 196, 24.5)

        # Posiciona cursor no início do conteúdo
        self.set_y(29.0)

    def _draw_text_brand(self) -> None:
        self.set_xy(14, 12.0)
        self.set_font(self.font_family_name, "B", 15)
        self.set_text_color(15, 23, 42)
        self.cell(64, 8, self._txt((self.brand_name or "EDITORA").upper()[:28]), align="L")

    def footer(self) -> None:
        # Linha divisória fina acima do rodapé
        self.set_draw_color(148, 163, 184)
        self.set_line_width(0.3)
        self.line(14, 281.0, 196, 281.0)

        # Rodapé fixo em 4 colunas perfeitamente alinhadas na largura útil A4 (182mm):
        # Col 1 (48mm): Site | Col 2 (58mm): E-mail | Col 3 (42mm): Telefone | Col 4 (34mm): Página X de Y
        self.set_y(282.5)
        self.set_font(self.font_family_name, "", 8.2)
        self.set_text_color(51, 65, 85)

        self.set_x(14)
        self.cell(48, 5, self._txt(self.footer_website[:36]), align="L")
        self.cell(58, 5, self._txt(self.footer_email[:42]), align="C")
        self.cell(42, 5, self._txt(self.footer_phone[:28]), align="C")

        self.set_font(self.font_family_name, "B", 8.2)
        self.set_text_color(15, 23, 42)
        self.cell(34, 5, self._txt(f"Página {self.page_no()} de {{nb}}"), align="R")


def _measure_multiline_height(pdf: DbmCatalogPDF, width: float, line_h: float, text: str) -> float:
    if not text:
        return 0.0
    lines = pdf.multi_cell(width, line_h, text, dry_run=True, output="LINES")
    return len(lines) * line_h


def _fetch_bookinfo_metadata_by_isbn(
    isbn: str,
    token: str,
    base_url: str,
    timeout_sec: float = 4.5,
) -> Optional[Dict[str, Any]]:
    """
    Consulta metadados (capa + fallback sinopse/páginas) na API Bookinfo Metadados v1.5
    usando o token do seller ou o token global configurado no Master.
    Inclui cache em memória de 24h para manter a geração do PDF rápida.
    """
    clean_isbn = re.sub(r"[^0-9Xx]", "", str(isbn or "")).upper()
    if len(clean_isbn) < 10 or not token or not base_url:
        return None

    now_ts = time.time()
    cached = _BOOKINFO_META_CACHE.get(clean_isbn)
    if cached and (now_ts - cached[0]) < _BOOKINFO_CACHE_TTL_SEC:
        return cached[1]

    url = f"{base_url.rstrip('/')}/book?{urlencode({'isbn': clean_isbn})}"
    result: Optional[Dict[str, Any]] = None
    try:
        req = Request(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "User-Agent": "CronuzDBM-CatalogPDF/1.0",
            },
        )
        with urlopen(req, timeout=timeout_sec) as resp:
            if getattr(resp, "status", 200) == 200:
                payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
                books = payload.get("books") if isinstance(payload, dict) else None
                if isinstance(books, list) and books:
                    b = books[0] if isinstance(books[0], dict) else {}
                    cover_urls: List[str] = []
                    imgs = b.get("imagens")
                    if isinstance(imgs, dict):
                        p_capa = imgs.get("imagem_primeira_capa")
                        if isinstance(p_capa, dict):
                            for sz in ("grande", "media", "pequena"):
                                u = p_capa.get(sz)
                                if isinstance(u, str) and u.strip():
                                    cover_urls.append(u.strip())
                        elif isinstance(p_capa, str) and p_capa.strip():
                            cover_urls.append(p_capa.strip())

                    medidas = b.get("medidas") if isinstance(b.get("medidas"), dict) else {}
                    result = {
                        "cover_urls": cover_urls,
                        "synopsis": (b.get("sinopse") or "").strip() if isinstance(b.get("sinopse"), str) else "",
                        "pages": medidas.get("paginas"),
                    }
    except Exception as e:
        log.debug(f"[DbmCatalogPDF] Bookinfo fallback indisponível para ISBN {clean_isbn}: {e}")
        return None

    # Evita crescimento ilimitado do cache em memória
    if len(_BOOKINFO_META_CACHE) >= _BOOKINFO_CACHE_MAX_SIZE:
        _BOOKINFO_META_CACHE.clear()
    _BOOKINFO_META_CACHE[clean_isbn] = (now_ts, result)
    return result


def build_dbm_catalog_pdf(
    *,
    brand_name: str,
    logo_candidates: List[str],
    header_title: str,
    city: str,
    footer_website: str,
    footer_email: str,
    footer_phone: str,
    include_intro_text: bool,
    intro_html: Optional[str],
    show_totals: bool,
    show_order_quantities: bool,
    items: List[Dict[str, Any]],
    bookinfo_token: Optional[str] = None,
    bookinfo_base_url: Optional[str] = None,
) -> bytes:
    """
    Constrói o PDF A4 completo e retorna os bytes prontos para StreamingResponse.
    """
    now = datetime.now()
    date_extenso = f"{now.day} de {_PT_MONTHS_FULL[now.month]} de {now.year}"
    city_clean = (city or "São Paulo").strip()
    header_date_line = f"{city_clean}, {date_extenso}"

    # Carrega logo e capas em paralelo (máxima performance, sem travar worker)
    logo_img: Optional[Tuple[bytes, int, int, str]] = None
    if logo_candidates:
        logo_img = _load_image_bytes(logo_candidates, max_width_px=380, max_height_px=140, as_png=True, timeout_sec=3.0)

    cover_results: Dict[int, Optional[Tuple[bytes, int, int, str]]] = {}
    bookinfo_fallbacks: Dict[int, Dict[str, Any]] = {}

    def _fetch_cover(idx_and_item: Tuple[int, Dict[str, Any]]) -> Tuple[int, Optional[Tuple[bytes, int, int, str]], Optional[Dict[str, Any]]]:
        idx, item = idx_and_item
        cands = item.get("cover_candidates") or []
        img_data = _load_image_bytes(cands, max_width_px=260, max_height_px=380, as_png=False, timeout_sec=3.0) if cands else None
        extra_meta: Optional[Dict[str, Any]] = None

        # Fallback automático na Bookinfo Metadados (conta geral Master ou do Seller) se faltou capa
        if img_data is None and bookinfo_token and bookinfo_base_url and item.get("isbn"):
            bi_meta = _fetch_bookinfo_metadata_by_isbn(
                isbn=str(item.get("isbn") or ""),
                token=bookinfo_token,
                base_url=bookinfo_base_url,
                timeout_sec=4.5,
            )
            if bi_meta:
                extra_meta = bi_meta
                bi_covers = bi_meta.get("cover_urls") or []
                if bi_covers:
                    img_data = _load_image_bytes(
                        bi_covers,
                        max_width_px=260,
                        max_height_px=380,
                        as_png=False,
                        timeout_sec=4.0,
                    )

        return idx, img_data, extra_meta

    if items:
        with ThreadPoolExecutor(max_workers=min(8, max(1, len(items)))) as pool:
            tasks = [(i, it) for i, it in enumerate(items)]
            for idx, img_data, extra_meta in pool.map(_fetch_cover, tasks):
                cover_results[idx] = img_data
                if extra_meta:
                    bookinfo_fallbacks[idx] = extra_meta

    pdf = DbmCatalogPDF(
        brand_name=brand_name,
        logo_image=logo_img,
        header_title=header_title or brand_name,
        header_date_line=header_date_line,
        footer_website=footer_website or "",
        footer_email=footer_email or "",
        footer_phone=footer_phone or "",
    )
    pdf.add_page()

    # ── 1. Bloco de Texto Introdutório Formatado (Modelo Carta / Lançamentos) ──
    if include_intro_text and intro_html and intro_html.strip():
        clean_html = _sanitize_intro_html(intro_html, unicode_enabled=pdf.unicode_enabled)
        if clean_html:
            pdf.set_x(14)
            pdf.set_font(pdf.font_family_name, "", 9.6)
            pdf.set_text_color(15, 23, 42)
            try:
                pdf.write_html(clean_html)
            except Exception as e:
                log.warning(f"[DbmCatalogPDF] Fallback texto plano na introdução HTML: {e}")
                plain_intro = _strip_html_to_plain(intro_html)
                pdf.multi_cell(182, 4.8, pdf._txt(plain_intro))
            pdf.ln(5.5)

    # ── 2. Lista Editorial de Livros (3 colunas, sem quebrar livro no meio) ───
    X_COVER = 14.0
    W_COVER = 30.0
    MAX_H_COVER = 42.0

    X_SPECS = 48.0
    W_SPECS = 40.0

    X_BODY = 91.0
    W_BODY = 105.0

    PAGE_BOTTOM_LIMIT = 276.0  # acima do rodapé (281mm)

    total_titles = len(items)
    total_qty = 0
    total_cover_value = 0.0
    total_net_value = 0.0

    for idx, it in enumerate(items):
        bi_fb = bookinfo_fallbacks.get(idx) or {}
        title = pdf._txt((it.get("title") or "Sem título").strip())
        raw_synopsis = (it.get("synopsis") or "").strip() or (bi_fb.get("synopsis") or "").strip()
        synopsis_plain = _strip_html_to_plain(raw_synopsis)
        if len(synopsis_plain) > 1150:
            synopsis_plain = synopsis_plain[:1147].rstrip() + "..."
        synopsis = pdf._txt(synopsis_plain)

        launch_label = pdf._txt(it.get("launch_label") or "")
        dims_label = pdf._txt(_format_dim(it.get("width_cm"), it.get("height_cm")) or "")
        pages_val = it.get("pages") or bi_fb.get("pages")
        pages_label = pdf._txt(f"{int(pages_val)} Páginas") if pages_val and str(pages_val).isdigit() and int(pages_val) > 0 else ""
        isbn_clean = str(it.get("isbn") or "").strip()
        isbn_label = pdf._txt(f"ISBN {isbn_clean}") if isbn_clean else ""
        binding_label = pdf._txt((it.get("binding_finish") or "").strip())

        cover_price = float(it.get("cover_price") or 0.0)
        qty = int(it.get("qty") or 0)
        discount_pct = float(it.get("discount_pct") or 0.0)
        net_unit = cover_price * (1.0 - discount_pct / 100.0)

        eff_qty_for_tot = qty if qty > 0 else 1
        total_qty += qty
        total_cover_value += cover_price * (qty if qty > 0 else 1)
        total_net_value += net_unit * (qty if qty > 0 else 1)

        price_label = pdf._txt(_format_brl(cover_price)) if cover_price > 0 else ""

        # Calcula altura exata necessária para decidir quebra de página limpa
        pdf.set_font(pdf.font_family_name, "B", 11.0)
        title_h = _measure_multiline_height(pdf, W_BODY, 5.0, title)

        pdf.set_font(pdf.font_family_name, "", 8.6)
        synopsis_h = _measure_multiline_height(pdf, W_BODY, 4.1, synopsis) if synopsis else 0.0
        body_h = title_h + (2.0 if synopsis else 0.0) + synopsis_h

        spec_lines_count = sum(
            1 for v in (launch_label, dims_label, pages_label, isbn_label, binding_label) if v
        )
        specs_h = spec_lines_count * 4.3 + (6.0 if price_label else 0.0)
        if show_order_quantities and qty > 0:
            specs_h += 8.5

        cover_data = cover_results.get(idx)
        cover_draw_w = W_COVER
        cover_draw_h = 38.0
        if cover_data:
            _, cw, ch, _ = cover_data
            ratio = cw / max(1, ch)
            cover_draw_h = MAX_H_COVER
            cover_draw_w = cover_draw_h * ratio
            if cover_draw_w > W_COVER:
                cover_draw_w = W_COVER
                cover_draw_h = cover_draw_w / max(0.01, ratio)

        block_h = max(cover_draw_h, specs_h, body_h) + 6.5

        # Evita cortar um livro ao meio entre páginas
        if pdf.get_y() + block_h > PAGE_BOTTOM_LIMIT and pdf.get_y() > 35.0:
            pdf.add_page()

        start_y = pdf.get_y()

        # Coluna 1: Capa
        if cover_data:
            c_bytes, _, _, c_fmt = cover_data
            x_centered = X_COVER + (W_COVER - cover_draw_w) / 2.0
            try:
                pdf.image(
                    io.BytesIO(c_bytes),
                    x=x_centered,
                    y=start_y,
                    w=cover_draw_w,
                    h=cover_draw_h,
                    type=c_fmt,
                )
                pdf.set_draw_color(226, 232, 240)
                pdf.set_line_width(0.2)
                pdf.rect(x_centered, start_y, cover_draw_w, cover_draw_h)
            except Exception:
                _draw_cover_placeholder(pdf, X_COVER, start_y, W_COVER, 38.0, title)
        else:
            _draw_cover_placeholder(pdf, X_COVER, start_y, W_COVER, 38.0, title)

        # Coluna 2: Ficha Técnica
        spec_y = start_y
        if launch_label:
            pdf.set_xy(X_SPECS, spec_y)
            pdf.set_font(pdf.font_family_name, "B", 8.5)
            pdf.set_text_color(15, 23, 42)
            pdf.cell(W_SPECS, 4.3, launch_label)
            spec_y += 4.3

        pdf.set_font(pdf.font_family_name, "", 8.3)
        pdf.set_text_color(51, 65, 85)
        for line_txt in (dims_label, pages_label, isbn_label, binding_label):
            if line_txt:
                pdf.set_xy(X_SPECS, spec_y)
                pdf.cell(W_SPECS, 4.3, line_txt)
                spec_y += 4.3

        if price_label:
            spec_y += 1.2
            pdf.set_xy(X_SPECS, spec_y)
            pdf.set_font(pdf.font_family_name, "B", 9.5)
            pdf.set_text_color(15, 23, 42)
            pdf.cell(W_SPECS, 4.8, price_label)
            spec_y += 5.0

        if show_order_quantities and qty > 0:
            pdf.set_xy(X_SPECS, spec_y)
            pdf.set_font(pdf.font_family_name, "B", 8.0)
            pdf.set_text_color(55, 48, 163)
            disc_str = f"{discount_pct:.0f}%" if discount_pct.is_integer() else f"{discount_pct:.1f}%".replace(".", ",")
            pdf.cell(W_SPECS, 4.0, pdf._txt(f"Qtd: {qty} un. • Desc: {disc_str}"))
            spec_y += 4.0
            pdf.set_xy(X_SPECS, spec_y)
            pdf.set_font(pdf.font_family_name, "", 8.0)
            pdf.set_text_color(15, 118, 110)
            pdf.cell(W_SPECS, 4.0, pdf._txt(f"Líq.: {_format_brl(net_unit)}"))
            spec_y += 4.2

        # Coluna 3: Título + Sinopse
        pdf.set_xy(X_BODY, start_y)
        pdf.set_font(pdf.font_family_name, "B", 11.0)
        pdf.set_text_color(15, 23, 42)
        pdf.multi_cell(W_BODY, 5.0, title, align="L")

        if synopsis:
            pdf.set_xy(X_BODY, pdf.get_y() + 1.8)
            pdf.set_font(pdf.font_family_name, "", 8.6)
            pdf.set_text_color(30, 41, 59)
            pdf.multi_cell(W_BODY, 4.1, synopsis, align="L")

        body_end_y = pdf.get_y()
        actual_bottom = max(start_y + cover_draw_h, spec_y, body_end_y)

        # Linha sutil separadora entre itens (exceto no último)
        if idx < len(items) - 1:
            sep_y = actual_bottom + 3.0
            if sep_y < PAGE_BOTTOM_LIMIT - 2:
                pdf.set_draw_color(226, 232, 240)
                pdf.set_line_width(0.2)
                pdf.line(14, sep_y, 196, sep_y)
            pdf.set_y(actual_bottom + 6.5)
        else:
            pdf.set_y(actual_bottom + 6.0)

    return bytes(pdf.output())


def _draw_cover_placeholder(
    pdf: DbmCatalogPDF, x: float, y: float, w: float, h: float, title: str
) -> None:
    pdf.set_fill_color(241, 245, 249)
    pdf.set_draw_color(203, 213, 225)
    pdf.set_line_width(0.25)
    pdf.rect(x, y, w, h, style="DF")
    pdf.set_xy(x + 2, y + 10)
    pdf.set_font(pdf.font_family_name, "B", 7.0)
    pdf.set_text_color(100, 116, 139)
    pdf.multi_cell(w - 4, 3.5, pdf._txt(title[:48]), align="C")
