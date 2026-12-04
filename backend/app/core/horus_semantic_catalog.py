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
    "fornecedores_cadastro",
    "clientes_cnpj",
    "financeiro_receber",
    "financeiro_pagar",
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
) -> Dict[str, Any]:
    eff_align = align or ("right" if ftype in ("integer", "currency", "percent") else ("center" if ftype == "date" else "left"))
    return {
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
            {"id": "FILIAL", "label": "Resumo por Filial", "description": "Comparativo consolidado entre filiais."},
        ],
        "default_columns_by_group": {
            "NONE": ["isbn", "titulo", "editora", "filial_nome", "saldo_disponivel", "preco_capa", "custo_medio", "valor_estoque_custo"],
            "ITEM": ["isbn", "titulo", "editora", "saldo_disponivel", "preco_capa", "custo_medio", "valor_estoque_custo"],
            "EDITORA": ["editora", "qtd_skus", "saldo_disponivel", "saldo_fisico", "valor_estoque_custo", "valor_estoque_capa", "margem_bruta_pct"],
            "FILIAL": ["filial_nome", "qtd_skus", "saldo_disponivel", "saldo_fisico", "valor_estoque_custo", "valor_estoque_capa"],
        },
        "fields": {
            "cod_item": _f("cod_item", "Cód. Horus", "Identificação", "code", ["NONE", "ITEM"], align="right"),
            "isbn": _f("isbn", "ISBN / EAN", "Identificação", "code", ["NONE", "ITEM"], default_visible=True),
            "titulo": _f("titulo", "Título do Produto", "Identificação", "text", ["NONE", "ITEM"], default_visible=True),
            "editora": _f("editora", "Editora / Selo", "Classificação", "text", ["NONE", "ITEM", "EDITORA"], default_visible=True),
            "assunto": _f("assunto", "Assunto / Gênero", "Classificação", "text", ["NONE", "ITEM"]),
            "situacao": _f("situacao", "Situação", "Classificação", "text", ["NONE", "ITEM"], align="center"),
            "qtd_caixa": _f("qtd_caixa", "Qtd/Caixa", "Identificação", "integer", ["NONE", "ITEM"]),
            "filial_nome": _f("filial_nome", "Filial", "Filial", "text", ["NONE", "FILIAL"], filterable=False, default_visible=True),
            "qtd_skus": _f("qtd_skus", "Qtd. SKUs", "Estoque", "integer", ["EDITORA", "FILIAL"], filterable=False),
            "saldo_disponivel": _f("saldo_disponivel", "Saldo Disponível", "Estoque", "integer", ["NONE", "ITEM", "EDITORA", "FILIAL"], default_visible=True),
            "saldo_fisico": _f("saldo_fisico", "Saldo Físico", "Estoque", "integer", ["NONE", "ITEM", "EDITORA", "FILIAL"]),
            "saldo_consignado_recebido": _f("saldo_consignado_recebido", "Consig. Recebido (Ref.)", "Estoque", "integer", ["NONE", "ITEM", "EDITORA", "FILIAL"]),
            "saldo_consignado_enviado": _f("saldo_consignado_enviado", "Consig. Enviado (Ref.)", "Estoque", "integer", ["NONE", "ITEM", "EDITORA", "FILIAL"]),
            "preco_capa": _f("preco_capa", "Preço de Capa", "Preços & Custos", "currency", ["NONE", "ITEM", "EDITORA", "FILIAL"], default_visible=True),
            "custo_medio": _f("custo_medio", "Custo Médio", "Preços & Custos", "currency", ["NONE", "ITEM", "EDITORA", "FILIAL"], default_visible=True),
            "valor_estoque_custo": _f("valor_estoque_custo", "Valor Estoque (Custo)", "Preços & Custos", "currency", ["NONE", "ITEM", "EDITORA", "FILIAL"], default_visible=True),
            "valor_estoque_capa": _f("valor_estoque_capa", "Valor Estoque (Capa)", "Preços & Custos", "currency", ["NONE", "ITEM", "EDITORA", "FILIAL"]),
            "margem_bruta_pct": _f("margem_bruta_pct", "Margem Bruta %", "Preços & Custos", "percent", ["NONE", "ITEM", "EDITORA", "FILIAL"]),
        },
    },

    # 2. VENDAS FATURADAS
    "vendas_faturamento": {
        "id": "vendas_faturamento",
        "label": "Vendas Faturadas",
        "short_label": "Vendas",
        "description": "Vendas por período, filial, produto, editora ou cliente (notas fiscais válidas, excluindo canceladas).",
        "requires_date_range": True,
        "supports_date_range": True,
        "supports_branches": True,
        "default_group_by": "ITEM",
        "default_sort_by": "valor_liquido",
        "default_sort_dir": "DESC",
        "default_filters": [],
        "kpi_labels": [
            ("Registros", "total_rows", "integer", "Notas Fiscais", "total_skus"),
            ("Exemplares Vendidos", "metric_1", "integer", "Desconto Médio %", "metric_2_pct"),
            ("Valor Bruto Vendido", "metric_3", "currency", "No período filtrado", None),
            ("Valor Líquido Vendido", "metric_4", "currency", "Faturamento líquido", None),
        ],
        "group_modes": [
            {"id": "ITEM", "label": "Ranking por Produto (ISBN)", "description": "Consolida unidades e valor vendido por título no período."},
            {"id": "EDITORA", "label": "Vendas por Editora", "description": "Total de exemplares e faturamento líquido por editora."},
            {"id": "CLIENTE", "label": "Vendas por Cliente", "description": "Ranking de clientes por faturamento e volume comprado."},
            {"id": "FILIAL", "label": "Vendas por Filial", "description": "Comparativo de faturamento e volume entre filiais."},
            {"id": "NONE", "label": "Analítico por NF e Item", "description": "Detalhamento completo nota a nota e item a item."},
        ],
        "default_columns_by_group": {
            "NONE": ["data_emissao", "nro_nf", "filial_nome", "cliente_nome", "isbn", "titulo", "editora", "qtd_vendida", "preco_unitario", "valor_liquido"],
            "ITEM": ["isbn", "titulo", "editora", "qtd_vendida", "qtd_nfs", "preco_unitario", "valor_bruto", "valor_liquido", "desconto_pct"],
            "EDITORA": ["editora", "qtd_skus", "qtd_vendida", "qtd_nfs", "valor_bruto", "valor_liquido", "desconto_pct"],
            "CLIENTE": ["cliente_nome", "cliente_documento", "qtd_nfs", "qtd_vendida", "valor_bruto", "valor_liquido", "desconto_pct"],
            "FILIAL": ["filial_nome", "qtd_nfs", "qtd_skus", "qtd_vendida", "valor_bruto", "valor_liquido"],
        },
        "fields": {
            "data_emissao": _f("data_emissao", "Data Emissão", "Nota Fiscal", "date", ["NONE"], filterable=False, default_visible=True),
            "nro_nf": _f("nro_nf", "Nº Nota Fiscal", "Nota Fiscal", "code", ["NONE"], align="right"),
            "cfop": _f("cfop", "CFOP", "Nota Fiscal", "code", ["NONE"], align="center"),
            "filial_nome": _f("filial_nome", "Filial", "Filial", "text", ["NONE", "FILIAL"], filterable=False, default_visible=True),
            "cod_cli": _f("cod_cli", "Cód. Cliente", "Cliente", "code", ["NONE", "CLIENTE"], align="right"),
            "cliente_nome": _f("cliente_nome", "Cliente", "Cliente", "text", ["NONE", "CLIENTE"], default_visible=True),
            "cliente_documento": _f("cliente_documento", "CNPJ / CPF", "Cliente", "code", ["NONE", "CLIENTE"]),
            "isbn": _f("isbn", "ISBN / EAN", "Produto", "code", ["NONE", "ITEM"], default_visible=True),
            "titulo": _f("titulo", "Título do Produto", "Produto", "text", ["NONE", "ITEM"], default_visible=True),
            "editora": _f("editora", "Editora / Selo", "Produto", "text", ["NONE", "ITEM", "EDITORA"], default_visible=True),
            "qtd_nfs": _f("qtd_nfs", "Qtd. NFs", "Métricas", "integer", ["ITEM", "EDITORA", "CLIENTE", "FILIAL"], filterable=False),
            "qtd_skus": _f("qtd_skus", "Qtd. Títulos", "Métricas", "integer", ["EDITORA", "CLIENTE", "FILIAL"], filterable=False),
            "qtd_vendida": _f("qtd_vendida", "Qtd. Vendida", "Métricas", "integer", ["NONE", "ITEM", "EDITORA", "CLIENTE", "FILIAL"], default_visible=True),
            "preco_unitario": _f("preco_unitario", "Preço Médio Líq.", "Métricas", "currency", ["NONE", "ITEM", "EDITORA", "CLIENTE", "FILIAL"]),
            "valor_bruto": _f("valor_bruto", "Valor Bruto", "Métricas", "currency", ["NONE", "ITEM", "EDITORA", "CLIENTE", "FILIAL"]),
            "valor_liquido": _f("valor_liquido", "Valor Líquido", "Métricas", "currency", ["NONE", "ITEM", "EDITORA", "CLIENTE", "FILIAL"], default_visible=True),
            "desconto_pct": _f("desconto_pct", "Desconto Médio %", "Métricas", "percent", ["NONE", "ITEM", "EDITORA", "CLIENTE", "FILIAL"]),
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
        "description": "Títulos em aberto, vencidos ou pagos de clientes por filial — ideal para saber o que cada cliente está devendo.",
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
            {"id": "NONE", "label": "Analítico Título a Título", "description": "Cada lançamento financeiro com NF, vencimento e atraso."},
            {"id": "FILIAL", "label": "Resumo por Filial", "description": "Total a receber e vencido consolidado por filial."},
        ],
        "default_columns_by_group": {
            "NONE": ["filial_nome", "nro_lancamento", "cliente_nome", "cliente_documento", "nro_nf", "status_titulo", "data_vencimento", "dias_atraso", "valor_liquido", "saldo_aberto"],
            "CLIENTE": ["cliente_nome", "cliente_documento", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
            "FILIAL": ["filial_nome", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
        },
        "fields": {
            "filial_nome": _f("filial_nome", "Filial", "Filial", "text", ["NONE", "FILIAL"], filterable=False, default_visible=True),
            "nro_lancamento": _f("nro_lancamento", "Nº Lançamento", "Título", "code", ["NONE"], align="right"),
            "nro_nf": _f("nro_nf", "Nº Nota Fiscal", "Título", "code", ["NONE"], align="right"),
            "cod_pedido": _f("cod_pedido", "Nº Pedido", "Título", "code", ["NONE"], align="right"),
            "cod_cli": _f("cod_cli", "Cód. Cliente", "Cliente", "code", ["NONE", "CLIENTE"], align="right"),
            "cliente_nome": _f("cliente_nome", "Cliente", "Cliente", "text", ["NONE", "CLIENTE"], default_visible=True),
            "cliente_documento": _f("cliente_documento", "CNPJ / CPF", "Cliente", "code", ["NONE", "CLIENTE"]),
            "status_titulo": _f("status_titulo", "Situação (ABERTO/VENCIDO/PAGO)", "Status", "text", ["NONE"], align="center"),
            "data_vencimento": _f("data_vencimento", "Vencimento", "Datas", "date", ["NONE"], filterable=False),
            "data_pagamento": _f("data_pagamento", "Pagamento", "Datas", "date", ["NONE"], filterable=False),
            "dias_atraso": _f("dias_atraso", "Dias Atraso", "Status", "integer", ["NONE"]),
            "qtd_titulos": _f("qtd_titulos", "Qtd. Títulos", "Valores", "integer", ["CLIENTE", "FILIAL"], filterable=False),
            "qtd_vencidos": _f("qtd_vencidos", "Qtd. Vencidos", "Valores", "integer", ["CLIENTE", "FILIAL"], filterable=False),
            "valor_original": _f("valor_original", "Valor Original", "Valores", "currency", ["NONE", "CLIENTE", "FILIAL"]),
            "valor_liquido": _f("valor_liquido", "Valor Líquido", "Valores", "currency", ["NONE", "CLIENTE", "FILIAL"]),
            "valor_pago": _f("valor_pago", "Valor Pago", "Valores", "currency", ["NONE", "CLIENTE", "FILIAL"]),
            "valor_vencido": _f("valor_vencido", "Valor Vencido", "Valores", "currency", ["NONE", "CLIENTE", "FILIAL"]),
            "saldo_aberto": _f("saldo_aberto", "Saldo em Aberto", "Valores", "currency", ["NONE", "CLIENTE", "FILIAL"], default_visible=True),
        },
    },

    # 6. FINANCEIRO — CONTAS A PAGAR (FORNECEDORES)
    "financeiro_pagar": {
        "id": "financeiro_pagar",
        "label": "Contas a Pagar (Fornecedores)",
        "short_label": "A Pagar",
        "description": "Títulos a pagar, vencidos ou pagos a fornecedores por filial — ideal para saber o que precisamos pagar.",
        "requires_date_range": False,
        "supports_date_range": True,
        "supports_branches": True,
        "default_group_by": "FORNECEDOR",
        "default_sort_by": "saldo_aberto",
        "default_sort_dir": "DESC",
        "default_filters": [{"field": "status_titulo", "operator": "eq", "value": "ABERTO"}],
        "kpi_labels": [
            ("Registros / Fornecedores", "total_rows", "integer", "Qtd. Títulos", "total_skus"),
            ("Títulos Vencidos", "metric_1", "integer", "Valor Vencido", "metric_2_money"),
            ("Saldo Total a Pagar", "metric_3", "currency", "Em aberto", None),
            ("Valor Total Pago", "metric_4", "currency", "No escopo filtrado", None),
        ],
        "group_modes": [
            {"id": "FORNECEDOR", "label": "Resumo por Fornecedor (A Pagar)", "description": "Total a pagar, vencido e pago consolidado por fornecedor."},
            {"id": "NONE", "label": "Analítico Título a Título", "description": "Cada lançamento a pagar com duplicata, despesa e vencimento."},
            {"id": "FILIAL", "label": "Resumo por Filial", "description": "Total a pagar e vencido consolidado por filial."},
        ],
        "default_columns_by_group": {
            "NONE": ["filial_nome", "nro_lancamento", "fornecedor_nome", "fornecedor_cnpj", "nro_duplicata", "despesa_nome", "status_titulo", "data_vencimento", "dias_atraso", "saldo_aberto"],
            "FORNECEDOR": ["fornecedor_nome", "fornecedor_cnpj", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
            "FILIAL": ["filial_nome", "qtd_titulos", "qtd_vencidos", "valor_vencido", "saldo_aberto", "valor_pago"],
        },
        "fields": {
            "filial_nome": _f("filial_nome", "Filial", "Filial", "text", ["NONE", "FILIAL"], filterable=False, default_visible=True),
            "nro_lancamento": _f("nro_lancamento", "Nº Lançamento", "Título", "code", ["NONE"], align="right"),
            "nro_duplicata": _f("nro_duplicata", "Duplicata / Doc.", "Título", "code", ["NONE"]),
            "cod_fornecedor": _f("cod_fornecedor", "Cód. Fornecedor", "Fornecedor", "code", ["NONE", "FORNECEDOR"], align="right"),
            "fornecedor_nome": _f("fornecedor_nome", "Fornecedor", "Fornecedor", "text", ["NONE", "FORNECEDOR"], default_visible=True),
            "fornecedor_cnpj": _f("fornecedor_cnpj", "CNPJ / CPF", "Fornecedor", "code", ["NONE", "FORNECEDOR"]),
            "despesa_nome": _f("despesa_nome", "Tipo Despesa", "Classificação", "text", ["NONE"]),
            "observacao": _f("observacao", "Observação", "Título", "text", ["NONE"]),
            "status_titulo": _f("status_titulo", "Situação (ABERTO/VENCIDO/PAGO)", "Status", "text", ["NONE"], align="center"),
            "data_emissao": _f("data_emissao", "Emissão", "Datas", "date", ["NONE"], filterable=False),
            "data_vencimento": _f("data_vencimento", "Vencimento", "Datas", "date", ["NONE"], filterable=False),
            "data_pagamento": _f("data_pagamento", "Pagamento", "Datas", "date", ["NONE"], filterable=False),
            "dias_atraso": _f("dias_atraso", "Dias Atraso", "Status", "integer", ["NONE"]),
            "qtd_titulos": _f("qtd_titulos", "Qtd. Títulos", "Valores", "integer", ["FORNECEDOR", "FILIAL"], filterable=False),
            "qtd_vencidos": _f("qtd_vencidos", "Qtd. Vencidos", "Valores", "integer", ["FORNECEDOR", "FILIAL"], filterable=False),
            "valor_original": _f("valor_original", "Valor Original", "Valores", "currency", ["NONE", "FORNECEDOR", "FILIAL"]),
            "valor_liquido": _f("valor_liquido", "Valor Líquido", "Valores", "currency", ["NONE", "FORNECEDOR", "FILIAL"]),
            "valor_pago": _f("valor_pago", "Valor Pago", "Valores", "currency", ["NONE", "FORNECEDOR", "FILIAL"]),
            "valor_vencido": _f("valor_vencido", "Valor Vencido", "Valores", "currency", ["NONE", "FORNECEDOR", "FILIAL"]),
            "saldo_aberto": _f("saldo_aberto", "Saldo a Pagar", "Valores", "currency", ["NONE", "FORNECEDOR", "FILIAL"], default_visible=True),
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
    {"id": "eq", "label": "Igual a (=)", "types": ["text", "code", "integer", "currency", "percent"]},
    {"id": "neq", "label": "Diferente de (!=)", "types": ["text", "code", "integer", "currency", "percent"]},
    {"id": "gt", "label": "Maior que (>)", "types": ["integer", "currency", "percent"]},
    {"id": "gte", "label": "Maior ou igual (>=)", "types": ["integer", "currency", "percent"]},
    {"id": "lt", "label": "Menor que (<)", "types": ["integer", "currency", "percent"]},
    {"id": "lte", "label": "Menor ou igual (<=)", "types": ["integer", "currency", "percent"]},
]


def get_dataset_meta(dataset_id: str) -> Dict[str, Any]:
    return DATASETS.get(dataset_id) or DATASETS["estoque_produtos"]


def get_system_presets() -> List[Dict[str, Any]]:
    d30_from, d30_to = default_date_range_for_days(30)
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
            "name": "Vendas por Editora (Últimos 30 dias)",
            "description": "Faturamento líquido, exemplares vendidos e desconto médio por editora nos últimos 30 dias.",
            "spec": {
                "dataset_id": "vendas_faturamento",
                "group_by": "EDITORA",
                "branch_ids": [],
                "date_from": d30_from,
                "date_to": d30_to,
                "columns": ["editora", "qtd_skus", "qtd_vendida", "qtd_nfs", "valor_bruto", "valor_liquido", "desconto_pct"],
                "filters": [],
                "sort_by": "valor_liquido",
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
    d_from, d_to = default_date_range_for_days(30) if ds["requires_date_range"] else (None, None)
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
    # 1. Financeiro a pagar (fornecedor / pagar)
    if any(k in txt for k in ("contas a pagar", "a pagar", "precisamos pagar", "temos que pagar", "devemos pagar", "boletos a pagar", "pagar para", "pagar ao fornecedor", "pagar fornecedor")):
        return "financeiro_pagar"
    # 2. Financeiro a receber (cliente devendo / inadimplência / receber)
    if any(k in txt for k in ("contas a receber", "a receber", "esta devendo", "estao devendo", "devendo", "inadimplen", "divida", "saldo devedor", "titulos em aberto", "boletos em aberto", "financeiro do cliente", "receber do cliente")):
        return "financeiro_receber"
    # 3. Vendas
    if any(k in txt for k in ("venda", "vendas", "faturamento", "faturado", "vendidos", "mais vendidos", "ranking de vendas", "notas fiscais de venda")):
        return "vendas_faturamento"
    # 4. Fornecedores
    if any(k in txt for k in ("fornecedor", "fornecedores")):
        return "fornecedores_cadastro"
    # 5. Clientes / CNPJs
    if any(k in txt for k in ("cnpj", "cnpjs", "clientes cadastrados", "cadastro de clientes", "lista de clientes", "cpf", "cadastros de clientes")):
        return "clientes_cnpj"
    # 6. Estoque / Produtos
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

    # Aviso transparente caso o usuário peça contrato de consignação
    if "consignacao" in txt and any(k in txt for k in ("contrato", "acerto", "cliente", "fornecedor")):
        return (
            current_spec,
            answered_steps,
            "Os relatórios de saldo/acerto por Contrato de Consignação ainda estão em fase de homologação direta no banco do Horus para garantir 100% de precisão. Enquanto isso, você já pode montar relatórios de Estoque, Vendas, Fornecedores, Clientes/CNPJs, Contas a Receber e Contas a Pagar.",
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
            raw_ed = re.split(r"\b(?:com|da filial|na filial|filial|onde|que|saldo|preco|custo)\b", m_ed.group(1).strip())[0].strip()
            if raw_ed and raw_ed not in ("s", "todas", "especifica"):
                spec.filters = [f for f in spec.filters if f.field != "editora"]
                spec.filters.append(ReportFilter(field="editora", operator="contains", value=raw_ed.upper()))
                steps.append("publisher_scope")

    elif spec.dataset_id == "vendas_faturamento":
        if any(k in txt for k in ("por editora", "editoras")):
            spec.group_by = "EDITORA"
            spec.columns = list(ds_meta["default_columns_by_group"]["EDITORA"])
            steps.append("grouping")
            notes.append("agrupado por Editora")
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

        m_forn = re.search(r"fornecedor\s+([a-z0-9\s&\-\.]{2,40})", txt)
        if m_forn:
            raw_f = re.split(r"\b(?:esta|estao|precisamos|pagar|na filial|da filial|filial|em aberto|vencido)\b", m_forn.group(1).strip())[0].strip()
            if raw_f and raw_f not in ("es", "todos", "especifico", "x"):
                spec.filters = [f for f in spec.filters if f.field != "fornecedor_nome"]
                spec.filters.append(ReportFilter(field="fornecedor_nome", operator="contains", value=raw_f.upper()))
                steps.append("entity_filter")
                notes.append(f"fornecedor '{raw_f.upper()}'")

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
        if "publisher_scope" not in answered_steps and not any(f.field == "editora" for f in spec.filters) and spec.group_by != "FILIAL":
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
        if "grouping" not in answered_steps:
            return (
                {
                    "step": "grouping",
                    "question": "Como você gostaria de agrupar o relatório de vendas?",
                    "options": [
                        {"id": "grouping:ITEM", "label": "Por Produto (Ranking ISBN)", "step": "grouping", "value": "ITEM"},
                        {"id": "grouping:EDITORA", "label": "Por Editora", "step": "grouping", "value": "EDITORA"},
                        {"id": "grouping:CLIENTE", "label": "Por Cliente", "step": "grouping", "value": "CLIENTE"},
                        {"id": "grouping:FILIAL", "label": "Por Filial", "step": "grouping", "value": "FILIAL"},
                        {"id": "grouping:NONE", "label": "Analítico (Nota a Nota / Item)", "step": "grouping", "value": "NONE"},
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
            return (
                {
                    "step": "grouping",
                    "question": "Prefere ver o total consolidado ou título por título?",
                    "options": [
                        {
                            "id": f"grouping:{'CLIENTE' if is_rec else 'FORNECEDOR'}",
                            "label": "Consolidado por Cliente (quanto cada um deve)" if is_rec else "Consolidado por Fornecedor (quanto pagar)",
                            "badge": "Recomendado",
                            "step": "grouping",
                            "value": "CLIENTE" if is_rec else "FORNECEDOR",
                        },
                        {"id": "grouping:NONE", "label": "Analítico (Título a Título com Vencimento)", "step": "grouping", "value": "NONE"},
                        {"id": "grouping:FILIAL", "label": "Resumo por Filial", "step": "grouping", "value": "FILIAL"},
                    ],
                },
                False,
            )
        entity_field = "cliente_nome" if is_rec else "fornecedor_nome"
        if "entity_filter" not in answered_steps and not any(f.field == entity_field for f in spec.filters) and spec.group_by != "FILIAL":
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

    return None, True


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
            today = _today_brt()
            new_spec.date_from = today.replace(day=1).strftime("%Y-%m-%d")
            new_spec.date_to = today.strftime("%Y-%m-%d")
            ack = f"Período definido: Mês Atual ({_fmt_iso_to_br(new_spec.date_from)} até {_fmt_iso_to_br(new_spec.date_to)})."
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
        "Domínios disponíveis: estoque_produtos, vendas_faturamento, fornecedores_cadastro, clientes_cnpj, financeiro_receber, financeiro_pagar.\n"
        "Regras:\n"
        "1. Escolha o dataset_id mais adequado ao pedido do usuário.\n"
        "2. Use apenas colunas existentes no dataset_id escolhido e compatíveis com group_by.\n"
        "3. branch_ids deve conter IDs inteiros da lista available_branches, ou [] para todas.\n"
        "4. Para financeiro_receber/financeiro_pagar, o campo status_titulo aceita 'ABERTO', 'VENCIDO' ou 'PAGO'.\n"
        "5. Para clientes_cnpj, tipo_pessoa aceita 'PJ' ou 'PF', situacao aceita 'ATIVO' ou 'INATIVO'.\n"
        "6. Se o usuário NÃO especificou filial (havendo >1 filial), NÃO inclua 'branches' em detected_steps.\n"
        "7. Seja objetivo e amigável em assistant_reply (pt-BR, 1 a 2 frases, sem jargões técnicos).\n"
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
