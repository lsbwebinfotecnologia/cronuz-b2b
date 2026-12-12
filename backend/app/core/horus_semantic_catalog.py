"""
horus_semantic_catalog.py
-------------------------
Catálogo Semântico oficial do Horus ERP (V2 Multi-Domínio):
  1. estoque_produtos      — Estoque, Preços, Custos & Editoras Multi-Filial
  2. vendas_faturamento    — Vendas Faturadas por Filial, Período, Editora & Cliente
  3. fornecedores_cadastro — Fornecedores, CNPJs, Prazos & Grupos por Filial
  4. clientes_cnpj         — Clientes & CNPJs Cadastrados (+ CNPJs das Filiais)
  5. financeiro_receber    — Contas a Receber (O que Clientes estão Devendo)
  6. financeiro_pagar      — Contas a Pagar (O que Precisamos Pagar a Fornecedores)

REGRA ARQUITETURAL:
- A IA NUNCA gera SQL livre. Ela recebe apenas o catálogo genérico + nomes das filiais
  (ZERO dados reais do Horus saem do servidor) e retorna um ReportSpec JSON validado.
- Cliques nas perguntas guiadas são processados 100% localmente pela aplicação (0 tokens Gemini).
- Contratos de Consignação permanecem bloqueados até mapeamento dedicado no SQL Server do Horus.
"""

from __future__ import annotations

import calendar
import json
import logging
import os
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

import httpx
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.horus_dynamic_report import HorusReportRun

logger = logging.getLogger("cronuz.horus_dynamic_reports")

BRT_TZ = timezone(timedelta(hours=-3))

DatasetId = Literal[
    "estoque_produtos",
    "vendas_faturamento",
    "notas_fiscais",
    "fornecedores_cadastro",
    "clientes_cnpj",
    "financeiro_receber",
    "financeiro_pagar",
    "fluxo_caixa",
]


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


def _today_brt() -> date:
    return datetime.now(BRT_TZ).date()


def default_date_range_for_days(days: int = 30) -> Tuple[str, str]:
    end = _today_brt()
    start = end - timedelta(days=max(1, days - 1))
    return start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")


def default_current_month_range() -> Tuple[str, str]:
    today = _today_brt()
    last_day = calendar.monthrange(today.year, today.month)[1]
    return f"{today.year:04d}-{today.month:02d}-01", f"{today.year:04d}-{today.month:02d}-{last_day:02d}"


# ── Helper para construir metadados de campos ────────────────────────────────
def _f(
    key: str,
    label: str,
    group: str,
    ftype: str,
    modes: List[str],
    align: Optional[str] = None,
    filterable: bool = True,
    sortable: bool = True,
    default_visible: bool = False,
    enum_options: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    eff_align = align or ("right" if ftype in ("integer", "currency", "percent", "decimal") else ("center" if ftype == "date" else "left"))
    out: Dict[str, Any] = {
        "key": key,
        "label": label,
        "group": group,
        "type": ftype,
        "align": eff_align,
        "filterable": filterable,
        "sortable": sortable,
        "default_visible": default_visible,
        "modes": modes,
    }
    if enum_options:
        out["enum_options"] = enum_options
    return out


# Opções oficiais de classificação fiscal baseadas na tabela PARAMETROS_FISCAIS do Horus
IDENTIFICADOR_FISCAL_OPTIONS: List[Dict[str, str]] = [
    {"value": "SVENDA", "label": "SVENDA — Venda / Acerto Consignação (Saída)"},
    {"value": "SCONSIG", "label": "SCONSIG — Remessa de Consignação (Saída)"},
    {"value": "SDOACAO", "label": "SDOACAO — Doação (Saída)"},
    {"value": "SDEVOLU", "label": "SDEVOLU — Devolução de Consignação (Saída)"},
    {"value": "SDEVSIM", "label": "SDEVSIM — Devolução de Compra (Saída)"},
    {"value": "SEXPOSI", "label": "SEXPOSI — Remessa Exposição / Feira"},
    {"value": "STRANSF", "label": "STRANSF — Transferência (Saída)"},
    {"value": "SDIVERSOS", "label": "SDIVERSOS — Outras Saídas"},
    {"value": "ECOMPRA", "label": "ECOMPRA — Compra / Acerto Consignação (Entrada)"},
    {"value": "ECONSIG", "label": "ECONSIG — Entrada de Consignação"},
    {"value": "EDOACAO", "label": "EDOACAO — Doação (Entrada)"},
    {"value": "EDEVOLU", "label": "EDEVOLU — Devolução de Consignação (Entrada)"},
    {"value": "EDEVSIM", "label": "EDEVSIM — Devolução de Venda (Entrada)"},
    {"value": "EDEVOEXP", "label": "EDEVOEXP — Retorno de Exposição / Feira"},
    {"value": "ETRANSF", "label": "ETRANSF — Transferência (Entrada)"},
    {"value": "ESERVICO", "label": "ESERVICO — Aquisição de Serviços"},
    {"value": "EDIVERSOS", "label": "EDIVERSOS — Outras Entradas"},
]

OPERACAO_FISCAL_SAIDA_OPTIONS: List[Dict[str, str]] = [
    {"value": "VENDA", "label": "Venda Normal (SVENDA)"},
    {"value": "ACERTO CONSIGNAÇÃO (VENDA)", "label": "Acerto de Consignação — Venda (SVENDA)"},
    {"value": "REMESSA CONSIGNAÇÃO", "label": "Remessa de Consignação (SCONSIG)"},
    {"value": "DOAÇÃO (SAÍDA)", "label": "Doação de Saída (SDOACAO)"},
    {"value": "DEVOLUÇÃO CONSIGNAÇÃO", "label": "Devolução de Consignação (SDEVOLU)"},
    {"value": "DEVOLUÇÃO DE COMPRA", "label": "Devolução de Compra (SDEVSIM)"},
    {"value": "REMESSA EXPOSIÇÃO/FEIRA", "label": "Remessa Exposição / Feira (SEXPOSI)"},
    {"value": "TRANSFERÊNCIA (SAÍDA)", "label": "Transferência de Saída (STRANSF)"},
    {"value": "OUTRAS SAÍDAS", "label": "Outras Saídas (SDIVERSOS)"},
]

OPERACAO_FISCAL_ALL_OPTIONS: List[Dict[str, str]] = OPERACAO_FISCAL_SAIDA_OPTIONS + [
    {"value": "COMPRA", "label": "Compra Normal (ECOMPRA)"},
    {"value": "ACERTO CONSIGNAÇÃO (COMPRA)", "label": "Acerto de Consignação — Compra (ECOMPRA)"},
    {"value": "ENTRADA CONSIGNAÇÃO", "label": "Entrada de Consignação (ECONSIG)"},
    {"value": "DOAÇÃO (ENTRADA)", "label": "Doação de Entrada (EDOACAO)"},
    {"value": "DEVOLUÇÃO DE VENDA", "label": "Devolução de Venda (EDEVSIM)"},
    {"value": "RETORNO EXPOSIÇÃO/FEIRA", "label": "Retorno Exposição / Feira (EDEVOEXP)"},
    {"value": "TRANSFERÊNCIA (ENTRADA)", "label": "Transferência de Entrada (ETRANSF)"},
    {"value": "SERVIÇO (ENTRADA)", "label": "Serviço / Entrada (ESERVICO)"},
    {"value": "OUTRAS ENTRADAS", "label": "Outras Entradas (EDIVERSOS)"},
]

GEROU_FINANCEIRO_OPTIONS: List[Dict[str, str]] = [
    {"value": "SIM", "label": "SIM — Gerou Financeiro (Contas a Receber / Pagar)"},
    {"value": "NÃO", "label": "NÃO — Sem Lançamento Financeiro"},
]

TIPO_NOTA_OPTIONS: List[Dict[str, str]] = [
    {"value": "EMITIDA", "label": "EMITIDA — Nota Fiscal de Saída"},
    {"value": "RECEBIDA", "label": "RECEBIDA — Nota Fiscal de Entrada"},
]

TIPO_PARCEIRO_OPTIONS: List[Dict[str, str]] = [
    {"value": "CLIENTE", "label": "CLIENTE"},
    {"value": "FORNECEDOR", "label": "FORNECEDOR"},
]

SITUACAO_NF_OPTIONS: List[Dict[str, str]] = [
    {"value": "ATIVA", "label": "ATIVA — Nota Válida"},
    {"value": "CANCELADA", "label": "CANCELADA"},
]

STATUS_TITULO_OPTIONS: List[Dict[str, str]] = [
    {"value": "ABERTO", "label": "ABERTO — Em Aberto"},
    {"value": "VENCIDO", "label": "VENCIDO — Em Atraso"},
    {"value": "PAGO", "label": "PAGO — Baixado"},
]

ORIGEM_CR_OPTIONS: List[Dict[str, str]] = [
    {"value": "VENDA (NF)", "label": "VENDA (NF) — Gerado por Nota Fiscal / Pedido"},
    {"value": "LANÇAMENTO MANUAL", "label": "LANÇAMENTO MANUAL — Avulso sem NF"},
]

ORIGEM_CP_OPTIONS: List[Dict[str, str]] = [
    {"value": "COMPRA (NF)", "label": "COMPRA (NF) — Gerado por Nota Fiscal"},
    {"value": "PROJEÇÃO", "label": "PROJEÇÃO — Lançamento de Projeção Financeira"},
    {"value": "LANÇAMENTO MANUAL", "label": "LANÇAMENTO MANUAL — Avulso sem NF/Projeção"},
]

ORIGEM_FLUXO_OPTIONS: List[Dict[str, str]] = [
    {"value": "VENDA (NF)", "label": "VENDA (NF) — Recebível de Venda"},
    {"value": "COMPRA (NF)", "label": "COMPRA (NF) — Pagamento de Compra / NF"},
    {"value": "PROJEÇÃO", "label": "PROJEÇÃO — Lançamento de Projeção"},
    {"value": "LANÇAMENTO MANUAL", "label": "LANÇAMENTO MANUAL — Lançamento Avulso"},
]

DIRECAO_FLUXO_OPTIONS: List[Dict[str, str]] = [
    {"value": "ENTRADA", "label": "ENTRADA — Contas a Receber"},
    {"value": "SAÍDA", "label": "SAÍDA — Contas a Pagar"},
]


# ── Definição dos 6 Domínios Homologados ─────────────────────────────────────
DATASETS: Dict[str, Dict[str, Any]] = {
    # 1. ESTOQUE & PRODUTOS
    "estoque_produtos": {
        "id": "estoque_produtos",
        "label": "Estoque, Preços & Custos",
        "short_label": "Estoque",
        "description": "Produtos, ISBN, saldos por filial/local, preço de capa, custo médio, margem e valorização por editora.",
        "requires_date_range": False,
        "supports_date_range": False,
        "supports_branches": True,
        "default_group_by": "NONE",
        "default_sort_by": "saldo_disponivel",
        "default_sort_dir": "DESC",
        "default_filters": [{"field": "saldo_disponivel", "operator": "gt", "value": 0}],
        "kpi_labels": [
            ("Registros / SKUs", "total_rows", "integer", "SKUs ativos", "total_skus"),
            ("Unidades Disponíveis", "metric_1", "integer", "Saldo Físico", "metric_2"),
            ("Valor Estoque (Custo)", "metric_3", "currency", "Base: Custo Médio", None),
            ("Valor Estoque (Capa)", "metric_4", "currency", "Base: Preço de Capa", None),
        ],
        "group_modes": [
            {"id": "NONE", "label": "Analítico por Item e Filial", "description": "1 linha por produto em cada filial selecionada."},
            {"id": "ITEM", "label": "Consolidado por Item", "description": "Soma os saldos das filiais selecionadas por produto."},
            {"id": "EDITORA", "label": "Resumo por Editora", "description": "Total de SKUs, unidades e valorização por editora."},
            {"id": "GENERO", "label": "Resumo por Gênero / Assunto", "description": "Total de SKUs, unidades e valorização por gênero / categoria."},
            {"id": "FILIAL", "label": "Resumo por Filial", "description": "Comparativo consolidado entre filiais."},
        ],
        "default_columns_by_group": {
            "NONE": ["isbn", "titulo", "editora", "assunto", "filial_nome", "saldo_disponivel", "preco_capa", "custo_medio", "valor_estoque_custo"],
            "ITEM": ["isbn", "titulo", "editora", "assunto", "saldo_disponivel", "preco_capa", "custo_medio", "valor_estoque_custo"],
            "EDITORA": ["editora", "qtd_skus", "saldo_disponivel", "saldo_fisico", "valor_estoque_custo", "valor_estoque_capa", "margem_bruta_pct"],
            "GENERO": ["assunto", "qtd_skus", "saldo_disponivel", "saldo_fisico", "valor_estoque_custo", "valor_estoque_capa", "margem_bruta_pct"],
            "FILIAL": ["filial_nome", "qtd_skus", "saldo_disponivel", "saldo_fisico", "valor_estoque_custo", "valor_estoque_capa"],
        },
        "fields": {
            "cod_item": _f("cod_item", "Cód. Horus", "Identificação", "code", ["NONE", "ITEM"], align="right"),
            "isbn": _f("isbn", "ISBN / EAN", "Identificação", "code", ["NONE", "ITEM"], default_visible=True),
            "titulo": _f("titulo", "Título do Produto", "Identificação", "text", ["NONE", "ITEM"], default_visible=True),
            "editora": _f("editora", "Editora / Selo", "Classificação", "text", ["NONE", "ITEM", "EDITORA"], default_visible=True),
            "assunto": _f("assunto", "Gênero / Assunto", "Classificação", "text", ["NONE", "ITEM", "GENERO"], default_visible=True),
            "situacao": _f("situacao", "Situação", "Classificação", "text", ["NONE", "ITEM"], align="center"),
            "qtd_caixa": _f("qtd_caixa", "Qtd/Caixa", "Identificação", "integer", ["NONE", "ITEM"]),
            "filial_nome": _f("filial_nome", "Filial", "Filial", "text", ["NONE", "FILIAL"], filterable=False, default_visible=True),
            "qtd_skus": _f("qtd_skus", "Qtd. SKUs", "Estoque", "integer", ["EDITORA", "GENERO", "FILIAL"], filterable=False),
            "saldo_disponivel": _f("saldo_disponivel", "Saldo Disponível", "Estoque", "integer", ["NONE", "ITEM", "EDITORA", "GENERO", "FILIAL"], default_visible=True),
            "saldo_fisico": _f("saldo_fisico", "Saldo Físico", "Estoque", "integer", ["NONE", "ITEM", "EDITORA", "GENERO", "FILIAL"]),
            "saldo_consignado_recebido": _f("saldo_consignado_recebido", "Consig. Recebido (Ref.)", "Estoque", "integer", ["NONE", "ITEM", "EDITORA", "GENERO", "FILIAL"]),
            "saldo_consignado_enviado": _f("saldo_consignado_enviado", "Consig. Enviado (Ref.)", "Estoque", "integer", ["NONE", "ITEM", "EDITORA", "GENERO", "FILIAL"]),
            "preco_capa": _f("preco_capa", "Preço de Capa", "Preços & Custos", "currency", ["NONE", "ITEM", "EDITORA", "GENERO", "FILIAL"], default_visible=True),
            "custo_medio": _f("custo_medio", "Custo Médio", "Preços & Custos", "currency", ["NONE", "ITEM", "EDITORA", "GENERO", "FILIAL"], default_visible=True),
            "valor_estoque_custo": _f("valor_estoque_custo", "Valor Estoque (Custo)", "Preços & Custos", "currency", ["NONE", "ITEM", "EDITORA", "GENERO", "FILIAL"], default_visible=True),
            "valor_estoque_capa": _f("valor_estoque_capa", "Valor Estoque (Capa)", "Preços & Custos", "currency", ["NONE", "ITEM", "EDITORA", "GENERO", "FILIAL"]),
            "margem_bruta_pct": _f("margem_bruta_pct", "Margem Bruta %", "Preços & Custos", "percent", ["NONE", "ITEM", "EDITORA", "GENERO", "FILIAL"]),
        },
    },

    # 2. VENDAS FATURADAS (Confiável: PARAMETROS_FISCAIS + Financeiro CR)
    "vendas_faturamento": {
        "id": "vendas_faturamento",
        "label": "Vendas Faturadas",
        "short_label": "Vendas",
        "description": "Vendas confiáveis por período, filial, local de estoque, produto, editora ou cliente — com descontos, devoluções de vendas (NF_MESTRE emitidas + NF_ENTRADA recebidas) e Venda Líquida Real.",
        "requires_date_range": True,
        "supports_date_range": True,
        "supports_branches": True,
        "default_group_by": "ITEM",
        "default_sort_by": "venda_liquida_real",
        "default_sort_dir": "DESC",
        "default_filters": [
            {"field": "identificador_fiscal", "operator": "eq", "value": "SVENDA"},
            {"field": "gerou_financeiro", "operator": "eq", "value": "SIM"},
        ],
        "kpi_labels": [
            ("Registros", "total_rows", "integer", "NFs de Venda", "total_skus"),
            ("Exemplares Vendidos", "metric_1", "integer", "Devolvidos", "qtd_devolvida"),
            ("Venda Líquida (Faturada)", "metric_4", "currency", "Devoluções (Emit. + Rec.)", "valor_devolvido"),
            ("Venda Líquida Real", "venda_liquida_real", "currency", "Desconto Médio %", "metric_2_pct"),
        ],
        "group_modes": [
            {"id": "ITEM", "label": "Ranking por Produto (ISBN)", "description": "Consolida unidades vendidas, devoluções (NF emitida + recebida) e venda líquida real por título."},
            {"id": "EDITORA", "label": "Vendas por Editora", "description": "Total vendido, devoluções e faturamento líquido real por editora."},
            {"id": "GENERO", "label": "Vendas por Gênero / Assunto", "description": "Total vendido, devoluções e faturamento líquido real por gênero / categoria."},
            {"id": "CLIENTE", "label": "Vendas por Cliente", "description": "Ranking de clientes por faturamento, devoluções e venda líquida real."},
            {"id": "LOCAL_ESTOQUE", "label": "Vendas por Local de Estoque", "description": "Consolida vendas e devoluções por Local de Estoque (Pedido de Venda / NF Entrada)."},
            {"id": "OPERACAO", "label": "Resumo por Operação Fiscal", "description": "Separa Venda Normal, Acerto de Consignação e Devoluções (Emitidas × Recebidas)."},
            {"id": "FILIAL", "label": "Vendas por Filial", "description": "Comparativo de faturamento, devoluções e venda líquida real entre filiais."},
            {"id": "NONE", "label": "Analítico por NF e Item", "description": "Detalhamento completo nota a nota e item a item (vendas e devoluções)."},
        ],
        "default_columns_by_group": {
            "NONE": ["data_emissao", "nro_nf", "operacao_fiscal", "gerou_financeiro", "filial_nome", "local_estoque", "cliente_nome", "isbn", "titulo", "editora", "assunto", "qtd_vendida", "valor_liquido", "qtd_devolvida", "valor_devolvido", "venda_liquida_real"],
            "ITEM": ["isbn", "titulo", "editora", "assunto", "qtd_vendida", "qtd_devolvida", "qtd_nfs", "valor_liquido", "valor_devolvido", "venda_liquida_real"],
            "EDITORA": ["editora", "qtd_skus", "qtd_vendida", "qtd_devolvida", "valor_liquido", "valor_devolvido", "venda_liquida_real", "desconto_pct"],
            "GENERO": ["assunto", "qtd_skus", "qtd_vendida", "qtd_devolvida", "valor_liquido", "valor_devolvido", "venda_liquida_real", "desconto_pct"],
            "CLIENTE": ["cliente_nome", "cliente_documento", "qtd_nfs", "qtd_vendida", "qtd_devolvida", "valor_liquido", "valor_devolvido", "venda_liquida_real"],
            "LOCAL_ESTOQUE": ["filial_nome", "cod_local", "local_estoque", "qtd_nfs", "qtd_vendida", "qtd_devolvida", "valor_liquido", "valor_devolvido", "venda_liquida_real"],
            "OPERACAO": ["identificador_fiscal", "operacao_fiscal", "qtd_nfs", "qtd_skus", "qtd_vendida", "qtd_devolvida", "valor_liquido", "valor_devolvido", "venda_liquida_real"],
            "FILIAL": ["filial_nome", "qtd_nfs", "qtd_skus", "qtd_vendida", "qtd_devolvida", "valor_liquido", "valor_devolvido", "venda_liquida_real"],
        },
        "fields": {
            "data_emissao": _f("data_emissao", "Data Emissão", "Nota Fiscal", "date", ["NONE"], filterable=False, default_visible=True),
            "nro_nf": _f("nro_nf", "Nº Nota Fiscal", "Nota Fiscal", "code", ["NONE"], align="right"),
            "identificador_fiscal": _f(
                "identificador_fiscal",
                "Identificador Fiscal",
                "Parâmetro Fiscal",
                "code",
                ["NONE", "OPERACAO"],
                align="center",
                enum_options=[o for o in IDENTIFICADOR_FISCAL_OPTIONS if o["value"].startswith("S")],
            ),
            "operacao_fiscal": _f(
                "operacao_fiscal",
                "Operação Fiscal",
                "Parâmetro Fiscal",
                "text",
                ["NONE", "OPERACAO"],
                default_visible=True,
                enum_options=OPERACAO_FISCAL_SAIDA_OPTIONS,
            ),
            "parametro_fiscal": _f("parametro_fiscal", "Parâmetro Fiscal (Horus)", "Parâmetro Fiscal", "text", ["NONE"]),
            "gerou_financeiro": _f(
                "gerou_financeiro",
                "Gerou Financeiro (CR)",
                "Parâmetro Fiscal",
                "text",
                ["NONE"],
                align="center",
                default_visible=True,
                enum_options=GEROU_FINANCEIRO_OPTIONS,
            ),
            "cfop": _f("cfop", "CFOP", "Nota Fiscal", "code", ["NONE"], align="center"),
            "filial_nome": _f("filial_nome", "Filial", "Filial", "text", ["NONE", "FILIAL", "LOCAL_ESTOQUE"], filterable=False, default_visible=True),
            "cod_local": _f("cod_local", "Cód. Local Estoque", "Local de Estoque", "code", ["NONE", "LOCAL_ESTOQUE"], align="right"),
            "local_estoque": _f("local_estoque", "Local de Estoque", "Local de Estoque", "text", ["NONE", "LOCAL_ESTOQUE"], default_visible=True),
            "cod_cli": _f("cod_cli", "Cód. Cliente", "Cliente", "code", ["NONE", "CLIENTE"], align="right"),
            "cliente_nome": _f("cliente_nome", "Cliente", "Cliente", "text", ["NONE", "CLIENTE"], default_visible=True),
            "cliente_documento": _f("cliente_documento", "CNPJ / CPF", "Cliente", "code", ["NONE", "CLIENTE"]),
            "isbn": _f("isbn", "ISBN / EAN", "Produto", "code", ["NONE", "ITEM"], default_visible=True),
            "titulo": _f("titulo", "Título do Produto", "Produto", "text", ["NONE", "ITEM"], default_visible=True),
            "editora": _f("editora", "Editora / Selo", "Produto", "text", ["NONE", "ITEM", "EDITORA"], default_visible=True),
            "assunto": _f("assunto", "Gênero / Assunto", "Produto", "text", ["NONE", "ITEM", "GENERO"], default_visible=True),
            "qtd_nfs": _f("qtd_nfs", "Qtd. NFs", "Métricas", "integer", ["ITEM", "EDITORA", "GENERO", "CLIENTE", "LOCAL_ESTOQUE", "OPERACAO", "FILIAL"], filterable=False),
            "qtd_skus": _f("qtd_skus", "Qtd. Títulos", "Métricas", "integer", ["EDITORA", "GENERO", "CLIENTE", "LOCAL_ESTOQUE", "OPERACAO", "FILIAL"], filterable=False),
            "qtd_vendida": _f("qtd_vendida", "Qtd. Vendida", "Métricas", "integer", ["NONE", "ITEM", "EDITORA", "GENERO", "CLIENTE", "LOCAL_ESTOQUE", "OPERACAO", "FILIAL"], default_visible=True),
            "qtd_devolvida": _f("qtd_devolvida", "Qtd. Devolvida", "Devoluções", "integer", ["NONE", "ITEM", "EDITORA", "GENERO", "CLIENTE", "LOCAL_ESTOQUE", "OPERACAO", "FILIAL"], default_visible=True),
            "preco_unitario": _f("preco_unitario", "Preço Médio Líq.", "Métricas", "currency", ["NONE", "ITEM", "EDITORA", "GENERO", "CLIENTE", "LOCAL_ESTOQUE", "OPERACAO", "FILIAL"]),
            "valor_bruto": _f("valor_bruto", "Valor Bruto", "Métricas", "currency", ["NONE", "ITEM", "EDITORA", "GENERO", "CLIENTE", "LOCAL_ESTOQUE", "OPERACAO", "FILIAL"]),
            "valor_liquido": _f("valor_liquido", "Valor Líquido", "Métricas", "currency", ["NONE", "ITEM", "EDITORA", "GENERO", "CLIENTE", "LOCAL_ESTOQUE", "OPERACAO", "FILIAL"], default_visible=True),
            "valor_devolvido": _f("valor_devolvido", "Devoluções (R$)", "Devoluções", "currency", ["NONE", "ITEM", "EDITORA", "GENERO", "CLIENTE", "LOCAL_ESTOQUE", "OPERACAO", "FILIAL"], default_visible=True),
            "venda_liquida_real": _f("venda_liquida_real", "Venda Líq. Real", "Métricas", "currency", ["NONE", "ITEM", "EDITORA", "GENERO", "CLIENTE", "LOCAL_ESTOQUE", "OPERACAO", "FILIAL"], default_visible=True),
            "desconto_pct": _f("desconto_pct", "Desconto Médio %", "Métricas", "percent", ["NONE", "ITEM", "EDITORA", "GENERO", "CLIENTE", "LOCAL_ESTOQUE", "OPERACAO", "FILIAL"]),
        },
    },

    # 3. NOTAS FISCAIS (EMITIDAS & RECEBIDAS — COM DRILL-DOWN DE ITENS & FINANCEIRO)
    "notas_fiscais": {
        "id": "notas_fiscais",
        "label": "Notas Fiscais (Emitidas & Recebidas)",
        "short_label": "Notas Fiscais",
        "description": "Consulta completa de notas emitidas e recebidas por período, operação fiscal (SVENDA, ECOMPRA, SCONSIG, SDOACAO, EDOACAO), volume, financeiro gerado e itens da nota.",
        "requires_date_range": True,
        "supports_date_range": True,
        "supports_branches": True,
        "supports_drilldown": True,
        "default_group_by": "NONE",
        "default_sort_by": "data_emissao",
        "default_sort_dir": "DESC",
        "default_filters": [
            {"field": "situacao_nf", "operator": "eq", "value": "ATIVA"},
        ],
        "kpi_labels": [
            ("Notas Fiscais", "total_rows", "integer", "Com Financeiro", "total_skus"),
            ("Total de Volumes", "metric_1", "integer", "Exemplares", "metric_2"),
            ("Valor Bruto das Notas", "metric_3", "currency", "No período filtrado", None),
            ("Valor Líquido das Notas", "metric_4", "currency", "Total líquido", None),
        ],
        "group_modes": [
            {"id": "NONE", "label": "Lista de Notas Fiscais (Clique para Itens)", "description": "1 linha por nota (emitida e/ou recebida). Clique na nota para abrir cabeçalho, financeiro e itens."},
            {"id": "OPERACAO", "label": "Resumo por Operação Fiscal", "description": "Separa Vendas, Compras, Remessas, Acertos de Consignação, Doações e Devoluções."},
            {"id": "PARCEIRO", "label": "Resumo por Cliente / Fornecedor", "description": "Total de notas emitidas, recebidas, volumes e valores por cliente ou fornecedor."},
            {"id": "FILIAL", "label": "Resumo por Filial", "description": "Comparativo consolidado de notas emitidas e recebidas entre filiais."},
        ],
        "default_columns_by_group": {
            "NONE": ["tipo_nota", "data_emissao", "nro_nf", "serie", "filial_nome", "tipo_parceiro", "parceiro_nome", "operacao_fiscal", "gerou_financeiro", "volume_nf", "qtd_exemplares", "valor_liquido"],
            "OPERACAO": ["tipo_nota", "identificador_fiscal", "operacao_fiscal", "qtd_nfs", "qtd_com_financeiro", "volume_nf", "qtd_exemplares", "valor_bruto", "valor_liquido"],
            "PARCEIRO": ["tipo_parceiro", "parceiro_nome", "parceiro_documento", "qtd_emitidas", "qtd_recebidas", "qtd_nfs", "volume_nf", "valor_liquido"],
            "FILIAL": ["filial_nome", "qtd_emitidas", "qtd_recebidas", "qtd_nfs", "qtd_com_financeiro", "volume_nf", "valor_bruto", "valor_liquido"],
        },
        "fields": {
            "tipo_nota": _f(
                "tipo_nota",
                "Tipo (Emitida/Recebida)",
                "Nota Fiscal",
                "text",
                ["NONE", "OPERACAO"],
                align="center",
                default_visible=True,
                enum_options=TIPO_NOTA_OPTIONS,
            ),
            "data_emissao": _f("data_emissao", "Data Emissão", "Nota Fiscal", "date", ["NONE"], filterable=False, default_visible=True),
            "data_recepcao": _f("data_recepcao", "Data Recepção / Saída", "Nota Fiscal", "date", ["NONE"], filterable=False),
            "nro_nf": _f("nro_nf", "Nº Nota Fiscal", "Nota Fiscal", "code", ["NONE"], align="right", default_visible=True),
            "serie": _f("serie", "Série", "Nota Fiscal", "code", ["NONE"], align="center"),
            "situacao_nf": _f(
                "situacao_nf",
                "Situação NF",
                "Nota Fiscal",
                "text",
                ["NONE"],
                align="center",
                enum_options=SITUACAO_NF_OPTIONS,
            ),
            "cod_pedido": _f("cod_pedido", "Nº Pedido", "Nota Fiscal", "code", ["NONE"], align="right"),
            "chave_nfe": _f("chave_nfe", "Chave NFe", "Nota Fiscal", "code", ["NONE"]),
            "filial_nome": _f("filial_nome", "Filial", "Filial", "text", ["NONE", "FILIAL"], filterable=False, default_visible=True),
            "tipo_parceiro": _f(
                "tipo_parceiro",
                "Tipo Parceiro",
                "Cliente / Fornecedor",
                "text",
                ["NONE", "PARCEIRO"],
                align="center",
                default_visible=True,
                enum_options=TIPO_PARCEIRO_OPTIONS,
            ),
            "cod_parceiro": _f("cod_parceiro", "Cód. Parceiro", "Cliente / Fornecedor", "code", ["NONE", "PARCEIRO"], align="right"),
            "parceiro_nome": _f("parceiro_nome", "Cliente / Fornecedor", "Cliente / Fornecedor", "text", ["NONE", "PARCEIRO"], default_visible=True),
            "parceiro_documento": _f("parceiro_documento", "CNPJ / CPF", "Cliente / Fornecedor", "code", ["NONE", "PARCEIRO"]),
            "identificador_fiscal": _f(
                "identificador_fiscal",
                "Identificador Fiscal",
                "Parâmetro Fiscal",
                "code",
                ["NONE", "OPERACAO"],
                align="center",
                enum_options=IDENTIFICADOR_FISCAL_OPTIONS,
            ),
            "operacao_fiscal": _f(
                "operacao_fiscal",
                "Operação Fiscal",
                "Parâmetro Fiscal",
                "text",
                ["NONE", "OPERACAO"],
                default_visible=True,
                enum_options=OPERACAO_FISCAL_ALL_OPTIONS,
            ),
            "parametro_fiscal": _f("parametro_fiscal", "Parâmetro Fiscal (Horus)", "Parâmetro Fiscal", "text", ["NONE"]),
            "cfop": _f("cfop", "CFOP", "Parâmetro Fiscal", "code", ["NONE"], align="center"),
            "gerou_financeiro": _f(
                "gerou_financeiro",
                "Gerou Financeiro",
                "Financeiro",
                "text",
                ["NONE"],
                align="center",
                default_visible=True,
                enum_options=GEROU_FINANCEIRO_OPTIONS,
            ),
            "qtd_titulos_fin": _f("qtd_titulos_fin", "Qtd. Títulos Fin.", "Financeiro", "integer", ["NONE", "OPERACAO", "PARCEIRO", "FILIAL"]),
            "valor_financeiro": _f("valor_financeiro", "Valor Financeiro", "Financeiro", "currency", ["NONE", "OPERACAO", "PARCEIRO", "FILIAL"]),
            "volume_nf": _f("volume_nf", "Volumes", "Logística & Itens", "integer", ["NONE", "OPERACAO", "PARCEIRO", "FILIAL"], default_visible=True),
            "peso_bruto": _f("peso_bruto", "Peso Bruto (kg)", "Logística & Itens", "decimal", ["NONE"]),
            "qtd_itens": _f("qtd_itens", "Qtd. Itens (SKUs)", "Logística & Itens", "integer", ["NONE", "OPERACAO", "PARCEIRO", "FILIAL"]),
            "qtd_exemplares": _f("qtd_exemplares", "Qtd. Exemplares", "Logística & Itens", "integer", ["NONE", "OPERACAO", "PARCEIRO", "FILIAL"], default_visible=True),
            "qtd_nfs": _f("qtd_nfs", "Qtd. Notas", "Métricas", "integer", ["OPERACAO", "PARCEIRO", "FILIAL"], filterable=False),
            "qtd_emitidas": _f("qtd_emitidas", "Notas Emitidas", "Métricas", "integer", ["PARCEIRO", "FILIAL"], filterable=False),
            "qtd_recebidas": _f("qtd_recebidas", "Notas Recebidas", "Métricas", "integer", ["PARCEIRO", "FILIAL"], filterable=False),
            "qtd_com_financeiro": _f("qtd_com_financeiro", "NFs c/ Financeiro", "Financeiro", "integer", ["OPERACAO", "PARCEIRO", "FILIAL"], filterable=False),
            "valor_bruto": _f("valor_bruto", "Valor Bruto", "Valores", "currency", ["NONE", "OPERACAO", "PARCEIRO", "FILIAL"]),
            "valor_desconto": _f("valor_desconto", "Desconto", "Valores", "currency", ["NONE", "OPERACAO", "PARCEIRO", "FILIAL"]),
            "valor_frete": _f("valor_frete", "Frete", "Valores", "currency", ["NONE", "OPERACAO", "PARCEIRO", "FILIAL"]),
            "valor_liquido": _f("valor_liquido", "Valor Líquido", "Valores", "currency", ["NONE", "OPERACAO", "PARCEIRO", "FILIAL"], default_visible=True),
        },
    },

    # 3. FORNECEDORES
    "fornecedores_cadastro": {
        "id": "fornecedores_cadastro",
        "label": "Fornecedores",
        "short_label": "Fornecedores",
        "description": "Cadastro de fornecedores por filial, CNPJs, grupos, prazos de pagamento/entrega e editoras vinculadas.",
        "requires_date_range": False,
        "supports_date_range": False,
        "supports_branches": True,
        "default_group_by": "NONE",
        "default_sort_by": "razao_social",
        "default_sort_dir": "ASC",
        "default_filters": [],
        "kpi_labels": [
            ("Fornecedores", "total_rows", "integer", "Com CNPJ preenchido", "total_skus"),
            ("Vínculos c/ Editoras", "metric_1", "integer", "Prazo Médio Entrega (d)", "metric_2"),
            ("Faturamento Mín. Médio", "metric_3", "currency", "Entre os com mínimo", None),
            ("Grupos Distintos", "metric_4", "integer", "Classificação Horus", None),
        ],
        "group_modes": [
            {"id": "NONE", "label": "Lista de Fornecedores", "description": "Cadastro completo de fornecedores da(s) filial(is)."},
            {"id": "GRUPO", "label": "Resumo por Grupo", "description": "Quantidade de fornecedores e vínculos por grupo."},
            {"id": "FILIAL", "label": "Resumo por Filial", "description": "Quantidade de fornecedores cadastrados em cada filial."},
        ],
        "default_columns_by_group": {
            "NONE": ["filial_nome", "cod_fornecedor", "razao_social", "nome_fantasia", "cnpj", "grupo_fornecedor", "email", "prazo_pagamentos", "qtd_editoras"],
            "GRUPO": ["grupo_fornecedor", "qtd_fornecedores", "qtd_editoras"],
            "FILIAL": ["filial_nome", "qtd_fornecedores", "qtd_editoras"],
        },
        "fields": {
            "filial_nome": _f("filial_nome", "Filial", "Filial", "text", ["NONE", "FILIAL"], filterable=False, default_visible=True),
            "cod_fornecedor": _f("cod_fornecedor", "Cód. Fornecedor", "Identificação", "code", ["NONE"], align="right", default_visible=True),
            "razao_social": _f("razao_social", "Razão Social", "Identificação", "text", ["NONE"], default_visible=True),
            "nome_fantasia": _f("nome_fantasia", "Nome Fantasia", "Identificação", "text", ["NONE"], default_visible=True),
            "cnpj": _f("cnpj", "CNPJ / CPF", "Identificação", "code", ["NONE"], default_visible=True),
            "grupo_fornecedor": _f("grupo_fornecedor", "Grupo", "Classificação", "text", ["NONE", "GRUPO"], default_visible=True),
            "email": _f("email", "E-mail", "Contato", "text", ["NONE"]),
            "prazo_pagamentos": _f("prazo_pagamentos", "Prazo Pagamento", "Comercial", "text", ["NONE"]),
            "prazo_entrega": _f("prazo_entrega", "Prazo Entrega (d)", "Comercial", "integer", ["NONE"]),
            "faturamento_minimo": _f("faturamento_minimo", "Faturamento Mínimo", "Comercial", "currency", ["NONE"]),
            "qtd_fornecedores": _f("qtd_fornecedores", "Qtd. Fornecedores", "Métricas", "integer", ["GRUPO", "FILIAL"], filterable=False),
            "qtd_editoras": _f("qtd_editoras", "Editoras Vinculadas", "Métricas", "integer", ["NONE", "GRUPO", "FILIAL"]),
        },
    },

    # 4. CLIENTES & CNPJs
    "clientes_cnpj": {
        "id": "clientes_cnpj",
        "label": "Clientes & CNPJs",
        "short_label": "Clientes / CNPJs",
        "description": "Clientes cadastrados (CNPJ/CPF, cidade, UF, e-mail, situação) e CNPJs oficiais das filiais cadastradas.",
        "requires_date_range": False,
        "supports_date_range": False,
        "supports_branches": True,
        "default_group_by": "NONE",
        "default_sort_by": "razao_social",
        "default_sort_dir": "ASC",
        "default_filters": [{"field": "situacao", "operator": "eq", "value": "ATIVO"}],
        "kpi_labels": [
            ("Cadastros Listados", "total_rows", "integer", "Ativos", "total_skus"),
            ("Pessoas Jurídicas (CNPJ)", "metric_1", "integer", "Pessoas Físicas (CPF)", "metric_2"),
            ("Estados (UF)", "metric_3", "integer", "Abrangência", None),
            ("Com E-mail", "metric_4", "integer", "Base contatável", None),
        ],
        "group_modes": [
            {"id": "NONE", "label": "Lista de Clientes (CNPJ / CPF)", "description": "Clientes cadastrados no Horus com documento, cidade e UF."},
            {"id": "UF", "label": "Resumo por Estado (UF)", "description": "Distribuição de clientes PJ e PF por UF."},
            {"id": "FILIAIS_EMPRESA", "label": "CNPJs das Filiais Cadastradas", "description": "Lista oficial das filiais da empresa e seus CNPJs no Horus."},
        ],
        "default_columns_by_group": {
            "NONE": ["cod_cli", "razao_social", "nome_fantasia", "documento", "tipo_pessoa", "cidade", "uf", "email", "situacao"],
            "UF": ["uf", "qtd_cadastros", "qtd_pj", "qtd_pf"],
            "FILIAIS_EMPRESA": ["filial_nome", "documento", "situacao"],
        },
        "fields": {
            "filial_nome": _f("filial_nome", "Filial", "Filial", "text", ["FILIAIS_EMPRESA"], filterable=False, default_visible=True),
            "cod_cli": _f("cod_cli", "Cód. Cliente", "Identificação", "code", ["NONE"], align="right", default_visible=True),
            "razao_social": _f("razao_social", "Razão Social / Nome", "Identificação", "text", ["NONE"], default_visible=True),
            "nome_fantasia": _f("nome_fantasia", "Nome Fantasia", "Identificação", "text", ["NONE"], default_visible=True),
            "documento": _f("documento", "CNPJ / CPF", "Identificação", "code", ["NONE", "FILIAIS_EMPRESA"], default_visible=True),
            "tipo_pessoa": _f("tipo_pessoa", "Tipo (PJ/PF)", "Classificação", "text", ["NONE"], align="center"),
            "situacao": _f("situacao", "Situação", "Classificação", "text", ["NONE", "FILIAIS_EMPRESA"], align="center"),
            "email": _f("email", "E-mail", "Contato", "text", ["NONE"]),
            "cidade": _f("cidade", "Cidade", "Endereço", "text", ["NONE"]),
            "uf": _f("uf", "UF", "Endereço", "text", ["NONE", "UF"], align="center"),
            "cep": _f("cep", "CEP", "Endereço", "code", ["NONE"]),
            "qtd_cadastros": _f("qtd_cadastros", "Total Cadastros", "Métricas", "integer", ["UF"], filterable=False),
            "qtd_pj": _f("qtd_pj", "Total PJ (CNPJ)", "Métricas", "integer", ["UF"], filterable=False),
            "qtd_pf": _f("qtd_pf", "Total PF (CPF)", "Métricas", "integer", ["UF"], filterable=False),
        },
    },

    # 5. FINANCEIRO — CONTAS A RECEBER (CLIENTES)
    "financeiro_receber": {
        "id": "financeiro_receber",
        "label": "Contas a Receber (Clientes)",
        "short_label": "A Receber",
        "description": "Títulos em aberto, vencidos ou pagos de clientes por filial — com forma de recebimento e origem (Venda NF x Lançamento Manual).",
        "requires_date_range": False,
        "supports_date_range": True,
        "supports_branches": True,
        "default_group_by": "CLIENTE",
        "default_sort_by": "saldo_aberto",
        "default_sort_dir": "DESC",
        "default_filters": [{"field": "status_titulo", "operator": "eq", "value": "ABERTO"}],
        "kpi_labels": [
            ("Registros / Clientes", "total_rows", "integer", "Qtd. Títulos", "total_skus"),
            ("Títulos Vencidos", "metric_1", "integer", "Valor Vencido", "metric_2_money"),
            ("Saldo Total em Aberto", "metric_3", "currency", "Total a receber", None),
            ("Valor Total Pago", "metric_4", "currency", "No escopo filtrado", None),
        ],
        "group_modes": [
            {"id": "CLIENTE", "label": "Resumo por Cliente (Saldo Devedor)", "description": "Total devido, títulos em aberto e vencidos por cliente."},
            {"id": "FORMA_PAGTO", "label": "Resumo por Forma de Recebimento", "description": "Consolida valores por classificação/forma de recebimento (Boleto, Cartão, Pix, etc.)."},
            {"id": "ORIGEM", "label": "Resumo por Origem (Venda x Manual)", "description": "Separa títulos originados de Venda (NF) versus lançamentos manuais."},
            {"id": "NONE", "label": "Analítico Título a Título", "description": "Cada lançamento financeiro com NF, forma de recebimento, origem, vencimento e atraso."},
            {"id": "FILIAL", "label": "Resumo por Filial", "description": "Total a receber e vencido consolidado por filial."},
        ],
        "default_columns_by_group": {
            "NONE": ["filial_nome", "nro_lancamento", "origem_lancamento", "forma_pagto_nome", "cliente_nome", "nro_nf", "status_titulo", "data_vencimento", "dias_atraso", "valor_liquido", "saldo_aberto"],
            "CLIENTE": ["cliente_nome", "cliente_documento", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
            "FORMA_PAGTO": ["forma_pagto_nome", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
            "ORIGEM": ["origem_lancamento", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
            "FILIAL": ["filial_nome", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
        },
        "fields": {
            "filial_nome": _f("filial_nome", "Filial", "Filial", "text", ["NONE", "FILIAL"], filterable=False, default_visible=True),
            "nro_lancamento": _f("nro_lancamento", "Nº Lançamento", "Título", "code", ["NONE"], align="right"),
            "nro_nf": _f("nro_nf", "Nº Nota Fiscal", "Título", "code", ["NONE"], align="right"),
            "cod_pedido": _f("cod_pedido", "Nº Pedido", "Título", "code", ["NONE"], align="right"),
            "origem_lancamento": _f("origem_lancamento", "Origem do Lançamento", "Classificação", "text", ["NONE", "ORIGEM"], align="center", default_visible=True, enum_options=ORIGEM_CR_OPTIONS),
            "forma_pagto_nome": _f("forma_pagto_nome", "Forma de Recebimento", "Classificação", "text", ["NONE", "FORMA_PAGTO"], default_visible=True),
            "cod_cli": _f("cod_cli", "Cód. Cliente", "Cliente", "code", ["NONE", "CLIENTE"], align="right"),
            "cliente_nome": _f("cliente_nome", "Cliente", "Cliente", "text", ["NONE", "CLIENTE"], default_visible=True),
            "cliente_documento": _f("cliente_documento", "CNPJ / CPF", "Cliente", "code", ["NONE", "CLIENTE"]),
            "status_titulo": _f("status_titulo", "Situação (ABERTO/VENCIDO/PAGO)", "Status", "text", ["NONE"], align="center", enum_options=STATUS_TITULO_OPTIONS),
            "data_vencimento": _f("data_vencimento", "Vencimento", "Datas", "date", ["NONE"], filterable=False),
            "data_pagamento": _f("data_pagamento", "Pagamento", "Datas", "date", ["NONE"], filterable=False),
            "dias_atraso": _f("dias_atraso", "Dias Atraso", "Status", "integer", ["NONE"]),
            "qtd_titulos": _f("qtd_titulos", "Qtd. Títulos", "Valores", "integer", ["CLIENTE", "FORMA_PAGTO", "ORIGEM", "FILIAL"], filterable=False),
            "qtd_vencidos": _f("qtd_vencidos", "Qtd. Vencidos", "Valores", "integer", ["CLIENTE", "FORMA_PAGTO", "ORIGEM", "FILIAL"], filterable=False),
            "valor_original": _f("valor_original", "Valor Original", "Valores", "currency", ["NONE", "CLIENTE", "FORMA_PAGTO", "ORIGEM", "FILIAL"]),
            "valor_liquido": _f("valor_liquido", "Valor Líquido", "Valores", "currency", ["NONE", "CLIENTE", "FORMA_PAGTO", "ORIGEM", "FILIAL"]),
            "valor_pago": _f("valor_pago", "Valor Pago", "Valores", "currency", ["NONE", "CLIENTE", "FORMA_PAGTO", "ORIGEM", "FILIAL"]),
            "valor_vencido": _f("valor_vencido", "Valor Vencido", "Valores", "currency", ["NONE", "CLIENTE", "FORMA_PAGTO", "ORIGEM", "FILIAL"]),
            "saldo_aberto": _f("saldo_aberto", "Saldo em Aberto", "Valores", "currency", ["NONE", "CLIENTE", "FORMA_PAGTO", "ORIGEM", "FILIAL"], default_visible=True),
        },
    },

    # 6. FINANCEIRO — CONTAS A PAGAR (FORNECEDORES & 4 CLASSIFICAÇÕES DE DESPESA)
    "financeiro_pagar": {
        "id": "financeiro_pagar",
        "label": "Contas a Pagar (Fornecedores & Despesas)",
        "short_label": "A Pagar",
        "description": "Títulos a pagar, vencidos ou pagos — com os 4 vínculos de classificação de despesas (Departamento, Centro de Custo, Grupo de Despesa e Tipo de Despesa) e origem (Compra NF, Projeção ou Manual).",
        "requires_date_range": False,
        "supports_date_range": True,
        "supports_branches": True,
        "default_group_by": "FORNECEDOR",
        "default_sort_by": "saldo_aberto",
        "default_sort_dir": "DESC",
        "default_filters": [{"field": "status_titulo", "operator": "eq", "value": "ABERTO"}],
        "kpi_labels": [
            ("Registros / Grupos", "total_rows", "integer", "Qtd. Títulos", "total_skus"),
            ("Títulos Vencidos", "metric_1", "integer", "Valor Vencido", "metric_2_money"),
            ("Saldo Total a Pagar", "metric_3", "currency", "Em aberto", None),
            ("Valor Total Pago", "metric_4", "currency", "No escopo filtrado", None),
        ],
        "group_modes": [
            {"id": "FORNECEDOR", "label": "Resumo por Fornecedor", "description": "Total a pagar, vencido e pago consolidado por fornecedor."},
            {"id": "DEPARTAMENTO", "label": "Por Departamento (Classif. 1)", "description": "Consolida despesas por Departamento cadastrado no Horus."},
            {"id": "CENTRO_CUSTO", "label": "Por Centro de Custo (Classif. 2)", "description": "Consolida despesas por Centro de Custo cadastrado no Horus."},
            {"id": "GRUPO_DESPESA", "label": "Por Grupo de Despesa (Classif. 3)", "description": "Consolida despesas por Grupo de Despesa (DESPESAGRP_GERAL)."},
            {"id": "DESPESA", "label": "Por Tipo de Despesa (Classif. 4)", "description": "Consolida despesas por Tipo de Despesa (DESPESAS_GERAL)."},
            {"id": "ORIGEM", "label": "Por Origem (Compra x Projeção x Manual)", "description": "Separa títulos de Compra/NF, Projeções Financeiras e Lançamentos Manuais."},
            {"id": "NONE", "label": "Analítico Título a Título", "description": "Cada lançamento a pagar com os 4 vínculos de despesa, origem e vencimento."},
            {"id": "FILIAL", "label": "Resumo por Filial", "description": "Total a pagar e vencido consolidado por filial."},
        ],
        "default_columns_by_group": {
            "NONE": ["filial_nome", "nro_lancamento", "origem_lancamento", "fornecedor_nome", "departamento_nome", "centro_custo_nome", "grupo_despesa_nome", "despesa_nome", "status_titulo", "data_vencimento", "saldo_aberto"],
            "FORNECEDOR": ["fornecedor_nome", "fornecedor_cnpj", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
            "DEPARTAMENTO": ["departamento_nome", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
            "CENTRO_CUSTO": ["departamento_nome", "centro_custo_nome", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
            "GRUPO_DESPESA": ["grupo_despesa_nome", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
            "DESPESA": ["grupo_despesa_nome", "despesa_nome", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
            "ORIGEM": ["origem_lancamento", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
            "FILIAL": ["filial_nome", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
        },
        "fields": {
            "filial_nome": _f("filial_nome", "Filial", "Filial", "text", ["NONE", "FILIAL"], filterable=False, default_visible=True),
            "nro_lancamento": _f("nro_lancamento", "Nº Lançamento", "Título", "code", ["NONE"], align="right"),
            "nro_duplicata": _f("nro_duplicata", "Duplicata / Doc.", "Título", "code", ["NONE"]),
            "origem_lancamento": _f("origem_lancamento", "Origem do Lançamento", "Classificação de Despesas", "text", ["NONE", "ORIGEM"], align="center", default_visible=True, enum_options=ORIGEM_CP_OPTIONS),
            "cod_fornecedor": _f("cod_fornecedor", "Cód. Fornecedor", "Fornecedor", "code", ["NONE", "FORNECEDOR"], align="right"),
            "fornecedor_nome": _f("fornecedor_nome", "Fornecedor", "Fornecedor", "text", ["NONE", "FORNECEDOR"], default_visible=True),
            "fornecedor_cnpj": _f("fornecedor_cnpj", "CNPJ / CPF", "Fornecedor", "code", ["NONE", "FORNECEDOR"]),
            "departamento_nome": _f("departamento_nome", "1. Departamento", "Classificação de Despesas", "text", ["NONE", "DEPARTAMENTO", "CENTRO_CUSTO"], default_visible=True),
            "centro_custo_nome": _f("centro_custo_nome", "2. Centro de Custo", "Classificação de Despesas", "text", ["NONE", "CENTRO_CUSTO"], default_visible=True),
            "grupo_despesa_nome": _f("grupo_despesa_nome", "3. Grupo de Despesa", "Classificação de Despesas", "text", ["NONE", "GRUPO_DESPESA", "DESPESA"], default_visible=True),
            "despesa_nome": _f("despesa_nome", "4. Tipo de Despesa", "Classificação de Despesas", "text", ["NONE", "DESPESA"], default_visible=True),
            "forma_pagto_nome": _f("forma_pagto_nome", "Forma de Pagamento", "Classificação de Despesas", "text", ["NONE"]),
            "observacao": _f("observacao", "Observação", "Título", "text", ["NONE"]),
            "status_titulo": _f("status_titulo", "Situação (ABERTO/VENCIDO/PAGO)", "Status", "text", ["NONE"], align="center", enum_options=STATUS_TITULO_OPTIONS),
            "data_emissao": _f("data_emissao", "Emissão", "Datas", "date", ["NONE"], filterable=False),
            "data_vencimento": _f("data_vencimento", "Vencimento", "Datas", "date", ["NONE"], filterable=False),
            "data_pagamento": _f("data_pagamento", "Pagamento", "Datas", "date", ["NONE"], filterable=False),
            "dias_atraso": _f("dias_atraso", "Dias Atraso", "Status", "integer", ["NONE"]),
            "qtd_titulos": _f("qtd_titulos", "Qtd. Títulos", "Valores", "integer", ["FORNECEDOR", "DEPARTAMENTO", "CENTRO_CUSTO", "GRUPO_DESPESA", "DESPESA", "ORIGEM", "FILIAL"], filterable=False),
            "qtd_vencidos": _f("qtd_vencidos", "Qtd. Vencidos", "Valores", "integer", ["FORNECEDOR", "DEPARTAMENTO", "CENTRO_CUSTO", "GRUPO_DESPESA", "DESPESA", "ORIGEM", "FILIAL"], filterable=False),
            "valor_original": _f("valor_original", "Valor Original", "Valores", "currency", ["NONE", "FORNECEDOR", "DEPARTAMENTO", "CENTRO_CUSTO", "GRUPO_DESPESA", "DESPESA", "ORIGEM", "FILIAL"]),
            "valor_liquido": _f("valor_liquido", "Valor Líquido", "Valores", "currency", ["NONE", "FORNECEDOR", "DEPARTAMENTO", "CENTRO_CUSTO", "GRUPO_DESPESA", "DESPESA", "ORIGEM", "FILIAL"]),
            "valor_pago": _f("valor_pago", "Valor Pago", "Valores", "currency", ["NONE", "FORNECEDOR", "DEPARTAMENTO", "CENTRO_CUSTO", "GRUPO_DESPESA", "DESPESA", "ORIGEM", "FILIAL"]),
            "valor_vencido": _f("valor_vencido", "Valor Vencido", "Valores", "currency", ["NONE", "FORNECEDOR", "DEPARTAMENTO", "CENTRO_CUSTO", "GRUPO_DESPESA", "DESPESA", "ORIGEM", "FILIAL"]),
            "saldo_aberto": _f("saldo_aberto", "Saldo a Pagar", "Valores", "currency", ["NONE", "FORNECEDOR", "DEPARTAMENTO", "CENTRO_CUSTO", "GRUPO_DESPESA", "DESPESA", "ORIGEM", "FILIAL"], default_visible=True),
        },
    },

    # 7. FLUXO DE CAIXA (PREVISTO & REALIZADO — A RECEBER, A PAGAR, RECEBIDO, PAGO + GRÁFICO)
    "fluxo_caixa": {
        "id": "fluxo_caixa",
        "label": "Fluxo de Caixa (Previsto & Realizado)",
        "short_label": "Fluxo de Caixa",
        "description": "Visão unificada de Entradas e Saídas do Horus com gráfico: A Receber × A Pagar (Previsto), Recebido × Pago (Realizado) e identificação de Venda, Compra, Projeção ou Lançamento Manual.",
        "requires_date_range": True,
        "supports_date_range": True,
        "supports_branches": True,
        "supports_chart": True,
        "default_group_by": "DIARIO",
        "default_sort_by": "data_referencia",
        "default_sort_dir": "ASC",
        "default_filters": [],
        "kpi_labels": [
            ("A Receber (Previsto)", "metric_1_money", "currency", "Recebido (Realizado)", "metric_2_money"),
            ("A Pagar (Previsto)", "metric_3", "currency", "Pago (Realizado)", "metric_4"),
            ("Saldo Previsto", "saldo_previsto", "currency", "A Receber − A Pagar", None),
            ("Saldo Realizado", "saldo_realizado", "currency", "Saldo Geral", "saldo_geral"),
        ],
        "group_modes": [
            {"id": "DIARIO", "label": "Fluxo de Caixa Diário (c/ Gráfico)", "description": "Consolida A Receber, Recebido, A Pagar, Pago e Saldos dia a dia."},
            {"id": "MENSAL", "label": "Fluxo de Caixa Mensal (c/ Gráfico)", "description": "Evolução mensal de Previsto × Realizado com gráfico comparativo."},
            {"id": "ORIGEM", "label": "Por Origem (Venda × Compra × Projeção × Manual)", "description": "Mostra exatamente o peso de vendas, compras, projeções e manuais no caixa."},
            {"id": "FILIAL", "label": "Fluxo por Filial (c/ Gráfico)", "description": "Comparativo de entradas, saídas e saldos por filial."},
            {"id": "NONE", "label": "Analítico Lançamento a Lançamento", "description": "Cada título de entrada ou saída com origem, classificação, parceiro e vencimento/pagamento."},
        ],
        "default_columns_by_group": {
            "DIARIO": ["data_referencia", "qtd_titulos", "valor_a_receber", "valor_recebido", "valor_a_pagar", "valor_pago", "saldo_previsto", "saldo_realizado", "saldo_liquido"],
            "MENSAL": ["competencia", "qtd_titulos", "valor_a_receber", "valor_recebido", "valor_a_pagar", "valor_pago", "saldo_previsto", "saldo_realizado", "saldo_liquido"],
            "ORIGEM": ["origem_lancamento", "qtd_titulos", "valor_a_receber", "valor_recebido", "valor_a_pagar", "valor_pago", "saldo_liquido"],
            "FILIAL": ["filial_nome", "qtd_titulos", "valor_a_receber", "valor_recebido", "valor_a_pagar", "valor_pago", "saldo_previsto", "saldo_realizado", "saldo_liquido"],
            "NONE": ["data_referencia", "filial_nome", "direcao", "origem_lancamento", "status_titulo", "parceiro_nome", "classificacao", "valor_a_receber", "valor_recebido", "valor_a_pagar", "valor_pago"],
        },
        "fields": {
            "data_referencia": _f("data_referencia", "Data (Venc. / Pagto.)", "Período", "date", ["DIARIO", "NONE"], filterable=False, default_visible=True),
            "competencia": _f("competencia", "Competência (Mês)", "Período", "code", ["MENSAL"], align="center", filterable=False, default_visible=True),
            "filial_nome": _f("filial_nome", "Filial", "Filial", "text", ["FILIAL", "NONE"], filterable=False, default_visible=True),
            "direcao": _f("direcao", "Direção (Entrada/Saída)", "Classificação", "text", ["NONE"], align="center", default_visible=True, enum_options=DIRECAO_FLUXO_OPTIONS),
            "origem_lancamento": _f("origem_lancamento", "Origem do Lançamento", "Classificação", "text", ["ORIGEM", "NONE"], align="center", default_visible=True, enum_options=ORIGEM_FLUXO_OPTIONS),
            "status_titulo": _f("status_titulo", "Situação (ABERTO/VENCIDO/PAGO)", "Classificação", "text", ["NONE"], align="center", enum_options=STATUS_TITULO_OPTIONS),
            "parceiro_nome": _f("parceiro_nome", "Cliente / Fornecedor", "Parceiro", "text", ["NONE"], default_visible=True),
            "classificacao": _f("classificacao", "Classificação / Despesa", "Classificação", "text", ["NONE"]),
            "nro_documento": _f("nro_documento", "Doc. / NF / Lançamento", "Título", "code", ["NONE"]),
            "qtd_titulos": _f("qtd_titulos", "Qtd. Títulos", "Métricas", "integer", ["DIARIO", "MENSAL", "ORIGEM", "FILIAL"], filterable=False),
            "valor_a_receber": _f("valor_a_receber", "A Receber (Prev.)", "Entradas", "currency", ["DIARIO", "MENSAL", "ORIGEM", "FILIAL", "NONE"], default_visible=True),
            "valor_recebido": _f("valor_recebido", "Recebido (Real.)", "Entradas", "currency", ["DIARIO", "MENSAL", "ORIGEM", "FILIAL", "NONE"], default_visible=True),
            "valor_a_pagar": _f("valor_a_pagar", "A Pagar (Prev.)", "Saídas", "currency", ["DIARIO", "MENSAL", "ORIGEM", "FILIAL", "NONE"], default_visible=True),
            "valor_pago": _f("valor_pago", "Pago (Real.)", "Saídas", "currency", ["DIARIO", "MENSAL", "ORIGEM", "FILIAL", "NONE"], default_visible=True),
            "total_entradas": _f("total_entradas", "Total Entradas", "Totais", "currency", ["DIARIO", "MENSAL", "ORIGEM", "FILIAL"]),
            "total_saidas": _f("total_saidas", "Total Saídas", "Totais", "currency", ["DIARIO", "MENSAL", "ORIGEM", "FILIAL"]),
            "saldo_previsto": _f("saldo_previsto", "Saldo Previsto", "Saldos", "currency", ["DIARIO", "MENSAL", "ORIGEM", "FILIAL"], default_visible=True),
            "saldo_realizado": _f("saldo_realizado", "Saldo Realizado", "Saldos", "currency", ["DIARIO", "MENSAL", "ORIGEM", "FILIAL"], default_visible=True),
            "saldo_liquido": _f("saldo_liquido", "Saldo Líquido Geral", "Saldos", "currency", ["DIARIO", "MENSAL", "ORIGEM", "FILIAL"], default_visible=True),
        },
    },
}

# Compatibilidade com imports antigos
DATASET_ID_ESTOQUE = "estoque_produtos"
FIELD_CATALOG = DATASETS["estoque_produtos"]["fields"]
GROUP_MODES = DATASETS["estoque_produtos"]["group_modes"]
DEFAULT_COLUMNS_BY_GROUP = DATASETS["estoque_produtos"]["default_columns_by_group"]

FILTER_OPERATORS: List[Dict[str, Any]] = [
    {"id": "contains", "label": "Contém", "types": ["text", "code"]},
    {"id": "eq", "label": "Igual a (=)", "types": ["text", "code", "integer", "decimal", "currency", "percent"]},
    {"id": "neq", "label": "Diferente de (!=)", "types": ["text", "code", "integer", "decimal", "currency", "percent"]},
    {"id": "gt", "label": "Maior que (>)", "types": ["integer", "decimal", "currency", "percent"]},
    {"id": "gte", "label": "Maior ou igual (>=)", "types": ["integer", "decimal", "currency", "percent"]},
    {"id": "lt", "label": "Menor que (<)", "types": ["integer", "decimal", "currency", "percent"]},
    {"id": "lte", "label": "Menor ou igual (<=)", "types": ["integer", "decimal", "currency", "percent"]},
]


def get_dataset_meta(dataset_id: str) -> Dict[str, Any]:
    return DATASETS.get(dataset_id) or DATASETS["estoque_produtos"]


def get_system_presets() -> List[Dict[str, Any]]:
    d30_from, d30_to = default_date_range_for_days(30)
    m_from, m_to = default_current_month_range()
    return [
        {
            "code": "estoque_capa_custo",
            "name": "Estoque Disponível com ISBN, Capa & Custo",
            "description": "Produtos com saldo > 0 por filial, com ISBN, título, editora, preço de capa, custo médio e valor total.",
            "spec": {
                "dataset_id": "estoque_produtos",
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
            "code": "vendas_30d_editora",
            "name": "Vendas Confiáveis por Editora (Últimos 30 dias)",
            "description": "Faturamento líquido, devoluções (NF emitida + recebida) e Venda Líquida Real por editora (SVENDA com financeiro).",
            "spec": {
                "dataset_id": "vendas_faturamento",
                "group_by": "EDITORA",
                "branch_ids": [],
                "date_from": d30_from,
                "date_to": d30_to,
                "columns": ["editora", "qtd_skus", "qtd_vendida", "qtd_devolvida", "valor_liquido", "valor_devolvido", "venda_liquida_real", "desconto_pct"],
                "filters": [
                    {"field": "identificador_fiscal", "operator": "eq", "value": "SVENDA"},
                    {"field": "gerou_financeiro", "operator": "eq", "value": "SIM"},
                ],
                "sort_by": "venda_liquida_real",
                "sort_dir": "DESC",
                "limit": 100,
            },
        },
        {
            "code": "vendas_30d_local_estoque",
            "name": "Vendas por Local de Estoque (Últimos 30 dias)",
            "description": "Consolida vendas, devoluções e Venda Líquida Real em cada Local de Estoque (Pedido de Venda / NF Entrada).",
            "spec": {
                "dataset_id": "vendas_faturamento",
                "group_by": "LOCAL_ESTOQUE",
                "branch_ids": [],
                "date_from": d30_from,
                "date_to": d30_to,
                "columns": ["filial_nome", "cod_local", "local_estoque", "qtd_nfs", "qtd_vendida", "qtd_devolvida", "valor_liquido", "valor_devolvido", "venda_liquida_real"],
                "filters": [
                    {"field": "identificador_fiscal", "operator": "eq", "value": "SVENDA"},
                    {"field": "gerou_financeiro", "operator": "eq", "value": "SIM"},
                ],
                "sort_by": "venda_liquida_real",
                "sort_dir": "DESC",
                "limit": 100,
            },
        },
        {
            "code": "notas_fiscais_emitidas_recebidas",
            "name": "Notas Fiscais Emitidas & Recebidas (Últimos 30 dias)",
            "description": "Lista completa de notas emitidas e recebidas com operação fiscal, se gerou financeiro, volume e clique para abrir itens.",
            "spec": {
                "dataset_id": "notas_fiscais",
                "group_by": "NONE",
                "branch_ids": [],
                "date_from": d30_from,
                "date_to": d30_to,
                "columns": ["tipo_nota", "data_emissao", "nro_nf", "serie", "filial_nome", "tipo_parceiro", "parceiro_nome", "operacao_fiscal", "gerou_financeiro", "volume_nf", "qtd_exemplares", "valor_liquido"],
                "filters": [{"field": "situacao_nf", "operator": "eq", "value": "ATIVA"}],
                "sort_by": "data_emissao",
                "sort_dir": "DESC",
                "limit": 100,
            },
        },
        {
            "code": "notas_compras_com_financeiro",
            "name": "Notas de Compra com Financeiro (ECOMPRA — 30 dias)",
            "description": "Notas fiscais recebidas de compra (ECOMPRA) que efetivamente geraram Contas a Pagar, com volumes e valor líquido.",
            "spec": {
                "dataset_id": "notas_fiscais",
                "group_by": "NONE",
                "branch_ids": [],
                "date_from": d30_from,
                "date_to": d30_to,
                "columns": ["data_emissao", "data_recepcao", "nro_nf", "filial_nome", "parceiro_nome", "operacao_fiscal", "gerou_financeiro", "volume_nf", "qtd_exemplares", "valor_liquido"],
                "filters": [
                    {"field": "situacao_nf", "operator": "eq", "value": "ATIVA"},
                    {"field": "tipo_nota", "operator": "eq", "value": "RECEBIDA"},
                    {"field": "identificador_fiscal", "operator": "eq", "value": "ECOMPRA"},
                    {"field": "gerou_financeiro", "operator": "eq", "value": "SIM"},
                ],
                "sort_by": "data_emissao",
                "sort_dir": "DESC",
                "limit": 100,
            },
        },
        {
            "code": "fornecedores_filial",
            "name": "Fornecedores Cadastrados por Filial",
            "description": "Lista fornecedores ativos com CNPJ, grupo, e-mail, prazo de pagamento e quantidade de editoras vinculadas.",
            "spec": {
                "dataset_id": "fornecedores_cadastro",
                "group_by": "NONE",
                "branch_ids": [],
                "columns": ["filial_nome", "cod_fornecedor", "razao_social", "nome_fantasia", "cnpj", "grupo_fornecedor", "prazo_pagamentos", "qtd_editoras"],
                "filters": [],
                "sort_by": "razao_social",
                "sort_dir": "ASC",
                "limit": 100,
            },
        },
        {
            "code": "clientes_cnpjs_ativos",
            "name": "Clientes PJ (CNPJs Cadastrados Ativos)",
            "description": "Relação de clientes pessoa jurídica ativos com CNPJ, cidade, UF e e-mail.",
            "spec": {
                "dataset_id": "clientes_cnpj",
                "group_by": "NONE",
                "branch_ids": [],
                "columns": ["cod_cli", "razao_social", "nome_fantasia", "documento", "cidade", "uf", "email"],
                "filters": [
                    {"field": "situacao", "operator": "eq", "value": "ATIVO"},
                    {"field": "tipo_pessoa", "operator": "eq", "value": "PJ"},
                ],
                "sort_by": "razao_social",
                "sort_dir": "ASC",
                "limit": 100,
            },
        },
        {
            "code": "contas_receber_clientes",
            "name": "Contas a Receber — Saldo Devedor por Cliente",
            "description": "Mostra quanto cada cliente está devendo em aberto e quanto já está vencido.",
            "spec": {
                "dataset_id": "financeiro_receber",
                "group_by": "CLIENTE",
                "branch_ids": [],
                "columns": ["cliente_nome", "cliente_documento", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto"],
                "filters": [{"field": "status_titulo", "operator": "eq", "value": "ABERTO"}],
                "sort_by": "saldo_aberto",
                "sort_dir": "DESC",
                "limit": 100,
            },
        },
        {
            "code": "contas_pagar_fornecedores",
            "name": "Contas a Pagar — Saldo a Pagar por Fornecedor",
            "description": "Consolida o que precisamos pagar em aberto e o que está vencido para cada fornecedor.",
            "spec": {
                "dataset_id": "financeiro_pagar",
                "group_by": "FORNECEDOR",
                "branch_ids": [],
                "columns": ["fornecedor_nome", "fornecedor_cnpj", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto"],
                "filters": [{"field": "status_titulo", "operator": "eq", "value": "ABERTO"}],
                "sort_by": "saldo_aberto",
                "sort_dir": "DESC",
                "limit": 100,
            },
        },
        {
            "code": "contas_pagar_grupo_despesa",
            "name": "Contas a Pagar — Por Grupo de Despesa",
            "description": "Agrupa títulos a pagar pelas classificações de despesa do Horus (Grupo de Despesa, Centro de Custo e Departamento).",
            "spec": {
                "dataset_id": "financeiro_pagar",
                "group_by": "GRUPO_DESPESA",
                "branch_ids": [],
                "columns": ["grupo_despesa_nome", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
                "filters": [{"field": "status_titulo", "operator": "eq", "value": "ABERTO"}],
                "sort_by": "saldo_aberto",
                "sort_dir": "DESC",
                "limit": 100,
            },
        },
        {
            "code": "fluxo_caixa_diario_mes",
            "name": "Fluxo de Caixa Diário — Previsto & Realizado (Mês Atual)",
            "description": "Gráfico e planilha dia a dia de A Receber × A Pagar e Recebido × Pago, incluindo Vendas, Compras, Projeções e Manuais.",
            "spec": {
                "dataset_id": "fluxo_caixa",
                "group_by": "DIARIO",
                "branch_ids": [],
                "date_from": m_from,
                "date_to": m_to,
                "columns": ["data_referencia", "qtd_titulos", "valor_a_receber", "valor_recebido", "valor_a_pagar", "valor_pago", "saldo_previsto", "saldo_realizado", "saldo_liquido"],
                "filters": [],
                "sort_by": "data_referencia",
                "sort_dir": "ASC",
                "limit": 100,
            },
        },
    ]


SYSTEM_PRESETS = get_system_presets()


# ── Pydantic Models (ReportSpec Auditável Multi-Domínio) ─────────────────────
class ReportFilter(BaseModel):
    field: str
    operator: Literal["contains", "eq", "neq", "gt", "gte", "lt", "lte"] = "contains"
    value: Any


class ReportSpec(BaseModel):
    dataset_id: DatasetId = "estoque_produtos"
    group_by: str = "NONE"
    branch_ids: List[int] = Field(default_factory=list)
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    columns: List[str] = Field(default_factory=list)
    filters: List[ReportFilter] = Field(default_factory=list)
    sort_by: str = ""
    sort_dir: Literal["ASC", "DESC"] = "DESC"
    limit: int = Field(default=100, ge=10, le=200)

    def sanitize(self) -> "ReportSpec":
        ds = get_dataset_meta(self.dataset_id)
        ds_fields = ds["fields"]
        valid_groups = {m["id"] for m in ds["group_modes"]}
        group_by = self.group_by if self.group_by in valid_groups else ds["default_group_by"]

        allowed_for_mode = {
            k for k, meta in ds_fields.items() if group_by in meta["modes"]
        }
        valid_cols: List[str] = []
        for c in (self.columns or []):
            if c in allowed_for_mode and c not in valid_cols:
                valid_cols.append(c)
        if not valid_cols:
            valid_cols = list(ds["default_columns_by_group"].get(group_by, list(allowed_for_mode)[:6]))

        sort_by = self.sort_by if self.sort_by in allowed_for_mode else (
            ds["default_sort_by"] if ds["default_sort_by"] in allowed_for_mode else valid_cols[0]
        )

        # Valida filtros contra os campos existentes no domínio
        clean_filters: List[ReportFilter] = []
        for f in (self.filters or []):
            if f.field not in ds_fields or not ds_fields[f.field]["filterable"]:
                continue
            if ds_fields[f.field]["type"] in ("text", "code") and (f.value is None or str(f.value).strip() == ""):
                continue
            clean_filters.append(f)

        # Datas (obrigatório em vendas_faturamento)
        d_from = (self.date_from or "").strip()[:10] or None
        d_to = (self.date_to or "").strip()[:10] or None
        if ds["requires_date_range"] and (not d_from or not d_to):
            def_from, def_to = default_date_range_for_days(30)
            d_from = d_from or def_from
            d_to = d_to or def_to

        return ReportSpec(
            dataset_id=ds["id"],
            group_by=group_by,
            branch_ids=[int(b) for b in (self.branch_ids or []) if str(b).lstrip("-").isdigit()],
            date_from=d_from,
            date_to=d_to,
            columns=valid_cols,
            filters=clean_filters,
            sort_by=sort_by,
            sort_dir=self.sort_dir,
            limit=self.limit,
        )


def make_default_spec_for_dataset(dataset_id: str) -> ReportSpec:
    ds = get_dataset_meta(dataset_id)
    grp = ds["default_group_by"]
    if ds["id"] == "fluxo_caixa":
        d_from, d_to = default_current_month_range()
    elif ds["requires_date_range"]:
        d_from, d_to = default_date_range_for_days(30)
    else:
        d_from, d_to = (None, None)
    return ReportSpec(
        dataset_id=ds["id"],
        group_by=grp,
        branch_ids=[],
        date_from=d_from,
        date_to=d_to,
        columns=list(ds["default_columns_by_group"][grp]),
        filters=[ReportFilter(**f) for f in ds.get("default_filters", [])],
        sort_by=ds["default_sort_by"],
        sort_dir=ds["default_sort_dir"],
        limit=100,
    ).sanitize()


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
        reason = "Chave GEMINI_API_KEY não configurada no servidor — operando no Modo Inteligente Local."
    elif global_used >= global_limit:
        reason = f"Cota diária global gratuita do Gemini atingida ({global_used}/{global_limit}) — renova às 00:00 (Brasília)."
    elif seller_used >= seller_limit:
        reason = f"Cota diária da empresa atingida ({seller_used}/{seller_limit}) — renova às 00:00 (Brasília)."
    elif warning_80:
        reason = f"Uso diário do Gemini em {eff_pct:.0f}% ({seller_used}/{seller_limit} na empresa)."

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


# ── Normalização & Interpretador Local Multi-Domínio (0 Tokens) ──────────────
def _norm_text(s: str) -> str:
    txt = unicodedata.normalize("NFKD", (s or "").lower())
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", txt).strip()


def _detect_dataset_from_text(txt: str, fallback: str) -> str:
    # 0. Fluxo de Caixa (a receber + a pagar + recebido + pago + projeção)
    if any(k in txt for k in (
        "fluxo de caixa", "fluxo caixa", "previsto e realizado", "previsto x realizado",
        "recebido e pago", "recebemos e pagamos", "a receber e a pagar", "receber e pagar",
        "projecao financeira", "entradas e saidas financeiras",
    )):
        return "fluxo_caixa"
    # 1. Notas Fiscais (emitidas, recebidas, volume, parâmetros fiscais, compras, doações, nº da nota, itens da nota)
    if any(k in txt for k in (
        "nota fiscal", "notas fiscais", "notas emitidas", "notas recebidas",
        "nota emitida", "nota recebida", "emitidas e recebidas",
        "volume da nota", "volumes da nota", "itens da nota", "numero da nota",
        "gerou contas a receber", "gerou contas a pagar", "gerou financeiro",
        "sdoacao", "edoacao", "sconsig", "econsig", "ecompra", "sdevolu", "edevolu",
        "notas de compra", "compras do mes", "compras de ", "relatorio de compras",
        "parametros fiscais", "parametro fiscal",
    )) or re.search(r"\b(?:nf|nota)\s*(?:n[oº°]?\.?\s*)?\d{2,10}\b", txt):
        return "notas_fiscais"
    # 2. Financeiro a pagar (fornecedor / pagar)
    if any(k in txt for k in ("contas a pagar", "a pagar", "precisamos pagar", "temos que pagar", "devemos pagar", "boletos a pagar", "pagar para", "pagar ao fornecedor", "pagar fornecedor")):
        return "financeiro_pagar"
    # 3. Financeiro a receber (cliente devendo / inadimplência / receber)
    if any(k in txt for k in ("contas a receber", "a receber", "esta devendo", "estao devendo", "devendo", "inadimplen", "divida", "saldo devedor", "titulos em aberto", "boletos em aberto", "financeiro do cliente", "receber do cliente")):
        return "financeiro_receber"
    # 4. Vendas (ou SVENDA)
    if any(k in txt for k in ("venda", "vendas", "svenda", "faturamento", "faturado", "vendidos", "mais vendidos", "ranking de vendas")):
        return "vendas_faturamento"
    # 5. Fornecedores
    if any(k in txt for k in ("fornecedor", "fornecedores")):
        return "fornecedores_cadastro"
    # 6. Clientes / CNPJs
    if any(k in txt for k in ("cnpj", "cnpjs", "clientes cadastrados", "cadastro de clientes", "lista de clientes", "cpf", "cadastros de clientes")):
        return "clientes_cnpj"
    # 7. Estoque / Produtos
    if any(k in txt for k in ("estoque", "isbn", "preco de capa", "custo medio", "saldo", "cadastros ativos", "produtos", "livros", "acervo")):
        return "estoque_produtos"
    return fallback


def _match_branches_from_text(txt: str, branches: List[Dict[str, Any]]) -> Tuple[Optional[List[int]], bool]:
    if any(k in txt for k in ("todas as filiais", "todas filiais", "todas as lojas", "todas lojas", "todas as empresas")):
        return [], True
    matched: List[int] = []
    for b in branches:
        b_name = _norm_text(b.get("nome") or "")
        fil_num = str(b.get("cod_filial") or "")
        if (b_name and len(b_name) >= 3 and b_name in txt) or (
            fil_num and re.search(rf"\bfilial\s*0*{re.escape(fil_num)}\b", txt)
        ):
            matched.append(int(b["id"]))
    if matched:
        return matched, True
    return None, False


_PT_MONTHS: Dict[str, int] = {
    "janeiro": 1, "jan": 1,
    "fevereiro": 2, "fev": 2,
    "marco": 3, "mar": 3,
    "abril": 4, "abr": 4,
    "maio": 5, "mai": 5,
    "junho": 6, "jun": 6,
    "julho": 7, "jul": 7,
    "agosto": 8, "ago": 8,
    "setembro": 9, "set": 9,
    "outubro": 10, "out": 10,
    "novembro": 11, "nov": 11,
    "dezembro": 12, "dez": 12,
}

_PT_MONTH_NAMES: Dict[int, str] = {
    1: "Janeiro", 2: "Fevereiro", 3: "Março", 4: "Abril",
    5: "Maio", 6: "Junho", 7: "Julho", 8: "Agosto",
    9: "Setembro", 10: "Outubro", 11: "Novembro", 12: "Dezembro",
}


def _fmt_iso_to_br(iso_str: str) -> str:
    if len(iso_str) == 10 and iso_str[4] == "-" and iso_str[7] == "-":
        return f"{iso_str[8:10]}/{iso_str[5:7]}/{iso_str[0:4]}"
    return iso_str


def _month_bounds(year: int, month: int) -> Tuple[str, str]:
    last_day = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{last_day:02d}"


def _extract_date_range_from_text(txt: str) -> Optional[Tuple[str, str, str]]:
    """
    Extrai período de datas em linguagem natural pt-BR.
    Retorna (date_from_iso, date_to_iso, descricao_humana) ou None.
    Exemplos suportados:
    - "01/11/2026 a 30/11/2026" / "de 01/11 ate 15/11" / "2026-11-01 a 2026-11-30"
    - "mes de novembro de 2026" / "novembro/2026" / "novembro 2025" / "novembro"
    - "11/2026"
    - "mes passado" / "mes anterior" / "mes atual" / "ultimos 30 dias" / "hoje" / "ontem"
    - "ano de 2026" / "ano passado" / "este ano"
    """
    today = _today_brt()

    # 1. Intervalo explícito ISO (YYYY-MM-DD ... YYYY-MM-DD)
    iso_dates = re.findall(r"\b(20\d{2}-\d{2}-\d{2})\b", txt)
    if len(iso_dates) >= 2:
        d1, d2 = sorted([iso_dates[0], iso_dates[1]])
        return d1, d2, f"{_fmt_iso_to_br(d1)} até {_fmt_iso_to_br(d2)}"

    # 2. Intervalo explícito BR (DD/MM/YYYY ou DD/MM/YY ou DD/MM)
    br_matches = re.findall(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", txt)
    if len(br_matches) >= 2:
        parsed_dates: List[date] = []
        for dd_s, mm_s, yy_s in br_matches[:2]:
            dd_i, mm_i = int(dd_s), int(mm_s)
            if not (1 <= mm_i <= 12 and 1 <= dd_i <= 31):
                continue
            if yy_s:
                yy_i = int(yy_s)
                if yy_i < 100:
                    yy_i += 2000
            else:
                yy_i = today.year
            try:
                parsed_dates.append(date(yy_i, mm_i, dd_i))
            except ValueError:
                pass
        if len(parsed_dates) == 2:
            d1_obj, d2_obj = sorted(parsed_dates)
            d1, d2 = d1_obj.strftime("%Y-%m-%d"), d2_obj.strftime("%Y-%m-%d")
            return d1, d2, f"{_fmt_iso_to_br(d1)} até {_fmt_iso_to_br(d2)}"

    # 3. Mês nomeado em português (ex.: "mes de novembro de 2026", "novembro/2026", "novembro 2025", "novembro")
    full_months = "janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro"
    short_months = "jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez"
    m_full = re.search(rf"\b({full_months})\b(?:\s*(?:de|/|do\s+ano\s+de)?\s*(20\d{{2}}))?", txt)
    m_short = re.search(rf"\b({short_months})\s*(?:/|\s+de\s+|\s+)(20\d{{2}})\b", txt)
    m_match = m_full or m_short
    if m_match:
        m_name = m_match.group(1)
        m_num = _PT_MONTHS.get(m_name)
        if m_num:
            yr_str = m_match.group(2)
            if yr_str:
                yr = int(yr_str)
            else:
                # Se o mês já passou ou é o atual neste ano, usa ano atual; senão, ano anterior
                yr = today.year if m_num <= today.month else today.year - 1
            d1, d2 = _month_bounds(yr, m_num)
            return d1, d2, f"{_PT_MONTH_NAMES[m_num]}/{yr} ({_fmt_iso_to_br(d1)} até {_fmt_iso_to_br(d2)})"

    # 4. Formato MM/YYYY (ex.: "11/2026")
    m_mmyyyy = re.search(r"\b(0?[1-9]|1[0-2])/(20\d{2})\b", txt)
    if m_mmyyyy:
        m_num, yr = int(m_mmyyyy.group(1)), int(m_mmyyyy.group(2))
        d1, d2 = _month_bounds(yr, m_num)
        return d1, d2, f"{_PT_MONTH_NAMES[m_num]}/{yr} ({_fmt_iso_to_br(d1)} até {_fmt_iso_to_br(d2)})"

    # 5. Períodos relativos ("ultimos N dias", "mes passado", "mes atual", "hoje", "ontem", "ano passado", "ano de YYYY")
    m_days = re.search(r"(?:ultimos|ultimas|dos|nos)?\s*(\d{1,3})\s*dias", txt)
    if m_days:
        days_n = max(1, min(365, int(m_days.group(1))))
        d1, d2 = default_date_range_for_days(days_n)
        return d1, d2, f"últimos {days_n} dias ({_fmt_iso_to_br(d1)} até {_fmt_iso_to_br(d2)})"

    if any(k in txt for k in ("mes passado", "mes anterior", "ultimo mes")):
        prev_last = today.replace(day=1) - timedelta(days=1)
        d1, d2 = _month_bounds(prev_last.year, prev_last.month)
        return d1, d2, f"Mês Passado — {_PT_MONTH_NAMES[prev_last.month]}/{prev_last.year} ({_fmt_iso_to_br(d1)} até {_fmt_iso_to_br(d2)})"

    if any(k in txt for k in ("mes atual", "este mes", "esse mes")):
        d1 = today.replace(day=1).strftime("%Y-%m-%d")
        d2 = today.strftime("%Y-%m-%d")
        return d1, d2, f"Mês Atual ({_fmt_iso_to_br(d1)} até {_fmt_iso_to_br(d2)})"

    if "ontem" in txt:
        y = (today - timedelta(days=1)).strftime("%Y-%m-%d")
        return y, y, f"Ontem ({_fmt_iso_to_br(y)})"

    if "hoje" in txt:
        t = today.strftime("%Y-%m-%d")
        return t, t, f"Hoje ({_fmt_iso_to_br(t)})"

    if any(k in txt for k in ("ano passado", "ano anterior")):
        yr = today.year - 1
        return f"{yr}-01-01", f"{yr}-12-31", f"Ano de {yr} (01/01/{yr} até 31/12/{yr})"

    if any(k in txt for k in ("este ano", "esse ano", "ano atual")):
        yr = today.year
        d2 = today.strftime("%Y-%m-%d")
        return f"{yr}-01-01", d2, f"Ano Atual (01/01/{yr} até {_fmt_iso_to_br(d2)})"

    m_year = re.search(r"\b(?:ano\s+de|ano|em)\s+(20\d{2})\b", txt)
    if m_year:
        yr = int(m_year.group(1))
        d2 = today.strftime("%Y-%m-%d") if yr == today.year else f"{yr}-12-31"
        return f"{yr}-01-01", d2, f"Ano de {yr} (01/01/{yr} até {_fmt_iso_to_br(d2)})"

    return None


def _parse_local_report_intent(
    message: str,
    current_spec: ReportSpec,
    branches: List[Dict[str, Any]],
    answered_steps: List[str],
) -> Tuple[ReportSpec, List[str], str]:
    """
    Interpretador Semântico Local Multi-Domínio (0 tokens / 0 custo).
    Detecta automaticamente o domínio (Estoque, Vendas, Fornecedores, Clientes/CNPJs, A Receber, A Pagar)
    e extrai colunas, filiais, períodos e filtros citados.
    """
    txt = _norm_text(message)

    # Aviso transparente apenas quando o usuário pede SALDO DE CONTRATO de consignação
    # (Remessa SCONSIG/ECONSIG e Acerto de Consignação em Notas Fiscais já são 100% homologados!)
    if "consignacao" in txt and any(k in txt for k in ("contrato", "saldo de consignacao", "saldo em consignacao", "em poder do cliente")):
        return (
            current_spec,
            answered_steps,
            "O relatório de saldo aberto por Contrato de Consignação ainda está em homologação dedicada. Porém, você já pode consultar Notas de Remessa de Consignação (SCONSIG/ECONSIG) e Acertos de Consignação (SVENDA/ECOMPRA) tanto em Vendas quanto no módulo Notas Fiscais!",
        )

    detected_ds = _detect_dataset_from_text(txt, current_spec.dataset_id)
    if detected_ds != current_spec.dataset_id:
        spec = make_default_spec_for_dataset(detected_ds)
        steps: List[str] = []
    else:
        spec = current_spec.model_copy(deep=True)
        steps = list(answered_steps)

    ds_meta = get_dataset_meta(spec.dataset_id)
    notes: List[str] = [ds_meta["label"]]

    # Filiais mencionadas
    b_ids, b_detected = _match_branches_from_text(txt, branches)
    if b_detected and b_ids is not None:
        spec.branch_ids = b_ids
        if "branches" not in steps:
            steps.append("branches")
        notes.append("todas as filiais" if not b_ids else f"{len(b_ids)} filial(is)")

    # Período natural (meses nomeados, datas explícitas, mês passado, últimos N dias, ano...)
    if ds_meta["supports_date_range"]:
        parsed_dt = _extract_date_range_from_text(txt)
        if parsed_dt is not None:
            d1, d2, dt_desc = parsed_dt
            spec.date_from = d1
            spec.date_to = d2
            if "date_range" not in steps:
                steps.append("date_range")
            notes.append(f"período {dt_desc}")

    # Regras específicas por domínio
    if spec.dataset_id == "estoque_produtos":
        if any(k in txt for k in ("por editora", "resumo editora", "agrupar editora", "agrupado por editora")):
            spec.group_by = "EDITORA"
            spec.columns = list(ds_meta["default_columns_by_group"]["EDITORA"])
            steps.append("grouping")
        elif any(k in txt for k in ("por genero", "por assunto", "por categoria", "resumo genero", "agrupado por genero")):
            spec.group_by = "GENERO"
            spec.columns = list(ds_meta["default_columns_by_group"]["GENERO"])
            steps.append("grouping")
            notes.append("agrupado por Gênero")
        elif any(k in txt for k in ("por filial", "comparar filiais", "comparativo filial")):
            spec.group_by = "FILIAL"
            spec.columns = list(ds_meta["default_columns_by_group"]["FILIAL"])
            steps.append("grouping")
        elif any(k in txt for k in ("consolidado", "somar filiais")):
            spec.group_by = "ITEM"
            spec.columns = list(ds_meta["default_columns_by_group"]["ITEM"])
            steps.append("grouping")

        explicit_cols: List[str] = []
        col_keywords = [
            ("cod_item", ("cod item", "codigo horus", "cod_item")),
            ("isbn", ("isbn", "ean", "codigo de barras", "barras")),
            ("titulo", ("titulo", "nome do produto", "livro", "produtos", "itens", "descricao")),
            ("editora", ("editora", "selo")),
            ("assunto", ("assunto", "genero", "categoria")),
            ("situacao", ("situacao", "status")),
            ("filial_nome", ("filial", "loja")),
            ("saldo_disponivel", ("saldo", "estoque", "disponivel")),
            ("saldo_fisico", ("saldo fisico", "fisico")),
            ("preco_capa", ("preco de capa", "preco capa", "capa", "preco")),
            ("custo_medio", ("custo", "custo medio")),
            ("valor_estoque_custo", ("valor estoque", "valor total", "valorizacao")),
            ("margem_bruta_pct", ("margem", "lucro")),
        ]
        for ck, kws in col_keywords:
            if any(kw in txt for kw in kws) and ck not in explicit_cols:
                explicit_cols.append(ck)
        if len(explicit_cols) >= 2 and spec.group_by in ("NONE", "ITEM"):
            if "isbn" in explicit_cols and "titulo" not in explicit_cols:
                explicit_cols.insert(explicit_cols.index("isbn") + 1, "titulo")
            spec.columns = explicit_cols

        if any(k in txt for k in ("zerado", "zerados", "sem estoque", "saldo 0")):
            spec.filters = [f for f in spec.filters if f.field != "saldo_disponivel"]
            spec.filters.append(ReportFilter(field="saldo_disponivel", operator="lte", value=0))
            steps.append("stock_scope")
        elif any(k in txt for k in ("saldo > 0", "com estoque", "com saldo", "em estoque", "positivo")):
            spec.filters = [f for f in spec.filters if f.field != "saldo_disponivel"]
            spec.filters.append(ReportFilter(field="saldo_disponivel", operator="gt", value=0))
            steps.append("stock_scope")
        elif any(k in txt for k in ("todos os itens", "todos os cadastros", "incluir zerados")):
            spec.filters = [f for f in spec.filters if f.field != "saldo_disponivel"]
            steps.append("stock_scope")

        m_ed = re.search(r"(?:da\s+|de\s+)?editora\s+([a-z0-9\s&\-\.]{2,40})", txt)
        if m_ed:
            raw_ed = re.split(r"\b(?:com|da filial|na filial|filial|onde|que|saldo|preco|custo|do genero|genero|assunto|ordenado|por)\b", m_ed.group(1).strip())[0].strip()
            if raw_ed and raw_ed not in ("s", "todas", "especifica"):
                spec.filters = [f for f in spec.filters if f.field != "editora"]
                spec.filters.append(ReportFilter(field="editora", operator="contains", value=raw_ed.upper()))
                steps.append("publisher_scope")

        m_gen = re.search(r"(?:do\s+|de\s+|no\s+)?(?:genero|assunto)\s+([a-z0-9\s&\-\.]{2,40})", txt)
        if m_gen:
            raw_g = re.split(r"\b(?:com|da filial|na filial|filial|da editora|editora|onde|que|saldo|preco|custo|ordenado|por)\b", m_gen.group(1).strip())[0].strip()
            if raw_g and raw_g not in ("s", "todos", "especifico"):
                spec.filters = [f for f in spec.filters if f.field != "assunto"]
                spec.filters.append(ReportFilter(field="assunto", operator="contains", value=raw_g.upper()))
                steps.append("genre_scope")
                notes.append(f"gênero '{raw_g.upper()}'")

    elif spec.dataset_id == "vendas_faturamento":
        if any(k in txt for k in ("por editora", "editoras")):
            spec.group_by = "EDITORA"
            spec.columns = list(ds_meta["default_columns_by_group"]["EDITORA"])
            steps.append("grouping")
            notes.append("agrupado por Editora")
        elif any(k in txt for k in ("por genero", "por assunto", "por categoria", "generos")):
            spec.group_by = "GENERO"
            spec.columns = list(ds_meta["default_columns_by_group"]["GENERO"])
            steps.append("grouping")
            notes.append("agrupado por Gênero")
        elif any(k in txt for k in ("por cliente", "clientes")):
            spec.group_by = "CLIENTE"
            spec.columns = list(ds_meta["default_columns_by_group"]["CLIENTE"])
            steps.append("grouping")
            notes.append("agrupado por Cliente")
        elif any(k in txt for k in ("por filial", "entre filiais")):
            spec.group_by = "FILIAL"
            spec.columns = list(ds_meta["default_columns_by_group"]["FILIAL"])
            steps.append("grouping")
            notes.append("agrupado por Filial")
        elif any(k in txt for k in ("por local de estoque", "por local", "locais de estoque")):
            spec.group_by = "LOCAL_ESTOQUE"
            spec.columns = list(ds_meta["default_columns_by_group"]["LOCAL_ESTOQUE"])
            steps.append("grouping")
            notes.append("agrupado por Local de Estoque")
        elif any(k in txt for k in ("por operacao", "por parametro fiscal", "operacao fiscal")):
            spec.group_by = "OPERACAO"
            spec.columns = list(ds_meta["default_columns_by_group"]["OPERACAO"])
            steps.append("grouping")
            notes.append("agrupado por Operação Fiscal")
        elif any(k in txt for k in ("nota a nota", "analitico", "detalhado", "por nf")):
            spec.group_by = "NONE"
            spec.columns = list(ds_meta["default_columns_by_group"]["NONE"])
            steps.append("grouping")
            notes.append("analítico por NF e Item")
        elif any(k in txt for k in ("por produto", "por isbn", "ranking")):
            spec.group_by = "ITEM"
            spec.columns = list(ds_meta["default_columns_by_group"]["ITEM"])
            steps.append("grouping")
            notes.append("ranking por Produto")

        # Classificação Fiscal explícita (PARAMETROS_FISCAIS + Financeiro)
        if any(k in txt for k in ("acerto de consignacao", "acerto consignacao")):
            spec.filters = [f for f in spec.filters if f.field not in ("identificador_fiscal", "operacao_fiscal", "gerou_financeiro")]
            spec.filters.append(ReportFilter(field="operacao_fiscal", operator="eq", value="ACERTO CONSIGNAÇÃO (VENDA)"))
            spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
            steps.append("fiscal_scope")
            notes.append("Acerto de Consignação (Venda c/ Financeiro)")
        elif any(k in txt for k in ("remessa de consignacao", "remessa consignacao", "sconsig")):
            spec.filters = [f for f in spec.filters if f.field not in ("identificador_fiscal", "operacao_fiscal", "gerou_financeiro")]
            spec.filters.append(ReportFilter(field="identificador_fiscal", operator="eq", value="SCONSIG"))
            steps.append("fiscal_scope")
            notes.append("Remessa de Consignação (SCONSIG)")
        elif any(k in txt for k in ("sdoacao", "doacao", "doacoes")):
            spec.filters = [f for f in spec.filters if f.field not in ("identificador_fiscal", "operacao_fiscal", "gerou_financeiro")]
            spec.filters.append(ReportFilter(field="identificador_fiscal", operator="eq", value="SDOACAO"))
            steps.append("fiscal_scope")
            notes.append("Doação de Saída (SDOACAO)")
        elif any(k in txt for k in ("sem financeiro", "nao gerou financeiro")):
            spec.filters = [f for f in spec.filters if f.field != "gerou_financeiro"]
            spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="NÃO"))
            steps.append("fiscal_scope")
            notes.append("sem financeiro")
        elif any(k in txt for k in ("com e sem financeiro", "todas as svenda", "todas svenda")):
            spec.filters = [f for f in spec.filters if f.field != "gerou_financeiro"]
            steps.append("fiscal_scope")
            notes.append("todas as SVENDA (com e sem financeiro)")
        elif any(k in txt for k in ("so venda normal", "somente venda normal", "apenas venda normal")):
            spec.filters = [f for f in spec.filters if f.field not in ("identificador_fiscal", "operacao_fiscal", "gerou_financeiro")]
            spec.filters.append(ReportFilter(field="operacao_fiscal", operator="eq", value="VENDA"))
            spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
            steps.append("fiscal_scope")
            notes.append("somente Venda Normal c/ Financeiro")

        # Filtros explícitos de editora / cliente / ISBN em Vendas
        m_ed_v = re.search(r"(?:da\s+|de\s+)?editora\s+([a-z0-9\s&\-\.]{2,40})", txt)
        if m_ed_v:
            raw_ed = re.split(r"\b(?:por|agrupado|ordenado|com|da filial|na filial|filial|onde|que|no mes|mes|de 20|entre|do cliente|cliente)\b", m_ed_v.group(1).strip())[0].strip()
            if raw_ed and raw_ed not in ("s", "todas", "especifica"):
                spec.filters = [f for f in spec.filters if f.field != "editora"]
                spec.filters.append(ReportFilter(field="editora", operator="contains", value=raw_ed.upper()))
                notes.append(f"editora '{raw_ed.upper()}'")

        m_cli_v = re.search(r"(?:do\s+|de\s+)?cliente\s+([a-z0-9\s&\-\.]{2,40})", txt)
        if m_cli_v:
            raw_c = re.split(r"\b(?:por|agrupado|ordenado|com|da filial|na filial|filial|onde|que|no mes|mes|de 20|entre|da editora|editora)\b", m_cli_v.group(1).strip())[0].strip()
            if raw_c and raw_c not in ("s", "todos", "especifico", "x"):
                spec.filters = [f for f in spec.filters if f.field != "cliente_nome"]
                spec.filters.append(ReportFilter(field="cliente_nome", operator="contains", value=raw_c.upper()))
                notes.append(f"cliente '{raw_c.upper()}'")

        m_isbn_v = re.search(r"\b(97[89]\d{10})\b", txt)
        if m_isbn_v:
            spec.filters = [f for f in spec.filters if f.field != "isbn"]
            spec.filters.append(ReportFilter(field="isbn", operator="eq", value=m_isbn_v.group(1)))
            notes.append(f"ISBN {m_isbn_v.group(1)}")

        m_gen_v = re.search(r"(?:do\s+|de\s+|no\s+)?(?:genero|assunto)\s+([a-z0-9\s&\-\.]{2,40})", txt)
        if m_gen_v:
            raw_gv = re.split(r"\b(?:por|agrupado|ordenado|com|da filial|na filial|filial|da editora|editora|do cliente|cliente|onde|que|no mes|mes|em|de 20|entre)\b", m_gen_v.group(1).strip())[0].strip()
            if raw_gv and raw_gv not in ("s", "todos", "especifico"):
                spec.filters = [f for f in spec.filters if f.field != "assunto"]
                spec.filters.append(ReportFilter(field="assunto", operator="contains", value=raw_gv.upper()))
                steps.append("genre_scope")
                notes.append(f"gênero '{raw_gv.upper()}'")

        # Filtro explícito por Local de Estoque (código ou nome) em Vendas
        m_loc_num = re.search(r"\b(?:cod_local|local\s+de\s+estoque|local)\s*(?:n[oº°]?\.?\s*)?(\d{1,5})\b", txt)
        if m_loc_num:
            spec.filters = [f for f in spec.filters if f.field != "cod_local"]
            spec.filters.append(ReportFilter(field="cod_local", operator="eq", value=m_loc_num.group(1)))
            notes.append(f"Local de Estoque #{m_loc_num.group(1)}")
        else:
            m_loc_name = re.search(r"(?:do\s+|no\s+)?local\s+de\s+estoque\s+([a-z0-9\s&\-\.]{2,40})", txt)
            if m_loc_name:
                raw_loc = re.split(r"\b(?:por|agrupado|ordenado|com|da filial|na filial|filial|onde|que|no mes|mes|em|de 20|entre)\b", m_loc_name.group(1).strip())[0].strip()
                if raw_loc and raw_loc not in ("s", "todos", "especifico", "x"):
                    spec.filters = [f for f in spec.filters if f.field != "local_estoque"]
                    spec.filters.append(ReportFilter(field="local_estoque", operator="contains", value=raw_loc.upper()))
                    notes.append(f"local '{raw_loc.upper()}'")

    elif spec.dataset_id == "notas_fiscais":
        # Direção (Emitidas / Recebidas / Ambas)
        if any(k in txt for k in ("emitidas e recebidas", "recebidas e emitidas", "ambas")):
            spec.filters = [f for f in spec.filters if f.field != "tipo_nota"]
            steps.append("invoice_direction")
            notes.append("Emitidas e Recebidas")
        elif any(k in txt for k in ("emitida", "emitidas", "saida", "saidas")):
            spec.filters = [f for f in spec.filters if f.field != "tipo_nota"]
            spec.filters.append(ReportFilter(field="tipo_nota", operator="eq", value="EMITIDA"))
            steps.append("invoice_direction")
            notes.append("Notas Emitidas")
        elif any(k in txt for k in ("recebida", "recebidas", "entrada", "entradas", "compra", "compras")):
            spec.filters = [f for f in spec.filters if f.field != "tipo_nota"]
            spec.filters.append(ReportFilter(field="tipo_nota", operator="eq", value="RECEBIDA"))
            steps.append("invoice_direction")
            notes.append("Notas Recebidas")

        # Identificador / Operação Fiscal (PARAMETROS_FISCAIS)
        explicit_id_map = [
            ("svenda", "SVENDA", "EMITIDA"),
            ("sconsig", "SCONSIG", "EMITIDA"),
            ("sdoacao", "SDOACAO", "EMITIDA"),
            ("sdevolu", "SDEVOLU", "EMITIDA"),
            ("sdevsim", "SDEVSIM", "EMITIDA"),
            ("sexposi", "SEXPOSI", "EMITIDA"),
            ("stransf", "STRANSF", "EMITIDA"),
            ("ecompra", "ECOMPRA", "RECEBIDA"),
            ("econsig", "ECONSIG", "RECEBIDA"),
            ("edoacao", "EDOACAO", "RECEBIDA"),
            ("edevolu", "EDEVOLU", "RECEBIDA"),
            ("edevsim", "EDEVSIM", "RECEBIDA"),
        ]
        matched_op = False
        for kw, code, dir_val in explicit_id_map:
            if re.search(rf"\b{kw}\b", txt):
                spec.filters = [f for f in spec.filters if f.field not in ("identificador_fiscal", "operacao_fiscal", "tipo_nota")]
                spec.filters.append(ReportFilter(field="tipo_nota", operator="eq", value=dir_val))
                spec.filters.append(ReportFilter(field="identificador_fiscal", operator="eq", value=code))
                if code in ("SVENDA", "ECOMPRA") and "sem financeiro" not in txt:
                    spec.filters = [f for f in spec.filters if f.field != "gerou_financeiro"]
                    spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
                steps.extend(["invoice_direction", "invoice_operation"])
                notes.append(f"identificador {code}")
                matched_op = True
                break

        if not matched_op:
            if any(k in txt for k in ("acerto de consignacao", "acerto consignacao")):
                spec.filters = [f for f in spec.filters if f.field not in ("identificador_fiscal", "operacao_fiscal")]
                spec.filters.append(ReportFilter(field="operacao_fiscal", operator="contains", value="ACERTO CONSIGNAÇÃO"))
                if "sem financeiro" not in txt:
                    spec.filters = [f for f in spec.filters if f.field != "gerou_financeiro"]
                    spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
                steps.append("invoice_operation")
                notes.append("Acerto de Consignação")
            elif any(k in txt for k in ("remessa de consignacao", "remessa consignacao", "consignacao")):
                spec.filters = [f for f in spec.filters if f.field not in ("identificador_fiscal", "operacao_fiscal")]
                spec.filters.append(ReportFilter(field="operacao_fiscal", operator="contains", value="CONSIGNAÇÃO"))
                steps.append("invoice_operation")
                notes.append("Consignação")
            elif any(k in txt for k in ("doacao", "doacoes")):
                spec.filters = [f for f in spec.filters if f.field not in ("identificador_fiscal", "operacao_fiscal")]
                spec.filters.append(ReportFilter(field="operacao_fiscal", operator="contains", value="DOAÇÃO"))
                steps.append("invoice_operation")
                notes.append("Doações")
            elif any(k in txt for k in ("devolucao", "devolucoes")):
                spec.filters = [f for f in spec.filters if f.field not in ("identificador_fiscal", "operacao_fiscal")]
                spec.filters.append(ReportFilter(field="operacao_fiscal", operator="contains", value="DEVOLUÇÃO"))
                steps.append("invoice_operation")
                notes.append("Devoluções")
            elif any(k in txt for k in ("compra", "compras")):
                spec.filters = [f for f in spec.filters if f.field not in ("identificador_fiscal", "operacao_fiscal", "gerou_financeiro")]
                spec.filters.append(ReportFilter(field="identificador_fiscal", operator="eq", value="ECOMPRA"))
                if "sem financeiro" not in txt:
                    spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
                steps.append("invoice_operation")
                notes.append("Compras c/ Financeiro (ECOMPRA)")
            elif any(k in txt for k in ("venda", "vendas")):
                spec.filters = [f for f in spec.filters if f.field not in ("identificador_fiscal", "operacao_fiscal", "gerou_financeiro")]
                spec.filters.append(ReportFilter(field="identificador_fiscal", operator="eq", value="SVENDA"))
                if "sem financeiro" not in txt:
                    spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
                steps.append("invoice_operation")
                notes.append("Vendas c/ Financeiro (SVENDA)")

        # Financeiro explícito
        if any(k in txt for k in ("nao gerou financeiro", "sem financeiro", "nao gerou contas")):
            spec.filters = [f for f in spec.filters if f.field != "gerou_financeiro"]
            spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="NÃO"))
            notes.append("sem financeiro")
        elif any(k in txt for k in ("gerou financeiro", "gerou contas a receber", "gerou contas a pagar", "com financeiro")):
            spec.filters = [f for f in spec.filters if f.field != "gerou_financeiro"]
            spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
            notes.append("gerou financeiro")

        # Canceladas
        if any(k in txt for k in ("cancelada", "canceladas")):
            spec.filters = [f for f in spec.filters if f.field != "situacao_nf"]
            spec.filters.append(ReportFilter(field="situacao_nf", operator="eq", value="CANCELADA"))
            notes.append("somente canceladas")

        # Número da nota explícito
        m_nf = re.search(r"\b(?:nf|nota(?:\s+fiscal)?|numero(?:\s+da\s+nota)?)\s*(?:n[oº°]?\.?\s*)?(\d{2,10})\b", txt)
        if m_nf:
            nf_num = m_nf.group(1)
            spec.filters = [f for f in spec.filters if f.field != "nro_nf"]
            spec.filters.append(ReportFilter(field="nro_nf", operator="eq", value=nf_num))
            steps.extend(["invoice_search", "grouping"])
            notes.append(f"NF nº {nf_num}")

        # Cliente / Fornecedor
        m_cli_nf = re.search(r"(?:do\s+|de\s+|para\s+)?cliente\s+([a-z0-9\s&\-\.]{2,40})", txt)
        if m_cli_nf:
            raw_p = re.split(r"\b(?:com|por|agrupado|da filial|na filial|filial|no mes|mes|em|de 20|entre|emitida|emitidas|recebida|recebidas)\b", m_cli_nf.group(1).strip())[0].strip()
            if raw_p and raw_p not in ("s", "todos", "especifico", "x"):
                spec.filters = [f for f in spec.filters if f.field not in ("tipo_parceiro", "parceiro_nome")]
                spec.filters.append(ReportFilter(field="tipo_parceiro", operator="eq", value="CLIENTE"))
                spec.filters.append(ReportFilter(field="parceiro_nome", operator="contains", value=raw_p.upper()))
                steps.append("invoice_search")
                notes.append(f"cliente '{raw_p.upper()}'")
        else:
            m_forn_nf = re.search(r"(?:do\s+|de\s+)?fornecedor\s+([a-z0-9\s&\-\.]{2,40})", txt)
            if m_forn_nf:
                raw_p = re.split(r"\b(?:com|por|agrupado|da filial|na filial|filial|no mes|mes|em|de 20|entre|emitida|emitidas|recebida|recebidas)\b", m_forn_nf.group(1).strip())[0].strip()
                if raw_p and raw_p not in ("es", "todos", "especifico", "x"):
                    spec.filters = [f for f in spec.filters if f.field not in ("tipo_parceiro", "parceiro_nome")]
                    spec.filters.append(ReportFilter(field="tipo_parceiro", operator="eq", value="FORNECEDOR"))
                    spec.filters.append(ReportFilter(field="parceiro_nome", operator="contains", value=raw_p.upper()))
                    steps.append("invoice_search")
                    notes.append(f"fornecedor '{raw_p.upper()}'")

        # Agrupamento em Notas Fiscais
        if any(k in txt for k in ("por operacao", "por parametro", "resumo operacao")):
            spec.group_by = "OPERACAO"
            spec.columns = list(ds_meta["default_columns_by_group"]["OPERACAO"])
            steps.append("grouping")
            notes.append("agrupado por Operação Fiscal")
        elif any(k in txt for k in ("por cliente", "por fornecedor", "por parceiro", "clientes com notas", "fornecedores com notas")):
            spec.group_by = "PARCEIRO"
            spec.columns = list(ds_meta["default_columns_by_group"]["PARCEIRO"])
            if "clientes com notas" in txt or "por cliente" in txt:
                spec.filters = [f for f in spec.filters if f.field != "tipo_parceiro"]
                spec.filters.append(ReportFilter(field="tipo_parceiro", operator="eq", value="CLIENTE"))
            elif "fornecedores com notas" in txt or "por fornecedor" in txt:
                spec.filters = [f for f in spec.filters if f.field != "tipo_parceiro"]
                spec.filters.append(ReportFilter(field="tipo_parceiro", operator="eq", value="FORNECEDOR"))
            steps.append("grouping")
            notes.append("agrupado por Parceiro")
        elif any(k in txt for k in ("por filial", "entre filiais")):
            spec.group_by = "FILIAL"
            spec.columns = list(ds_meta["default_columns_by_group"]["FILIAL"])
            steps.append("grouping")
            notes.append("agrupado por Filial")

    elif spec.dataset_id == "clientes_cnpj":
        if any(k in txt for k in ("filial", "filiais", "da empresa", "minhas filiais")) and "cliente" not in txt:
            spec.group_by = "FILIAIS_EMPRESA"
            spec.columns = list(ds_meta["default_columns_by_group"]["FILIAIS_EMPRESA"])
            spec.filters = []
            steps.extend(["client_scope", "grouping"])
            notes.append("CNPJs das filiais")
        elif "cnpj" in txt:
            spec.filters = [f for f in spec.filters if f.field != "tipo_pessoa"]
            spec.filters.append(ReportFilter(field="tipo_pessoa", operator="eq", value="PJ"))
            steps.append("client_scope")
            notes.append("apenas PJ (CNPJ)")

    elif spec.dataset_id == "financeiro_receber":
        if any(k in txt for k in ("vencido", "vencidos", "atrasado", "atrasados", "inadimplen")):
            spec.filters = [f for f in spec.filters if f.field != "status_titulo"]
            spec.filters.append(ReportFilter(field="status_titulo", operator="eq", value="VENCIDO"))
            steps.append("fin_status")
            notes.append("apenas vencidos")
        elif any(k in txt for k in ("pago", "pagos", "recebidos")):
            spec.filters = [f for f in spec.filters if f.field != "status_titulo"]
            spec.filters.append(ReportFilter(field="status_titulo", operator="eq", value="PAGO"))
            steps.append("fin_status")
            notes.append("apenas pagos")
        elif any(k in txt for k in ("aberto", "devendo", "a receber")):
            spec.filters = [f for f in spec.filters if f.field != "status_titulo"]
            spec.filters.append(ReportFilter(field="status_titulo", operator="eq", value="ABERTO"))
            steps.append("fin_status")

        if any(k in txt for k in ("por forma", "forma de pagamento", "forma de recebimento")):
            spec.group_by = "FORMA_PAGTO"
            spec.columns = list(ds_meta["default_columns_by_group"]["FORMA_PAGTO"])
            steps.append("grouping")
            notes.append("agrupado por Forma de Recebimento")
        elif any(k in txt for k in ("por origem", "venda x manual", "manual x venda")):
            spec.group_by = "ORIGEM"
            spec.columns = list(ds_meta["default_columns_by_group"]["ORIGEM"])
            steps.append("grouping")
            notes.append("agrupado por Origem")

        if any(k in txt for k in ("lancamento manual", "manuais", "avulso")):
            spec.filters = [f for f in spec.filters if f.field != "origem_lancamento"]
            spec.filters.append(ReportFilter(field="origem_lancamento", operator="eq", value="LANÇAMENTO MANUAL"))
            notes.append("somente manuais")

        m_cli = re.search(r"cliente\s+([a-z0-9\s&\-\.]{2,40})", txt)
        if m_cli:
            raw_c = re.split(r"\b(?:esta|estao|deve|devendo|na filial|da filial|filial|em aberto|vencido)\b", m_cli.group(1).strip())[0].strip()
            if raw_c and raw_c not in ("s", "todos", "especifico", "x"):
                spec.filters = [f for f in spec.filters if f.field != "cliente_nome"]
                spec.filters.append(ReportFilter(field="cliente_nome", operator="contains", value=raw_c.upper()))
                steps.append("entity_filter")
                notes.append(f"cliente '{raw_c.upper()}'")

    elif spec.dataset_id == "financeiro_pagar":
        if any(k in txt for k in ("vencido", "vencidos", "atrasado", "atrasados")):
            spec.filters = [f for f in spec.filters if f.field != "status_titulo"]
            spec.filters.append(ReportFilter(field="status_titulo", operator="eq", value="VENCIDO"))
            steps.append("fin_status")
            notes.append("apenas vencidos")
        elif any(k in txt for k in ("pago", "pagos")):
            spec.filters = [f for f in spec.filters if f.field != "status_titulo"]
            spec.filters.append(ReportFilter(field="status_titulo", operator="eq", value="PAGO"))
            steps.append("fin_status")
            notes.append("apenas pagos")
        elif any(k in txt for k in ("aberto", "pagar")):
            spec.filters = [f for f in spec.filters if f.field != "status_titulo"]
            spec.filters.append(ReportFilter(field="status_titulo", operator="eq", value="ABERTO"))
            steps.append("fin_status")

        if any(k in txt for k in ("por departamento", "departamentos")):
            spec.group_by = "DEPARTAMENTO"
            spec.columns = list(ds_meta["default_columns_by_group"]["DEPARTAMENTO"])
            steps.append("grouping")
            notes.append("agrupado por Departamento")
        elif any(k in txt for k in ("por centro de custo", "centro de custo", "centros de custo")):
            spec.group_by = "CENTRO_CUSTO"
            spec.columns = list(ds_meta["default_columns_by_group"]["CENTRO_CUSTO"])
            steps.append("grouping")
            notes.append("agrupado por Centro de Custo")
        elif any(k in txt for k in ("por grupo de despesa", "grupo de despesa", "grupos de despesa")):
            spec.group_by = "GRUPO_DESPESA"
            spec.columns = list(ds_meta["default_columns_by_group"]["GRUPO_DESPESA"])
            steps.append("grouping")
            notes.append("agrupado por Grupo de Despesa")
        elif any(k in txt for k in ("por despesa", "por tipo de despesa", "tipos de despesa")):
            spec.group_by = "DESPESA"
            spec.columns = list(ds_meta["default_columns_by_group"]["DESPESA"])
            steps.append("grouping")
            notes.append("agrupado por Tipo de Despesa")
        elif any(k in txt for k in ("por origem", "origem")):
            spec.group_by = "ORIGEM"
            spec.columns = list(ds_meta["default_columns_by_group"]["ORIGEM"])
            steps.append("grouping")
            notes.append("agrupado por Origem")

        if any(k in txt for k in ("projecao", "projecoes")):
            spec.filters = [f for f in spec.filters if f.field != "origem_lancamento"]
            spec.filters.append(ReportFilter(field="origem_lancamento", operator="eq", value="PROJEÇÃO"))
            notes.append("somente Projeções")
        elif any(k in txt for k in ("lancamento manual", "manuais", "avulso")):
            spec.filters = [f for f in spec.filters if f.field != "origem_lancamento"]
            spec.filters.append(ReportFilter(field="origem_lancamento", operator="eq", value="LANÇAMENTO MANUAL"))
            notes.append("somente Manuais")

        m_forn = re.search(r"fornecedor\s+([a-z0-9\s&\-\.]{2,40})", txt)
        if m_forn:
            raw_f = re.split(r"\b(?:esta|estao|precisamos|pagar|na filial|da filial|filial|em aberto|vencido)\b", m_forn.group(1).strip())[0].strip()
            if raw_f and raw_f not in ("es", "todos", "especifico", "x"):
                spec.filters = [f for f in spec.filters if f.field != "fornecedor_nome"]
                spec.filters.append(ReportFilter(field="fornecedor_nome", operator="contains", value=raw_f.upper()))
                steps.append("entity_filter")
                notes.append(f"fornecedor '{raw_f.upper()}'")

    elif spec.dataset_id == "fluxo_caixa":
        if any(k in txt for k in ("mensal", "por mes", "mes a mes")):
            spec.group_by = "MENSAL"
            spec.columns = list(ds_meta["default_columns_by_group"]["MENSAL"])
            spec.sort_by = "competencia"
            spec.sort_dir = "ASC"
            steps.append("grouping")
            notes.append("visão Mensal")
        elif any(k in txt for k in ("por origem", "por tipo de lancamento")):
            spec.group_by = "ORIGEM"
            spec.columns = list(ds_meta["default_columns_by_group"]["ORIGEM"])
            spec.sort_by = "total_entradas"
            spec.sort_dir = "DESC"
            steps.append("grouping")
            notes.append("por Origem")
        elif any(k in txt for k in ("por filial", "entre filiais")):
            spec.group_by = "FILIAL"
            spec.columns = list(ds_meta["default_columns_by_group"]["FILIAL"])
            steps.append("grouping")
            notes.append("por Filial")
        elif any(k in txt for k in ("analitico", "titulo a titulo", "detalhado", "lancamento a lancamento")):
            spec.group_by = "NONE"
            spec.columns = list(ds_meta["default_columns_by_group"]["NONE"])
            spec.sort_by = "data_referencia"
            spec.sort_dir = "ASC"
            steps.append("grouping")
            notes.append("analítico título a título")
        elif any(k in txt for k in ("diario", "dia a dia", "por dia")):
            spec.group_by = "DIARIO"
            spec.columns = list(ds_meta["default_columns_by_group"]["DIARIO"])
            spec.sort_by = "data_referencia"
            spec.sort_dir = "ASC"
            steps.append("grouping")
            notes.append("visão Diária")

        if any(k in txt for k in ("sem projecao", "sem projecoes", "excluir projecao")):
            spec.filters = [f for f in spec.filters if f.field != "origem_lancamento"]
            spec.filters.append(ReportFilter(field="origem_lancamento", operator="neq", value="PROJEÇÃO"))
            steps.append("cashflow_origin")
            notes.append("sem projeções")
        elif any(k in txt for k in ("so projecao", "somente projecao", "apenas projecao", "so projecoes")):
            spec.filters = [f for f in spec.filters if f.field != "origem_lancamento"]
            spec.filters.append(ReportFilter(field="origem_lancamento", operator="eq", value="PROJEÇÃO"))
            steps.append("cashflow_origin")
            notes.append("somente Projeções")
        elif any(k in txt for k in ("so manual", "somente manual", "lancamentos manuais")):
            spec.filters = [f for f in spec.filters if f.field != "origem_lancamento"]
            spec.filters.append(ReportFilter(field="origem_lancamento", operator="eq", value="LANÇAMENTO MANUAL"))
            steps.append("cashflow_origin")
            notes.append("somente Manuais")

    # Detecção natural de ordenação (por quantidade, por valor, devoluções, alfabética)
    if any(k in txt for k in ("ordenar por quantidade", "ordenado por quantidade", "por quantidade", "maior quantidade", "mais vendidos em quantidade")):
        if spec.dataset_id == "vendas_faturamento":
            spec.sort_by, spec.sort_dir = "qtd_vendida", "DESC"
            steps.append("sorting")
            notes.append("ordenado por Quantidade Vendida")
        elif spec.dataset_id == "estoque_produtos":
            spec.sort_by, spec.sort_dir = "saldo_disponivel", "DESC"
            steps.append("sorting")
            notes.append("ordenado por Quantidade em Estoque")
        elif spec.dataset_id == "notas_fiscais":
            spec.sort_by, spec.sort_dir = "qtd_exemplares", "DESC"
            steps.append("sorting")
            notes.append("ordenado por Quantidade de Exemplares")
    elif any(k in txt for k in ("ordenar por devoluc", "ordenado por devoluc", "mais devoluc")):
        if spec.dataset_id == "vendas_faturamento":
            spec.sort_by, spec.sort_dir = "valor_devolvido", "DESC"
            steps.append("sorting")
            notes.append("ordenado por Devoluções")
    elif any(k in txt for k in ("ordenar por valor", "ordenado por valor", "maior valor", "por faturamento", "maior faturamento")):
        if spec.dataset_id == "vendas_faturamento":
            spec.sort_by, spec.sort_dir = "venda_liquida_real", "DESC"
            steps.append("sorting")
            notes.append("ordenado por Valor (Venda Líq. Real)")
        elif spec.dataset_id == "estoque_produtos":
            spec.sort_by, spec.sort_dir = "valor_estoque_custo", "DESC"
            steps.append("sorting")
            notes.append("ordenado por Valor em Estoque (Custo)")
        elif spec.dataset_id == "notas_fiscais":
            spec.sort_by, spec.sort_dir = "valor_liquido", "DESC"
            steps.append("sorting")
            notes.append("ordenado por Valor Líquido")
        elif spec.dataset_id in ("financeiro_receber", "financeiro_pagar"):
            spec.sort_by, spec.sort_dir = "saldo_aberto", "DESC"
            steps.append("sorting")
            notes.append("ordenado por Saldo em Aberto")
    elif any(k in txt for k in ("ordem alfabetica", "ordenar por nome", "ordenado por nome", "de a a z")):
        alpha_map = {
            ("estoque_produtos", "EDITORA"): "editora",
            ("estoque_produtos", "GENERO"): "assunto",
            ("estoque_produtos", "FILIAL"): "filial_nome",
            ("vendas_faturamento", "EDITORA"): "editora",
            ("vendas_faturamento", "GENERO"): "assunto",
            ("vendas_faturamento", "CLIENTE"): "cliente_nome",
            ("vendas_faturamento", "LOCAL_ESTOQUE"): "local_estoque",
            ("vendas_faturamento", "OPERACAO"): "operacao_fiscal",
            ("vendas_faturamento", "FILIAL"): "filial_nome",
        }
        alpha_col = alpha_map.get((spec.dataset_id, spec.group_by), "titulo" if spec.dataset_id in ("estoque_produtos", "vendas_faturamento") else ds_meta["default_sort_by"])
        spec.sort_by, spec.sort_dir = alpha_col, "ASC"
        steps.append("sorting")
        notes.append("em ordem alfabética (A → Z)")

    steps_unique = list(dict.fromkeys(steps))
    spec = spec.sanitize()
    summary = f"Preparei seu relatório de {', '.join(notes)}."
    return spec, steps_unique, summary


# ── Motor de Perguntas Guiadas Multi-Domínio (100% Local — 0 Tokens) ─────────
def build_next_guided_question(
    spec: ReportSpec,
    branches: List[Dict[str, Any]],
    answered_steps: List[str],
    is_master: bool = False,
) -> Tuple[Optional[Dict[str, Any]], bool]:
    ds_meta = get_dataset_meta(spec.dataset_id)

    # 1. Filial (sempre sem mostrar códigos técnicos ao Seller!)
    if ds_meta["supports_branches"] and len(branches) > 1 and "branches" not in answered_steps and spec.group_by != "FILIAIS_EMPRESA":
        options = [
            {
                "id": "branches:ALL",
                "label": f"Todas as filiais ({len(branches)})",
                "step": "branches",
                "value": "ALL",
            }
        ]
        for b in branches[:8]:
            opt: Dict[str, Any] = {
                "id": f"branches:{b['id']}",
                "label": b["nome"],
                "step": "branches",
                "value": [int(b["id"])],
            }
            if is_master:
                opt["badge"] = f"Emp {b['cod_empresa']} • Fil {b['cod_filial']}"
            options.append(opt)
        return (
            {
                "step": "branches",
                "question": "Você deseja ver os dados de todas as filiais ou de uma filial específica?",
                "helper": "Você pode combinar múltiplas filiais depois na aba Colunas & Filtros (Alt+2).",
                "options": options,
            },
            False,
        )

    # 2. Perguntas específicas por domínio
    if spec.dataset_id == "estoque_produtos":
        if "stock_scope" not in answered_steps:
            return (
                {
                    "step": "stock_scope",
                    "question": "Em relação ao saldo em estoque, quais produtos você deseja listar?",
                    "helper": "Filtrar por saldo > 0 deixa o relatório mais rápido e focado no acervo disponível.",
                    "options": [
                        {"id": "stock_scope:POSITIVE", "label": "Somente itens com saldo > 0", "badge": "Recomendado", "step": "stock_scope", "value": "POSITIVE"},
                        {"id": "stock_scope:ALL", "label": "Todos os itens (inclui zerados)", "step": "stock_scope", "value": "ALL"},
                        {"id": "stock_scope:ZERO", "label": "Apenas itens zerados (saldo <= 0)", "step": "stock_scope", "value": "ZERO"},
                    ],
                },
                False,
            )
        if "grouping" not in answered_steps:
            opts = [
                {"id": "grouping:NONE", "label": "Analítico por Item e Filial", "step": "grouping", "value": "NONE"},
                {"id": "grouping:EDITORA", "label": "Resumo por Editora", "step": "grouping", "value": "EDITORA"},
                {"id": "grouping:GENERO", "label": "Resumo por Gênero / Assunto", "step": "grouping", "value": "GENERO"},
            ]
            if len(branches) > 1 and (not spec.branch_ids or len(spec.branch_ids) > 1):
                opts.insert(1, {"id": "grouping:ITEM", "label": "Consolidado por Item (soma filiais)", "step": "grouping", "value": "ITEM"})
                opts.append({"id": "grouping:FILIAL", "label": "Comparativo por Filial", "step": "grouping", "value": "FILIAL"})
            return (
                {
                    "step": "grouping",
                    "question": "Como você prefere visualizar os resultados na planilha?",
                    "options": opts,
                },
                False,
            )
        if "publisher_scope" not in answered_steps and not any(f.field == "editora" for f in spec.filters) and spec.group_by not in ("FILIAL", "GENERO"):
            return (
                {
                    "step": "publisher_scope",
                    "question": "Deseja trazer todas as editoras ou filtrar por alguma editora específica?",
                    "allow_text_input": True,
                    "text_placeholder": "Digite o nome da editora (ex.: Companhia das Letras)...",
                    "options": [{"id": "publisher_scope:ALL", "label": "Todas as editoras", "step": "publisher_scope", "value": "ALL"}],
                },
                False,
            )
        if "genre_scope" not in answered_steps and not any(f.field == "assunto" for f in spec.filters) and spec.group_by != "FILIAL":
            return (
                {
                    "step": "genre_scope",
                    "question": "Deseja trazer todos os gêneros ou filtrar por um Gênero / Assunto específico?",
                    "allow_text_input": True,
                    "text_placeholder": "Digite o gênero (ex.: Infantil, Literatura, Arte)...",
                    "options": [{"id": "genre_scope:ALL", "label": "Todos os gêneros", "step": "genre_scope", "value": "ALL"}],
                },
                False,
            )

    elif spec.dataset_id == "vendas_faturamento":
        if "date_range" not in answered_steps:
            return (
                {
                    "step": "date_range",
                    "question": "Qual período de vendas você deseja analisar?",
                    "helper": "Escolha um atalho, selecione as datas exatas abaixo ou digite o mês desejado (ex.: 'novembro de 2026').",
                    "allow_date_range_input": True,
                    "options": [
                        {"id": "date_range:7", "label": "Últimos 7 dias", "step": "date_range", "value": "7"},
                        {"id": "date_range:30", "label": "Últimos 30 dias", "badge": "Recomendado", "step": "date_range", "value": "30"},
                        {"id": "date_range:MONTH", "label": "Mês Atual", "step": "date_range", "value": "MONTH"},
                        {"id": "date_range:LAST_MONTH", "label": "Mês Passado", "step": "date_range", "value": "LAST_MONTH"},
                        {"id": "date_range:90", "label": "Últimos 90 dias", "step": "date_range", "value": "90"},
                    ],
                },
                False,
            )
        if "fiscal_scope" not in answered_steps:
            return (
                {
                    "step": "fiscal_scope",
                    "question": "Qual tipo de operação fiscal (Parâmetro Fiscal) você deseja considerar?",
                    "helper": "Por padrão, Vendas considera apenas notas com identificador SVENDA que geraram financeiro (Contas a Receber), evitando misturar remessas ou doações.",
                    "options": [
                        {"id": "fiscal_scope:VENDA_FIN", "label": "Vendas com Financeiro (SVENDA — Venda + Acerto Consig.)", "badge": "Recomendado", "step": "fiscal_scope", "value": "VENDA_FIN"},
                        {"id": "fiscal_scope:VENDA_NORMAL_FIN", "label": "Somente Venda Normal c/ Financeiro (exclui Acerto Consig.)", "step": "fiscal_scope", "value": "VENDA_NORMAL_FIN"},
                        {"id": "fiscal_scope:ACERTO_CONSIG_FIN", "label": "Somente Acerto de Consignação — Venda c/ Financeiro", "step": "fiscal_scope", "value": "ACERTO_CONSIG_FIN"},
                        {"id": "fiscal_scope:SVENDA_ALL", "label": "Todas as SVENDA (com e sem financeiro)", "step": "fiscal_scope", "value": "SVENDA_ALL"},
                        {"id": "fiscal_scope:SCONSIG", "label": "Remessa de Consignação (SCONSIG)", "step": "fiscal_scope", "value": "SCONSIG"},
                        {"id": "fiscal_scope:SDOACAO", "label": "Doações de Saída (SDOACAO)", "step": "fiscal_scope", "value": "SDOACAO"},
                    ],
                },
                False,
            )
        if "grouping" not in answered_steps:
            return (
                {
                    "step": "grouping",
                    "question": "Como você gostaria de agrupar o relatório de vendas?",
                    "options": [
                        {"id": "grouping:ITEM", "label": "Por Produto (Ranking ISBN)", "step": "grouping", "value": "ITEM"},
                        {"id": "grouping:EDITORA", "label": "Por Editora", "step": "grouping", "value": "EDITORA"},
                        {"id": "grouping:GENERO", "label": "Por Gênero / Assunto", "step": "grouping", "value": "GENERO"},
                        {"id": "grouping:CLIENTE", "label": "Por Cliente", "step": "grouping", "value": "CLIENTE"},
                        {"id": "grouping:LOCAL_ESTOQUE", "label": "Por Local de Estoque", "step": "grouping", "value": "LOCAL_ESTOQUE"},
                        {"id": "grouping:OPERACAO", "label": "Por Operação Fiscal (Venda x Acerto x Remessa)", "step": "grouping", "value": "OPERACAO"},
                        {"id": "grouping:FILIAL", "label": "Por Filial", "step": "grouping", "value": "FILIAL"},
                        {"id": "grouping:NONE", "label": "Analítico (Nota a Nota / Item)", "step": "grouping", "value": "NONE"},
                    ],
                },
                False,
            )
        if "genre_scope" not in answered_steps and not any(f.field == "assunto" for f in spec.filters) and spec.group_by not in ("FILIAL", "OPERACAO"):
            return (
                {
                    "step": "genre_scope",
                    "question": "Deseja trazer todos os gêneros ou filtrar por um Gênero / Assunto específico?",
                    "allow_text_input": True,
                    "text_placeholder": "Digite o gênero (ex.: Infantil, Literatura, Arte)...",
                    "options": [{"id": "genre_scope:ALL", "label": "Todos os gêneros", "step": "genre_scope", "value": "ALL"}],
                },
                False,
            )

    elif spec.dataset_id == "notas_fiscais":
        if "invoice_direction" not in answered_steps:
            return (
                {
                    "step": "invoice_direction",
                    "question": "Quais notas fiscais você deseja consultar?",
                    "helper": "Você pode ver notas emitidas (saídas), notas recebidas (entradas) ou ambas na mesma planilha.",
                    "options": [
                        {"id": "invoice_direction:ALL", "label": "Ambas (Emitidas e Recebidas)", "badge": "Visão completa", "step": "invoice_direction", "value": "ALL"},
                        {"id": "invoice_direction:EMITIDA", "label": "Somente Notas Emitidas (Saídas)", "step": "invoice_direction", "value": "EMITIDA"},
                        {"id": "invoice_direction:RECEBIDA", "label": "Somente Notas Recebidas (Entradas)", "step": "invoice_direction", "value": "RECEBIDA"},
                    ],
                },
                False,
            )
        if "date_range" not in answered_steps:
            return (
                {
                    "step": "date_range",
                    "question": "Qual período de emissão das notas fiscais você deseja consultar?",
                    "helper": "Escolha um atalho, selecione as datas exatas abaixo ou digite o mês desejado (ex.: 'novembro de 2026').",
                    "allow_date_range_input": True,
                    "options": [
                        {"id": "date_range:7", "label": "Últimos 7 dias", "step": "date_range", "value": "7"},
                        {"id": "date_range:30", "label": "Últimos 30 dias", "badge": "Recomendado", "step": "date_range", "value": "30"},
                        {"id": "date_range:MONTH", "label": "Mês Atual", "step": "date_range", "value": "MONTH"},
                        {"id": "date_range:LAST_MONTH", "label": "Mês Passado", "step": "date_range", "value": "LAST_MONTH"},
                        {"id": "date_range:90", "label": "Últimos 90 dias", "step": "date_range", "value": "90"},
                    ],
                },
                False,
            )
        if "invoice_operation" not in answered_steps:
            return (
                {
                    "step": "invoice_operation",
                    "question": "Deseja filtrar por operação fiscal (Parâmetro Fiscal) e financeiro?",
                    "helper": "Vendas e Compras com Financeiro filtram exatamente as notas que geraram Contas a Receber / Contas a Pagar.",
                    "options": [
                        {"id": "invoice_operation:ALL", "label": "Todas as Operações Fiscais", "step": "invoice_operation", "value": "ALL"},
                        {"id": "invoice_operation:VENDA_FIN", "label": "Vendas c/ Financeiro (SVENDA + Gerou CR)", "badge": "Confiável", "step": "invoice_operation", "value": "VENDA_FIN"},
                        {"id": "invoice_operation:COMPRA_FIN", "label": "Compras c/ Financeiro (ECOMPRA + Gerou CP)", "badge": "Confiável", "step": "invoice_operation", "value": "COMPRA_FIN"},
                        {"id": "invoice_operation:REMESSA_CONSIG", "label": "Remessa / Entrada de Consignação (SCONSIG / ECONSIG)", "step": "invoice_operation", "value": "REMESSA_CONSIG"},
                        {"id": "invoice_operation:ACERTO_CONSIG", "label": "Acerto de Consignação (Venda / Compra)", "step": "invoice_operation", "value": "ACERTO_CONSIG"},
                        {"id": "invoice_operation:DOACAO", "label": "Doações (SDOACAO / EDOACAO)", "step": "invoice_operation", "value": "DOACAO"},
                        {"id": "invoice_operation:DEVOLUCAO", "label": "Devoluções (Venda, Compra e Consignação)", "step": "invoice_operation", "value": "DEVOLUCAO"},
                    ],
                },
                False,
            )
        if "invoice_search" not in answered_steps and not any(f.field in ("nro_nf", "parceiro_nome") for f in spec.filters):
            return (
                {
                    "step": "invoice_search",
                    "question": "Deseja filtrar por um Nº de Nota Fiscal, Cliente ou Fornecedor específico?",
                    "helper": "Digite apenas números para buscar pelo Nº da Nota, ou o nome/razão social do Cliente ou Fornecedor.",
                    "allow_text_input": True,
                    "text_placeholder": "Ex.: 45890 ou nome do cliente / fornecedor...",
                    "options": [
                        {"id": "invoice_search:ALL", "label": "Todas as notas do período", "step": "invoice_search", "value": "ALL"},
                        {"id": "invoice_search:ONLY_CLIENTES", "label": "Somente Notas de Clientes (Emitidas e Recebidas)", "step": "invoice_search", "value": "ONLY_CLIENTES"},
                        {"id": "invoice_search:ONLY_FORNECEDORES", "label": "Somente Notas de Fornecedores (Emitidas e Recebidas)", "step": "invoice_search", "value": "ONLY_FORNECEDORES"},
                    ],
                },
                False,
            )
        if "grouping" not in answered_steps:
            return (
                {
                    "step": "grouping",
                    "question": "Como você prefere visualizar as notas fiscais na planilha?",
                    "helper": "Na Lista de Notas você pode clicar em qualquer linha para abrir os volumes, títulos financeiros e itens da nota.",
                    "options": [
                        {"id": "grouping:NONE", "label": "Lista de Notas Fiscais (Clique para ver Itens & Financeiro)", "badge": "Recomendado", "step": "grouping", "value": "NONE"},
                        {"id": "grouping:OPERACAO", "label": "Resumo por Operação Fiscal (SVENDA / ECOMPRA / SCONSIG...)", "step": "grouping", "value": "OPERACAO"},
                        {"id": "grouping:PARCEIRO", "label": "Resumo por Cliente / Fornecedor (Emitidas x Recebidas)", "step": "grouping", "value": "PARCEIRO"},
                        {"id": "grouping:FILIAL", "label": "Resumo por Filial", "step": "grouping", "value": "FILIAL"},
                    ],
                },
                False,
            )

    elif spec.dataset_id == "fornecedores_cadastro":
        if "grouping" not in answered_steps:
            return (
                {
                    "step": "grouping",
                    "question": "Como deseja visualizar os fornecedores?",
                    "options": [
                        {"id": "grouping:NONE", "label": "Lista Completa de Fornecedores", "badge": "Com CNPJ e prazos", "step": "grouping", "value": "NONE"},
                        {"id": "grouping:GRUPO", "label": "Resumo por Grupo de Fornecedores", "step": "grouping", "value": "GRUPO"},
                        {"id": "grouping:FILIAL", "label": "Total de Fornecedores por Filial", "step": "grouping", "value": "FILIAL"},
                    ],
                },
                False,
            )

    elif spec.dataset_id == "clientes_cnpj":
        if "client_scope" not in answered_steps:
            return (
                {
                    "step": "client_scope",
                    "question": "Quais CNPJs / cadastros você deseja consultar?",
                    "options": [
                        {"id": "client_scope:PJ", "label": "Clientes com CNPJ (Pessoa Jurídica)", "badge": "Recomendado", "step": "client_scope", "value": "PJ"},
                        {"id": "client_scope:ALL", "label": "Todos os Clientes (CNPJ e CPF)", "step": "client_scope", "value": "ALL"},
                        {"id": "client_scope:FILIAIS", "label": "CNPJs das Filiais da Empresa", "step": "client_scope", "value": "FILIAIS"},
                    ],
                },
                False,
            )

    elif spec.dataset_id in ("financeiro_receber", "financeiro_pagar"):
        is_rec = spec.dataset_id == "financeiro_receber"
        if "fin_status" not in answered_steps:
            return (
                {
                    "step": "fin_status",
                    "question": "Quais títulos financeiros você deseja consultar?",
                    "options": [
                        {"id": "fin_status:ABERTO", "label": "Em Aberto (A Receber)" if is_rec else "Em Aberto (A Pagar)", "badge": "Recomendado", "step": "fin_status", "value": "ABERTO"},
                        {"id": "fin_status:VENCIDO", "label": "Somente Vencidos (Em Atraso)", "step": "fin_status", "value": "VENCIDO"},
                        {"id": "fin_status:PAGO", "label": "Somente Pagos / Baixados", "step": "fin_status", "value": "PAGO"},
                        {"id": "fin_status:ALL", "label": "Todos (Abertos e Pagos)", "step": "fin_status", "value": "ALL"},
                    ],
                },
                False,
            )
        if "grouping" not in answered_steps:
            if is_rec:
                grp_opts = [
                    {"id": "grouping:CLIENTE", "label": "Consolidado por Cliente (quanto cada um deve)", "badge": "Recomendado", "step": "grouping", "value": "CLIENTE"},
                    {"id": "grouping:FORMA_PAGTO", "label": "Por Forma de Recebimento (Boleto, Cartão, Pix...)", "step": "grouping", "value": "FORMA_PAGTO"},
                    {"id": "grouping:ORIGEM", "label": "Por Origem (Venda NF × Manual)", "step": "grouping", "value": "ORIGEM"},
                    {"id": "grouping:NONE", "label": "Analítico (Título a Título com Vencimento)", "step": "grouping", "value": "NONE"},
                    {"id": "grouping:FILIAL", "label": "Resumo por Filial", "step": "grouping", "value": "FILIAL"},
                ]
            else:
                grp_opts = [
                    {"id": "grouping:FORNECEDOR", "label": "Por Fornecedor", "badge": "Recomendado", "step": "grouping", "value": "FORNECEDOR"},
                    {"id": "grouping:DEPARTAMENTO", "label": "1. Por Departamento", "step": "grouping", "value": "DEPARTAMENTO"},
                    {"id": "grouping:CENTRO_CUSTO", "label": "2. Por Centro de Custo", "step": "grouping", "value": "CENTRO_CUSTO"},
                    {"id": "grouping:GRUPO_DESPESA", "label": "3. Por Grupo de Despesa", "step": "grouping", "value": "GRUPO_DESPESA"},
                    {"id": "grouping:DESPESA", "label": "4. Por Tipo de Despesa", "step": "grouping", "value": "DESPESA"},
                    {"id": "grouping:ORIGEM", "label": "Por Origem (Compra × Projeção × Manual)", "step": "grouping", "value": "ORIGEM"},
                    {"id": "grouping:NONE", "label": "Analítico (Título a Título c/ 4 Classificações)", "step": "grouping", "value": "NONE"},
                    {"id": "grouping:FILIAL", "label": "Resumo por Filial", "step": "grouping", "value": "FILIAL"},
                ]
            return (
                {
                    "step": "grouping",
                    "question": "Como deseja agrupar ou classificar os títulos financeiros?",
                    "options": grp_opts,
                },
                False,
            )
        entity_field = "cliente_nome" if is_rec else "fornecedor_nome"
        if "entity_filter" not in answered_steps and not any(f.field == entity_field for f in spec.filters) and spec.group_by not in ("FILIAL", "DEPARTAMENTO", "CENTRO_CUSTO", "GRUPO_DESPESA", "DESPESA", "FORMA_PAGTO", "ORIGEM"):
            lbl = "cliente" if is_rec else "fornecedor"
            return (
                {
                    "step": "entity_filter",
                    "question": f"Deseja consultar todos os {lbl}s ou filtrar por um {lbl} específico?",
                    "allow_text_input": True,
                    "text_placeholder": f"Digite o nome do {lbl}...",
                    "options": [{"id": "entity_filter:ALL", "label": f"Todos os {lbl}s", "step": "entity_filter", "value": "ALL"}],
                },
                False,
            )

    elif spec.dataset_id == "fluxo_caixa":
        if "date_range" not in answered_steps:
            return (
                {
                    "step": "date_range",
                    "question": "Qual período você deseja analisar no Fluxo de Caixa?",
                    "helper": "Títulos pagos/recebidos entram na data de pagamento; títulos em aberto entram na data de vencimento.",
                    "allow_date_range_input": True,
                    "options": [
                        {"id": "date_range:MONTH", "label": "Mês Atual (Completo)", "badge": "Recomendado", "step": "date_range", "value": "MONTH"},
                        {"id": "date_range:NEXT_30", "label": "Próximos 30 dias (Previsto)", "step": "date_range", "value": "NEXT_30"},
                        {"id": "date_range:30", "label": "Últimos 30 dias", "step": "date_range", "value": "30"},
                        {"id": "date_range:LAST_MONTH", "label": "Mês Passado", "step": "date_range", "value": "LAST_MONTH"},
                        {"id": "date_range:90", "label": "Últimos 90 dias", "step": "date_range", "value": "90"},
                    ],
                },
                False,
            )
        if "cashflow_origin" not in answered_steps:
            return (
                {
                    "step": "cashflow_origin",
                    "question": "Quais origens de lançamento deseja incluir no Fluxo de Caixa?",
                    "helper": "Você pode incluir projeções de despesas futuras ou restringir apenas a títulos efetivos (Vendas/Compras).",
                    "options": [
                        {"id": "cashflow_origin:ALL", "label": "Tudo (Vendas + Compras + Projeções + Manuais)", "badge": "Visão completa", "step": "cashflow_origin", "value": "ALL"},
                        {"id": "cashflow_origin:NO_PROJ", "label": "Somente Efetivos (exclui Projeções)", "step": "cashflow_origin", "value": "NO_PROJ"},
                        {"id": "cashflow_origin:ONLY_PROJ", "label": "Somente Lançamentos de Projeção", "step": "cashflow_origin", "value": "ONLY_PROJ"},
                        {"id": "cashflow_origin:ONLY_MANUAL", "label": "Somente Lançamentos Manuais / Avulsos", "step": "cashflow_origin", "value": "ONLY_MANUAL"},
                    ],
                },
                False,
            )
        if "grouping" not in answered_steps:
            return (
                {
                    "step": "grouping",
                    "question": "Qual visão (com gráfico) prefere para o Fluxo de Caixa?",
                    "options": [
                        {"id": "grouping:DIARIO", "label": "Fluxo Diário (Dia a Dia + Gráfico)", "badge": "Recomendado", "step": "grouping", "value": "DIARIO"},
                        {"id": "grouping:MENSAL", "label": "Fluxo Mensal (Mês a Mês + Gráfico)", "step": "grouping", "value": "MENSAL"},
                        {"id": "grouping:ORIGEM", "label": "Por Origem (Venda × Compra × Projeção × Manual)", "step": "grouping", "value": "ORIGEM"},
                        {"id": "grouping:FILIAL", "label": "Comparativo por Filial (+ Gráfico)", "step": "grouping", "value": "FILIAL"},
                        {"id": "grouping:NONE", "label": "Analítico Título a Título (Entradas e Saídas)", "step": "grouping", "value": "NONE"},
                    ],
                },
                False,
            )

    # Etapa final antes de executar: escolha da ordenação (Quantidade, Valor, Alfabética, etc.)
    if "sorting" not in answered_steps:
        sort_q = _build_sorting_question(spec)
        if sort_q is not None:
            return sort_q, False

    return None, True


def _build_sorting_question(spec: ReportSpec) -> Optional[Dict[str, Any]]:
    ds = get_dataset_meta(spec.dataset_id)
    fields = ds["fields"]
    g = spec.group_by
    raw_opts: List[Tuple[str, str, str, Optional[str]]] = []

    if spec.dataset_id == "estoque_produtos":
        alpha_col = {"EDITORA": "editora", "GENERO": "assunto", "FILIAL": "filial_nome"}.get(g, "titulo")
        raw_opts = [
            ("saldo_disponivel", "DESC", "Maior Quantidade (Saldo Disponível)", "Recomendado"),
            ("valor_estoque_custo", "DESC", "Maior Valor em Estoque (Custo R$)", None),
            ("valor_estoque_capa", "DESC", "Maior Valor em Estoque (Capa R$)", None),
            ("preco_capa", "DESC", "Maior Preço de Capa (R$)", None),
            (alpha_col, "ASC", "Ordem Alfabética (A → Z)", None),
        ]
    elif spec.dataset_id == "vendas_faturamento":
        alpha_col = {
            "EDITORA": "editora",
            "GENERO": "assunto",
            "CLIENTE": "cliente_nome",
            "LOCAL_ESTOQUE": "local_estoque",
            "OPERACAO": "operacao_fiscal",
            "FILIAL": "filial_nome",
        }.get(g, "titulo")
        raw_opts = [
            ("venda_liquida_real", "DESC", "Maior Valor (Venda Líq. Real R$)", "Recomendado"),
            ("qtd_vendida", "DESC", "Maior Quantidade Vendida (Unidades)", None),
            ("valor_liquido", "DESC", "Maior Valor Líquido Faturado (R$)", None),
            ("valor_bruto", "DESC", "Maior Valor Bruto (R$)", None),
            ("valor_devolvido", "DESC", "Mais Devoluções (R$)", None),
            (alpha_col, "ASC", "Ordem Alfabética (A → Z)", None),
        ]
    elif spec.dataset_id == "notas_fiscais":
        raw_opts = [
            ("data_emissao", "DESC", "Mais Recentes (Data Emissão)", "Recomendado"),
            ("valor_liquido", "DESC", "Maior Valor Líquido (R$)", None),
            ("qtd_exemplares", "DESC", "Maior Quantidade de Exemplares", None),
            ("volume_nf", "DESC", "Maior Volume (Qtd. Volumes)", None),
        ]
    elif spec.dataset_id in ("financeiro_receber", "financeiro_pagar"):
        raw_opts = [
            ("saldo_aberto", "DESC", "Maior Saldo em Aberto (R$)", "Recomendado"),
            ("valor_vencido", "DESC", "Maior Valor Vencido (R$)", None),
            ("valor_pago", "DESC", "Maior Valor Pago (R$)", None),
            ("qtd_titulos", "DESC", "Maior Quantidade de Títulos", None),
            ("data_vencimento", "ASC", "Vencimento Mais Antigo", None),
        ]
    elif spec.dataset_id == "fluxo_caixa":
        raw_opts = [
            ("data_referencia", "ASC", "Ordem Cronológica (Dia a Dia)", "Recomendado"),
            ("competencia", "ASC", "Ordem Cronológica (Mês a Mês)", "Recomendado"),
            ("saldo_liquido", "DESC", "Maior Saldo Líquido (R$)", None),
            ("valor_a_receber", "DESC", "Maior Valor a Receber (R$)", None),
            ("valor_a_pagar", "DESC", "Maior Valor a Pagar (R$)", None),
        ]
    elif spec.dataset_id == "fornecedores_cadastro":
        raw_opts = [
            ("qtd_fornecedores", "DESC", "Maior Quantidade de Fornecedores", "Recomendado"),
            ("razao_social", "ASC", "Ordem Alfabética (A → Z)", "Recomendado"),
            ("qtd_editoras", "DESC", "Mais Editoras Vinculadas", None),
            ("faturamento_minimo", "DESC", "Maior Faturamento Mínimo (R$)", None),
        ]
    elif spec.dataset_id == "clientes_cnpj":
        raw_opts = [
            ("qtd_cadastros", "DESC", "Maior Quantidade de Cadastros", "Recomendado"),
            ("razao_social", "ASC", "Ordem Alfabética (A → Z)", "Recomendado"),
            ("filial_nome", "ASC", "Ordem Alfabética por Filial", "Recomendado"),
        ]

    options: List[Dict[str, Any]] = []
    for col_key, direction, label, badge in raw_opts:
        meta = fields.get(col_key)
        if not meta or not meta.get("sortable") or g not in meta.get("modes", []):
            continue
        opt: Dict[str, Any] = {
            "id": f"sorting:{col_key}:{direction}",
            "label": label,
            "step": "sorting",
            "value": f"{col_key}:{direction}",
        }
        if badge:
            opt["badge"] = badge
        options.append(opt)

    if len(options) <= 1:
        return None

    return {
        "step": "sorting",
        "question": "Antes de gerar o relatório, como deseja ordenar os resultados?",
        "helper": "Você pode ordenar por quantidade, por valores (R$) ou em ordem alfabética — e alterar depois clicando no cabeçalho da coluna.",
        "options": options,
    }


def apply_quick_answer(
    spec: ReportSpec,
    answered_steps: List[str],
    step: str,
    value: Any,
) -> Tuple[ReportSpec, List[str], str]:
    new_spec = spec.model_copy(deep=True)
    steps = list(answered_steps)
    if step not in steps:
        steps.append(step)

    ds_meta = get_dataset_meta(new_spec.dataset_id)
    ack = "Configuração aplicada."

    if step == "branches":
        if value == "ALL" or not value:
            new_spec.branch_ids = []
            ack = "Ótimo! Vou considerar todas as filiais."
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
            ack = "Filtro aplicado: apenas itens zerados (<= 0)."
        else:
            ack = "Perfeito! Vou trazer todos os itens (com e sem saldo)."

    elif step == "date_range":
        if isinstance(value, dict) and value.get("date_from") and value.get("date_to"):
            d1 = str(value["date_from"]).strip()[:10]
            d2 = str(value["date_to"]).strip()[:10]
            if d1 > d2:
                d1, d2 = d2, d1
            new_spec.date_from = d1
            new_spec.date_to = d2
            ack = f"Período definido: {_fmt_iso_to_br(d1)} até {_fmt_iso_to_br(d2)}."
        elif value == "MONTH":
            if new_spec.dataset_id == "fluxo_caixa":
                d1, d2 = default_current_month_range()
            else:
                today = _today_brt()
                d1 = today.replace(day=1).strftime("%Y-%m-%d")
                d2 = today.strftime("%Y-%m-%d")
            new_spec.date_from = d1
            new_spec.date_to = d2
            ack = f"Período definido: Mês Atual ({_fmt_iso_to_br(d1)} até {_fmt_iso_to_br(d2)})."
        elif value == "NEXT_30":
            today = _today_brt()
            d1 = today.strftime("%Y-%m-%d")
            d2 = (today + timedelta(days=30)).strftime("%Y-%m-%d")
            new_spec.date_from = d1
            new_spec.date_to = d2
            ack = f"Período definido: Próximos 30 dias ({_fmt_iso_to_br(d1)} até {_fmt_iso_to_br(d2)})."
        elif value == "LAST_MONTH":
            today = _today_brt()
            prev_last = today.replace(day=1) - timedelta(days=1)
            d1, d2 = _month_bounds(prev_last.year, prev_last.month)
            new_spec.date_from = d1
            new_spec.date_to = d2
            ack = f"Período definido: Mês Passado — {_PT_MONTH_NAMES[prev_last.month]}/{prev_last.year} ({_fmt_iso_to_br(d1)} até {_fmt_iso_to_br(d2)})."
        else:
            days = int(value) if str(value).isdigit() else 30
            new_spec.date_from, new_spec.date_to = default_date_range_for_days(days)
            ack = f"Período definido: últimos {days} dias ({_fmt_iso_to_br(new_spec.date_from)} até {_fmt_iso_to_br(new_spec.date_to)})."

    elif step == "client_scope":
        if value == "FILIAIS":
            new_spec.group_by = "FILIAIS_EMPRESA"
            new_spec.columns = list(ds_meta["default_columns_by_group"]["FILIAIS_EMPRESA"])
            new_spec.filters = []
            if "grouping" not in steps:
                steps.append("grouping")
            ack = "Definido: CNPJs das filiais cadastradas da empresa."
        elif value == "PJ":
            new_spec.group_by = "NONE"
            new_spec.filters = [f for f in new_spec.filters if f.field != "tipo_pessoa"]
            new_spec.filters.append(ReportFilter(field="tipo_pessoa", operator="eq", value="PJ"))
            ack = "Definido: somente clientes Pessoa Jurídica (CNPJ)."
        else:
            new_spec.group_by = "NONE"
            new_spec.filters = [f for f in new_spec.filters if f.field != "tipo_pessoa"]
            ack = "Definido: todos os clientes cadastrados (CNPJ e CPF)."

    elif step == "fin_status":
        new_spec.filters = [f for f in new_spec.filters if f.field != "status_titulo"]
        if value in ("ABERTO", "VENCIDO", "PAGO"):
            new_spec.filters.append(ReportFilter(field="status_titulo", operator="eq", value=value))
            labels = {"ABERTO": "em aberto", "VENCIDO": "vencidos", "PAGO": "pagos"}
            ack = f"Filtro financeiro aplicado: títulos {labels[value]}."
        else:
            ack = "Filtro financeiro definido: todos os títulos."

    elif step == "grouping":
        valid_groups = {m["id"] for m in ds_meta["group_modes"]}
        if value in valid_groups:
            new_spec.group_by = value
            new_spec.columns = list(ds_meta["default_columns_by_group"].get(value, new_spec.columns))
            if new_spec.dataset_id == "fluxo_caixa":
                if value == "DIARIO" or value == "NONE":
                    new_spec.sort_by = "data_referencia"
                    new_spec.sort_dir = "ASC"
                elif value == "MENSAL":
                    new_spec.sort_by = "competencia"
                    new_spec.sort_dir = "ASC"
                else:
                    new_spec.sort_by = "saldo_liquido"
                    new_spec.sort_dir = "DESC"
            lbl = next((m["label"] for m in ds_meta["group_modes"] if m["id"] == value), value)
            ack = f"Visualização definida: {lbl}."

    elif step == "publisher_scope":
        if value == "ALL" or not str(value or "").strip():
            new_spec.filters = [f for f in new_spec.filters if f.field != "editora"]
            ack = "Certo! Considerando todas as editoras."
        else:
            ed_val = str(value).strip().upper()
            new_spec.filters = [f for f in new_spec.filters if f.field != "editora"]
            new_spec.filters.append(ReportFilter(field="editora", operator="contains", value=ed_val))
            ack = f"Filtro de editora aplicado: '{ed_val}'."

    elif step == "genre_scope":
        if value == "ALL" or not str(value or "").strip():
            new_spec.filters = [f for f in new_spec.filters if f.field != "assunto"]
            ack = "Certo! Considerando todos os gêneros / assuntos."
        else:
            gen_val = str(value).strip().upper()
            new_spec.filters = [f for f in new_spec.filters if f.field != "assunto"]
            new_spec.filters.append(ReportFilter(field="assunto", operator="contains", value=gen_val))
            ack = f"Filtro de gênero / assunto aplicado: '{gen_val}'."

    elif step == "sorting":
        sort_col = ""
        sort_dir = "DESC"
        if isinstance(value, dict):
            sort_col = str(value.get("sort_by") or "").strip()
            sort_dir = "ASC" if str(value.get("sort_dir") or "").upper() == "ASC" else "DESC"
        elif isinstance(value, str) and ":" in value:
            parts = value.split(":", 1)
            sort_col = parts[0].strip()
            sort_dir = "ASC" if parts[1].strip().upper() == "ASC" else "DESC"
        else:
            sort_col = str(value or "").strip()

        fmeta = ds_meta["fields"].get(sort_col)
        if fmeta and fmeta.get("sortable") and new_spec.group_by in fmeta.get("modes", []):
            new_spec.sort_by = sort_col
            new_spec.sort_dir = sort_dir
            dir_lbl = "Crescente (A → Z / Menor → Maior)" if sort_dir == "ASC" else "Decrescente (Maior → Menor)"
            ack = f"Ordenação definida: {fmeta['label']} — {dir_lbl}."
        else:
            ack = "Ordenação padrão mantida."

    elif step == "fiscal_scope":
        new_spec.filters = [
            f for f in new_spec.filters
            if f.field not in ("identificador_fiscal", "operacao_fiscal", "gerou_financeiro")
        ]
        if value == "VENDA_FIN":
            new_spec.filters.append(ReportFilter(field="identificador_fiscal", operator="eq", value="SVENDA"))
            new_spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
            ack = "Filtro fiscal aplicado: Vendas com Financeiro (SVENDA — Venda Normal + Acerto de Consignação)."
        elif value == "VENDA_NORMAL_FIN":
            new_spec.filters.append(ReportFilter(field="operacao_fiscal", operator="eq", value="VENDA"))
            new_spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
            ack = "Filtro fiscal aplicado: Somente Venda Normal com Financeiro (sem Acerto de Consignação)."
        elif value == "ACERTO_CONSIG_FIN":
            new_spec.filters.append(ReportFilter(field="operacao_fiscal", operator="eq", value="ACERTO CONSIGNAÇÃO (VENDA)"))
            new_spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
            ack = "Filtro fiscal aplicado: Somente Acerto de Consignação (Venda com Financeiro)."
        elif value == "SVENDA_ALL":
            new_spec.filters.append(ReportFilter(field="identificador_fiscal", operator="eq", value="SVENDA"))
            ack = "Filtro fiscal aplicado: Todas as notas SVENDA (incluindo com e sem financeiro)."
        elif value == "SCONSIG":
            new_spec.filters.append(ReportFilter(field="identificador_fiscal", operator="eq", value="SCONSIG"))
            ack = "Filtro fiscal aplicado: Remessa de Consignação (SCONSIG)."
        elif value == "SDOACAO":
            new_spec.filters.append(ReportFilter(field="identificador_fiscal", operator="eq", value="SDOACAO"))
            ack = "Filtro fiscal aplicado: Doações de Saída (SDOACAO)."
        else:
            ack = "Escopo fiscal atualizado."

    elif step == "invoice_direction":
        new_spec.filters = [f for f in new_spec.filters if f.field != "tipo_nota"]
        if value == "EMITIDA":
            new_spec.filters.append(ReportFilter(field="tipo_nota", operator="eq", value="EMITIDA"))
            ack = "Definido: somente Notas Fiscais Emitidas (Saídas)."
        elif value == "RECEBIDA":
            new_spec.filters.append(ReportFilter(field="tipo_nota", operator="eq", value="RECEBIDA"))
            ack = "Definido: somente Notas Fiscais Recebidas (Entradas)."
        else:
            ack = "Definido: Notas Emitidas e Recebidas na mesma consulta."

    elif step == "invoice_operation":
        new_spec.filters = [
            f for f in new_spec.filters
            if f.field not in ("identificador_fiscal", "operacao_fiscal", "gerou_financeiro")
        ]
        if value == "VENDA_FIN":
            new_spec.filters = [f for f in new_spec.filters if f.field != "tipo_nota"]
            new_spec.filters.append(ReportFilter(field="tipo_nota", operator="eq", value="EMITIDA"))
            new_spec.filters.append(ReportFilter(field="identificador_fiscal", operator="eq", value="SVENDA"))
            new_spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
            ack = "Filtro aplicado: Notas de Venda (SVENDA) que geraram Contas a Receber."
        elif value == "COMPRA_FIN":
            new_spec.filters = [f for f in new_spec.filters if f.field != "tipo_nota"]
            new_spec.filters.append(ReportFilter(field="tipo_nota", operator="eq", value="RECEBIDA"))
            new_spec.filters.append(ReportFilter(field="identificador_fiscal", operator="eq", value="ECOMPRA"))
            new_spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
            ack = "Filtro aplicado: Notas de Compra (ECOMPRA) que geraram Contas a Pagar."
        elif value == "REMESSA_CONSIG":
            new_spec.filters.append(ReportFilter(field="operacao_fiscal", operator="contains", value="CONSIGNAÇÃO"))
            ack = "Filtro aplicado: Notas de Consignação (Remessa / Entrada)."
        elif value == "ACERTO_CONSIG":
            new_spec.filters.append(ReportFilter(field="operacao_fiscal", operator="contains", value="ACERTO CONSIGNAÇÃO"))
            new_spec.filters.append(ReportFilter(field="gerou_financeiro", operator="eq", value="SIM"))
            ack = "Filtro aplicado: Notas de Acerto de Consignação (Venda / Compra com financeiro)."
        elif value == "DOACAO":
            new_spec.filters.append(ReportFilter(field="operacao_fiscal", operator="contains", value="DOAÇÃO"))
            ack = "Filtro aplicado: Notas de Doação (SDOACAO / EDOACAO)."
        elif value == "DEVOLUCAO":
            new_spec.filters.append(ReportFilter(field="operacao_fiscal", operator="contains", value="DEVOLUÇÃO"))
            ack = "Filtro aplicado: Notas de Devolução."
        else:
            ack = "Certo! Considerando todas as operações fiscais do período."

    elif step == "invoice_search":
        raw_v = str(value or "").strip()
        if raw_v == "ALL" or not raw_v:
            new_spec.filters = [f for f in new_spec.filters if f.field not in ("nro_nf", "parceiro_nome", "tipo_parceiro")]
            ack = "Considerando todas as notas do período."
        elif raw_v == "ONLY_CLIENTES":
            new_spec.filters = [f for f in new_spec.filters if f.field != "tipo_parceiro"]
            new_spec.filters.append(ReportFilter(field="tipo_parceiro", operator="eq", value="CLIENTE"))
            ack = "Filtrado: somente notas vinculadas a Clientes (Emitidas e Recebidas)."
        elif raw_v == "ONLY_FORNECEDORES":
            new_spec.filters = [f for f in new_spec.filters if f.field != "tipo_parceiro"]
            new_spec.filters.append(ReportFilter(field="tipo_parceiro", operator="eq", value="FORNECEDOR"))
            ack = "Filtrado: somente notas vinculadas a Fornecedores (Emitidas e Recebidas)."
        elif raw_v.isdigit():
            new_spec.filters = [f for f in new_spec.filters if f.field != "nro_nf"]
            new_spec.filters.append(ReportFilter(field="nro_nf", operator="eq", value=raw_v))
            if "grouping" not in steps:
                steps.append("grouping")
            new_spec.group_by = "NONE"
            ack = f"Filtrado pelo Nº de Nota Fiscal: {raw_v}."
        else:
            new_spec.filters = [f for f in new_spec.filters if f.field != "parceiro_nome"]
            new_spec.filters.append(ReportFilter(field="parceiro_nome", operator="contains", value=raw_v.upper()))
            ack = f"Filtrado por Cliente / Fornecedor contendo '{raw_v.upper()}'."

    elif step == "cashflow_origin":
        new_spec.filters = [f for f in new_spec.filters if f.field != "origem_lancamento"]
        if value == "NO_PROJ":
            new_spec.filters.append(ReportFilter(field="origem_lancamento", operator="neq", value="PROJEÇÃO"))
            ack = "Fluxo de Caixa filtrado: somente lançamentos efetivos (sem projeções)."
        elif value == "ONLY_PROJ":
            new_spec.filters.append(ReportFilter(field="origem_lancamento", operator="eq", value="PROJEÇÃO"))
            ack = "Fluxo de Caixa filtrado: somente lançamentos de Projeção."
        elif value == "ONLY_MANUAL":
            new_spec.filters.append(ReportFilter(field="origem_lancamento", operator="eq", value="LANÇAMENTO MANUAL"))
            ack = "Fluxo de Caixa filtrado: somente lançamentos manuais / avulsos."
        else:
            ack = "Perfeito! Considerando todas as origens (Vendas, Compras, Projeções e Manuais)."

    elif step == "entity_filter":
        field_key = "cliente_nome" if new_spec.dataset_id == "financeiro_receber" else "fornecedor_nome"
        if value == "ALL" or not str(value or "").strip():
            new_spec.filters = [f for f in new_spec.filters if f.field != field_key]
            ack = "Certo! Considerando todos os cadastros."
        else:
            ent_val = str(value).strip().upper()
            new_spec.filters = [f for f in new_spec.filters if f.field != field_key]
            new_spec.filters.append(ReportFilter(field=field_key, operator="contains", value=ent_val))
            ack = f"Filtro aplicado: contendo '{ent_val}'."

    return new_spec.sanitize(), steps, ack


# ── Chamada Estruturada à Gemini API (Free Tier / Global Key) ────────────────
async def call_gemini_report_planner(
    message: str,
    current_spec: ReportSpec,
    branches: List[Dict[str, Any]],
    answered_steps: List[str],
) -> Tuple[Optional[Dict[str, Any]], int, int, Optional[str]]:
    cfg = get_gemini_config()
    if not cfg["configured"]:
        return None, 0, 0, "GEMINI_API_KEY não configurada"

    compact_datasets = {}
    for ds_id, ds in DATASETS.items():
        compact_datasets[ds_id] = {
            "label": ds["label"],
            "group_modes": [m["id"] for m in ds["group_modes"]],
            "requires_date_range": ds["requires_date_range"],
            "fields": [
                {"key": k, "label": m["label"], "type": m["type"], "modes": m["modes"]}
                for k, m in ds["fields"].items()
            ],
        }

    compact_branches = [
        {"id": b["id"], "nome": b["nome"]}
        for b in branches
    ]

    system_instruction = (
        "Você é o assistente planejador de relatórios do Cronuz B2B para o ERP Horus. "
        "NUNCA escreva SQL. Retorne EXCLUSIVAMENTE um JSON válido.\n"
        "Domínios disponíveis: estoque_produtos, vendas_faturamento, notas_fiscais, fornecedores_cadastro, clientes_cnpj, financeiro_receber, financeiro_pagar, fluxo_caixa.\n"
        "Regras:\n"
        "1. Escolha o dataset_id mais adequado ao pedido do usuário. Use 'fluxo_caixa' para fluxo de caixa, previsto x realizado, a receber e a pagar juntos, recebido e pago, ou projeções no caixa. Use 'notas_fiscais' para notas emitidas/recebidas, compras, doações (SDOACAO/EDOACAO), volumes ou itens da nota.\n"
        "2. Use apenas colunas existentes no dataset_id escolhido e compatíveis com group_by.\n"
        "3. branch_ids deve conter IDs inteiros da lista available_branches, ou [] para todas.\n"
        "4. Em vendas_faturamento e notas_fiscais, quando o usuário falar de VENDAS use identificador_fiscal='SVENDA' e gerou_financeiro='SIM'; quando falar de COMPRAS use tipo_nota='RECEBIDA', identificador_fiscal='ECOMPRA' e gerou_financeiro='SIM'. Para remessa de consignação use SCONSIG/ECONSIG; para doação SDOACAO/EDOACAO; para acerto de consignação use operacao_fiscal contendo 'ACERTO CONSIGNAÇÃO'.\n"
        "5. Para financeiro_receber/financeiro_pagar, o campo status_titulo aceita 'ABERTO', 'VENCIDO' ou 'PAGO'.\n"
        "6. Para clientes_cnpj, tipo_pessoa aceita 'PJ' ou 'PF', situacao aceita 'ATIVO' ou 'INATIVO'.\n"
        "7. Se o usuário NÃO especificou filial (havendo >1 filial), NÃO inclua 'branches' em detected_steps.\n"
        "8. Seja objetivo e amigável em assistant_reply (pt-BR, 1 a 2 frases, sem jargões técnicos).\n"
        "Formato JSON obrigatório:\n"
        "{\n"
        '  "dataset_id": string,\n'
        '  "group_by": string,\n'
        '  "branch_ids": [int],\n'
        '  "date_from": "YYYY-MM-DD" | null,\n'
        '  "date_to": "YYYY-MM-DD" | null,\n'
        '  "columns": [string],\n'
        '  "filters": [{"field": string, "operator": "contains"|"eq"|"neq"|"gt"|"gte"|"lt"|"lte", "value": any}],\n'
        '  "sort_by": string,\n'
        '  "sort_dir": "ASC" | "DESC",\n'
        '  "detected_steps": [string],\n'
        '  "assistant_reply": string\n'
        "}"
    )

    user_payload = {
        "today_brt": _today_brt().strftime("%Y-%m-%d"),
        "user_message": message,
        "current_spec": current_spec.model_dump(),
        "already_answered_steps": answered_steps,
        "available_branches": compact_branches,
        "datasets": compact_datasets,
    }

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{cfg['model']}:generateContent"
    body = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(user_payload, ensure_ascii=False)}]}],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 1000,
            "responseMimeType": "application/json",
        },
    }

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, params={"key": cfg["api_key"]}, json=body)
            if resp.status_code == 429:
                return None, 0, 0, "Limite gratuito da Gemini API atingido momentaneamente (HTTP 429)."
            if resp.status_code != 200:
                return None, 0, 0, f"Gemini API retornou HTTP {resp.status_code}: {resp.text[:200]}"

            data = resp.json()
            usage = data.get("usageMetadata") or {}
            tokens_in = int(usage.get("promptTokenCount") or 0)
            tokens_out = int(usage.get("candidatesTokenCount") or 0)
            candidates = data.get("candidates") or []
            if not candidates:
                return None, tokens_in, tokens_out, "Gemini API sem resposta estruturada."

            parts = (candidates[0].get("content") or {}).get("parts") or []
            raw_text = "".join(str(p.get("text") or "") for p in parts).strip()
            if raw_text.startswith("```"):
                raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.DOTALL).strip()
            parsed = json.loads(raw_text)
            if not isinstance(parsed, dict):
                return None, tokens_in, tokens_out, "JSON da IA em formato inesperado."
            return parsed, tokens_in, tokens_out, None
    except httpx.TimeoutException:
        return None, 0, 0, "Timeout ao consultar Gemini API (20s)."
    except Exception as exc:
        logger.warning("[HorusDynamicReports] Erro ao chamar Gemini API: %s", exc)
        return None, 0, 0, f"Falha na comunicação com Gemini API: {exc}"
