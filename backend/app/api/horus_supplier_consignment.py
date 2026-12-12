"""
backend/app/api/horus_supplier_consignment.py
---------------------------------------------
Módulo dedicado: Horus Direct -> Acertos de Consignação com Fornecedores
Rota Frontend: /horus-direct/consignacao-fornecedores
Feature Flag: cmp_settings.horus_sql_feature_consignacao_fornecedores

Arquitetura Sênior (100% isolada do DBM Olhares e das rotinas padrão B2B):
1. Cálculo SPA fiel à rotina nativa do Horus ERP:
   - SCF  = Saldo Consignado com o Fornecedor no contrato (STA_TIPO_CONTRATO='C', STA_CTR<>'E')
   - SGC  = Somatório Geral de Consignação de Compra (independente de fornecedor ou contrato)
   - SCC  = Somatório Geral de Consignação com Clientes (STA_TIPO_CONTRATO='V')
   - SCE  = Somatório em Eventos/Exposição (STA_TIPO_CONTRATO='E') — somado na proteção do SCC por padrão
   - SDE  = Saldo Disponível em Estoque nos locais e filiais selecionados (TABELA_SALDO_ITENS.SALDO_TOTAL,
            SEM descontar SALDO_RESERVADO_VENDA conforme regra operacional definida)
   - SEP  = Saldo Estoque Próprio = MAX(0, (SDE + SCC_TOTAL) - SGC)
   - SPAG = Sugestão Para Acerto Geral = SGC - SCC_TOTAL - SDE
   - SPA  = Saldo Sugerido para Acerto = MAX(0, MIN(SPAG, SCF))  (nunca negativo, nunca acima de SCF)
   - QV   = Quantidade Vendida no Período (intervalo manual OU automático desde o último acerto de cada fornecedor)

2. Levantamento Massivo Multi-Fornecedor (Alta Performance):
   - Consultas set-based com WITH (NOLOCK), sem loops N+1.
   - Proteção contra dupla alocação quando o mesmo ISBN existe em 2+ fornecedores (SGC > SCF).

3. Geração de Acerto Blindada (Anti-Negativação & Linguagem do Usuário):
   - Revalidação real-time do saldo do contrato no Horus antes de confirmar.
   - Ajuste automático ao teto máximo disponível (MIN(qtd, saldo_real)) sem nunca negativar.
   - Bloqueio de contratos encerrados (STA_CTR='E') ou com conferência já gravada pendente (QTD_GRAV_VENDA > 0).
   - Auditoria completa em horus_supplier_consign_batch (PostgreSQL).
   - Gravação direta no SQL Server do Horus permanece bloqueada em modo SAFE_AUDIT_ONLY
     até a conclusão do snapshot forense Antes/Depois de 1 item na Paisagem Pompeia.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal
import io
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError
from app.models.company_settings import CompanySettings
from app.models.horus_supplier_consignment import HorusSupplierConsignBatch
from app.models.seller_branch import SellerBranch

router = APIRouter(prefix="/horus-supplier-consignment", tags=["horus-supplier-consignment"])
log = logging.getLogger(__name__)

# Modo de gravação no Horus SQL:
# 'DUAL_SAFE_COMMIT' = permite escolher no momento de Gerar Acerto entre:
#   - VALIDATE_ONLY: revalida 100% ao vivo no Horus + auditoria + planilha .xlsx (zero escrita no Horus)
#   - COMMIT_HORUS: grava a conferência atomicamente por contrato em ITENS_CONTRATO com UPDLOCK/ROWLOCK,
#     trava anti-negativação no WHERE, snapshot antes/depois e estorno reversível antes do faturamento.
HORUS_WRITE_MODE = "DUAL_SAFE_COMMIT"

# Glossário oficial das siglas (exibido na UI com tooltips e no Raio-X do Cálculo SPA)
SPA_GLOSSARY = [
    {
        "code": "SCF",
        "label": "Saldo Consignado c/ Fornecedor",
        "short": "Saldo no Contrato",
        "description": "Quantidade atual deste item em aberto no contrato de consignação deste fornecedor (Qtd. Recebida - Qtd. Acertada - Qtd. Devolvida). É o teto máximo permitido para acerto.",
        "formula": "QTD_ATENDIDA - QTD_VENDIDA - QTD_DEVOLVIDA (no contrato)",
    },
    {
        "code": "SGC",
        "label": "Saldo Geral Consignado (Compra)",
        "short": "Total Consig. Fornecedores",
        "description": "Somatório geral de consignação recebida deste item considerando TODOS os fornecedores e contratos ativos (independente de fornecedor ou contrato).",
        "formula": "SUM(SCF) de todos os contratos de compra ativos do item",
    },
    {
        "code": "SCC",
        "label": "Saldo Consignado c/ Clientes",
        "short": "Consig. Clientes",
        "description": "Quantidade deste item que atualmente está enviada em consignação para clientes (não foi vendida ainda, está em poder de clientes).",
        "formula": "SUM(Saldo) dos contratos de venda (STA_TIPO_CONTRATO = 'V') ativos",
    },
    {
        "code": "SCE",
        "label": "Saldo em Eventos / Exposição",
        "short": "Eventos / Exposição",
        "description": "Quantidade deste item enviada para feiras, eventos ou exposições (STA_TIPO_CONTRATO = 'E'). Por padrão protege o cálculo somando ao SCC para evitar acertar livros que estão em eventos.",
        "formula": "SUM(Saldo) dos contratos de eventos (STA_TIPO_CONTRATO = 'E') ativos",
    },
    {
        "code": "SDE",
        "label": "Saldo Disponível em Estoque",
        "short": "Estoque Selecionado",
        "description": "Saldo físico disponível deste item somado nos locais de estoque e filiais selecionados no filtro (sem descontar saldo reservado em pedidos).",
        "formula": "SUM(TABELA_SALDO_ITENS.SALDO_TOTAL) nas filiais/locais filtrados",
    },
    {
        "code": "SEP",
        "label": "Saldo Estoque Próprio",
        "short": "Estoque Próprio",
        "description": "Parcela do estoque que pertence à própria loja (comprada), ou seja, o excedente físico + clientes acima do total consignado com fornecedores.",
        "formula": "MAX(0, (SDE + SCC + SCE) - SGC)",
    },
    {
        "code": "SPAG",
        "label": "Sugestão Para Acerto Geral",
        "short": "Acerto Geral (SGC-SCC-SDE)",
        "description": "Diferença geral entre tudo que está consignado de fornecedores e o que ainda existe fisicamente no estoque ou com clientes/eventos.",
        "formula": "SGC - (SCC + SCE) - SDE",
    },
    {
        "code": "SPA",
        "label": "Saldo Sugerido para Acerto",
        "short": "Sugestão de Acerto",
        "description": "Quantidade segura sugerida para acertar neste fornecedor. Nunca é negativa e nunca ultrapassa o saldo consignado do contrato (SCF).",
        "formula": "Se SPAG <= 0 então 0; se SPAG > SCF então SCF; senão SPAG",
    },
    {
        "code": "QV",
        "label": "Quantidade Vendida no Período",
        "short": "Vendas no Período",
        "description": "Quantidade vendida deste item no período selecionado ou automaticamente desde a data do último acerto realizado com este fornecedor.",
        "formula": "SUM(NF_ITENS.QTD_ITENS) em notas de venda (SVENDA) não canceladas",
    },
]


# ── Helpers de Autenticação, Permissão e Erros Amigáveis ──────────────────────

def _resolve_company_id(current_user: Any, company_id: Optional[int] = None) -> Tuple[int, bool]:
    is_master = False
    if hasattr(current_user, "type"):
        u_type = current_user.type
        t_str = u_type.value if hasattr(u_type, "value") else str(u_type or "")
        is_master = t_str.upper() == "MASTER"
    elif isinstance(current_user, dict):
        is_master = str(current_user.get("type") or "").upper() == "MASTER"

    user_cid = (
        getattr(current_user, "company_id", None)
        if not isinstance(current_user, dict)
        else current_user.get("company_id")
    )
    if is_master and company_id:
        return int(company_id), True
    if user_cid:
        return int(user_cid), is_master
    if company_id:
        return int(company_id), is_master
    raise HTTPException(status_code=400, detail="Não foi possível identificar a empresa para esta consulta.")


def _get_user_meta(current_user: Any) -> Tuple[Optional[int], str]:
    if isinstance(current_user, dict):
        return current_user.get("id"), str(current_user.get("name") or current_user.get("email") or "Usuário")
    return getattr(current_user, "id", None), str(getattr(current_user, "name", None) or getattr(current_user, "email", None) or "Usuário")


def _assert_feature_access(db: Session, company_id: int, is_master: bool) -> CompanySettings:
    settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    if not settings:
        raise HTTPException(status_code=404, detail="Configurações da empresa não encontradas.")
    if not settings.horus_sql_enabled:
        raise HTTPException(
            status_code=400,
            detail="A conexão direta com o banco do Horus (Horus Direct) não está ativa para esta empresa.",
        )
    if not is_master and not getattr(settings, "horus_sql_feature_consignacao_fornecedores", False):
        raise HTTPException(
            status_code=403,
            detail="O módulo Acertos de Consignação com Fornecedores não está habilitado para esta empresa.",
        )
    return settings


def _friendly_horus_error(exc: Exception, context: str = "consultar o Horus") -> str:
    """Converte erros técnicos de SQL/rede/Horus em mensagens claras em linguagem do usuário."""
    raw = str(exc or "").strip()
    low = raw.lower()

    if isinstance(exc, HorusSQLConfigError):
        return (
            "A conexão com o banco do Horus ainda não foi configurada corretamente para esta empresa. "
            "Verifique os dados de acesso em Configurações > Horus Direct."
        )
    if "timed out" in low or "timeout" in low or "readtimeout" in low:
        return (
            f"O servidor do Horus demorou além do esperado para responder ao {context}. "
            "Tente filtrar uma filial específica ou um fornecedor e tente novamente em alguns instantes."
        )
    if "login failed" in low or "falha de logon" in low:
        return (
            "Não foi possível autenticar no banco de dados do Horus (usuário ou senha inválidos). "
            "Solicite ao administrador a revisão das credenciais do Horus Direct."
        )
    if "connection refused" in low or "adaptive server" in low or "cannot connect" in low or "operation not permitted" in low or "network" in low:
        return (
            "Não foi possível conectar ao servidor do Horus neste momento. "
            "Verifique se o servidor da loja/ERP está online e acessível pela rede."
        )
    if "contrato bloqueado" in low:
        return "Este contrato está bloqueado no Horus e não permite conferência ou acerto no momento."
    if "invalid object name" in low or "nome de objeto inválido" in low:
        return (
            "Uma das tabelas esperadas de consignação não foi encontrada na base conectada do Horus. "
            "Verifique se o banco configurado corresponde à versão oficial do Horus ERP."
        )
    if "deadlock" in low:
        return "O Horus estava processando outra movimentação neste mesmo contrato. Aguarde alguns segundos e tente novamente."

    return f"Não foi possível {context} no Horus neste momento. Tente novamente ou acione o suporte técnico."


def _parse_int(val: Any, default: int = 0) -> int:
    if val is None:
        return default
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, int):
        return val
    try:
        return int(round(float(val)))
    except Exception:
        s = str(val).strip()
        if s.lstrip("-").isdigit():
            return int(s)
        return default


def _parse_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    try:
        return float(val)
    except Exception:
        try:
            return float(str(val).replace(",", "."))
        except Exception:
            return default


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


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


def _load_configured_branches(db: Session, company_id: int, current_user: Any = None) -> List[Dict[str, Any]]:
    from app.core.user_scope import filter_branches_for_user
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
        branches.append({
            "id": b.id,
            "nome": (b.nome or f"Filial {fil}").strip(),
            "cnpj": b.cnpj or "",
            "cod_empresa": emp,
            "cod_filial": fil,
            "configured_locais": locais,
        })

    if not branches and not had_company_rows:
        settings = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
        emp = 1
        fil = 1
        locais = []
        if settings:
            for cand_e in (settings.horus_company, settings.horus_sql_cod_empresa):
                if cand_e and str(cand_e).strip().isdigit():
                    emp = int(str(cand_e).strip())
                    break
            for cand_f in (settings.horus_branch, settings.horus_sql_cod_filial):
                if cand_f and str(cand_f).strip().isdigit():
                    fil = int(str(cand_f).strip())
                    break
            if settings.horus_stock_local and str(settings.horus_stock_local).strip().isdigit():
                locais.append(int(str(settings.horus_stock_local).strip()))
        branches.append({
            "id": 0,
            "nome": f"Filial Principal ({emp}/{fil})",
            "cnpj": "",
            "cod_empresa": emp,
            "cod_filial": fil,
            "configured_locais": locais,
        })
    return branches


def _chunked(items: List[int], size: int = 800):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _format_pair_where(pairs: List[Tuple[int, int]], alias: str = "") -> str:
    prefix = f"{alias}." if alias else ""
    uniq = sorted({(int(e), int(f)) for e, f in pairs})
    if not uniq:
        return "1=0"
    parts = [f"({prefix}COD_EMPRESA = {e} AND {prefix}COD_FILIAL = {f})" for e, f in uniq]
    return "(" + " OR ".join(parts) + ")"


# ── Schemas de Requisição ─────────────────────────────────────────────────────

class StockScopeFilter(BaseModel):
    cod_empresa: int
    cod_filial: int
    cod_locais: List[int] = Field(default_factory=list)  # vazio = todos os locais ativos (vendáveis) da filial


class MassiveSurveyRequest(BaseModel):
    company_id: Optional[int] = None
    # Filial(is) onde estão os contratos de fornecedor a levantar
    contract_branches: List[Tuple[int, int]] = Field(default_factory=list)
    # Filiais e locais selecionados para compor o SDE (Saldo Disponível em Estoque)
    stock_scopes: List[StockScopeFilter] = Field(default_factory=list)
    # Se True, inclui apenas locais vendáveis (STA_ARMAZENAGEM='V') quando cod_locais está vazio;
    # se False, inclui todos os locais ativos da filial quando cod_locais está vazio.
    only_vendavel_when_all_locals: bool = True
    # Incluir Eventos/Exposição ('E') na dedução de proteção do SCC (padrão seguro: True)
    include_events_in_scc: bool = True
    # Período das vendas (QV): 'LAST_SETTLEMENT' | 'DAYS' | 'CUSTOM'
    sales_period_mode: str = "LAST_SETTLEMENT"
    days: int = 30
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    # Filtros opcionais de busca (iguais ao Horus PRelAcertoConsgCompra)
    cod_fornecedor: Optional[int] = None
    # Lista opcional de códigos de fornecedores para levantamento massivo em lotes (evita timeout e trava)
    cod_fornecedores: Optional[List[int]] = None
    cod_editora: Optional[int] = None
    cod_ctr: Optional[int] = None
    status_filter: str = "B"  # 'B' (EM BALANÇO — padrão) | 'A' (ABERTO) | 'AB' (ATIVOS A+B)
    omit_completed_items: bool = True  # Omitir itens com acertos concluídos (SCF = 0)
    include_qv: bool = True  # Calcular QV (vendas no período); pode ser desligado no massivo turbo para 5x mais velocidade
    search: Optional[str] = None
    only_with_spa: bool = True
    # Estratégia para itens compartilhados em 2+ fornecedores (SGC > SCF):
    # 'FIFO_OLDEST_CONTRACT' (aloca SPAG sem duplicar, do contrato mais antigo ao mais novo)
    # 'FLAG_MANUAL_REVIEW' (exibe SPA teórico do contrato com alerta visual de revisão)
    multi_supplier_strategy: str = "FIFO_OLDEST_CONTRACT"


class FilterOptionsRequest(BaseModel):
    company_id: Optional[int] = None
    contract_branches: List[Tuple[int, int]] = Field(default_factory=list)
    status_filter: str = "B"  # Padrão: somente fornecedores com contratos EM BALANÇO ('B') com saldo em aberto


class SupplierItemsRequest(MassiveSurveyRequest):
    cod_empresa: int
    cod_filial: int
    cod_fornecedor: int
    cod_ctr: Optional[int] = None
    only_with_spa: bool = False


class ItemXRayRequest(BaseModel):
    company_id: Optional[int] = None
    cod_empresa: int
    cod_filial: int
    cod_item: int
    cod_ctr: Optional[int] = None
    stock_scopes: List[StockScopeFilter] = Field(default_factory=list)
    only_vendavel_when_all_locals: bool = True
    include_events_in_scc: bool = True


class SettlementItemInput(BaseModel):
    cod_empresa: int
    cod_filial: int
    cod_ctr: int
    cod_fornecedor: int
    nom_fornecedor: Optional[str] = None
    cod_item: int
    isbn: Optional[str] = None
    nom_item: Optional[str] = None
    qtd_acertar: int
    vlr_liquido: float = 0.0
    # Snapshot do levantamento para auditoria
    scf: int = 0
    sgc: int = 0
    scc_clientes: int = 0
    sce_eventos: int = 0
    sde: int = 0
    sep: int = 0
    spag: int = 0
    spa: int = 0
    qv: int = 0


class GenerateSettlementRequest(BaseModel):
    company_id: Optional[int] = None
    mode: str = "SINGLE_SUPPLIER"  # SINGLE_SUPPLIER | BULK_SUPPLIERS
    # VALIDATE_ONLY = revalida em tempo real + salva lote auditado + gera planilha .xlsx (não grava no Horus)
    # COMMIT_HORUS  = grava conferência de acerto em ITENS_CONTRATO com transação atômica + UPDLOCK + trava anti-negativação
    execution_mode: str = "VALIDATE_ONLY"
    filters_snapshot: Dict[str, Any] = Field(default_factory=dict)
    items: List[SettlementItemInput] = Field(default_factory=list)
    # Se True, itens que excederem o saldo real no contrato são ajustados automaticamente
    # para o máximo disponível (nunca negativando); se False, retorna divergência para confirmação.
    auto_cap_to_max_balance: bool = True


class ExportSurveyExcelRequest(MassiveSurveyRequest):
    cod_empresa: Optional[int] = None
    cod_filial: Optional[int] = None
    cod_ctr: Optional[int] = None
    export_scope: str = "MASSIVE"  # MASSIVE | SUPPLIER_DETAIL


class MonthlyHistoryRequest(BaseModel):
    company_id: Optional[int] = None
    contract_branches: List[Tuple[int, int]] = Field(default_factory=list)
    cod_fornecedores: Optional[List[int]] = None
    cod_ctr: Optional[int] = None
    months: int = 6  # 3 | 6 | 12 | 24 (ignorado se date_from/date_to forem enviados)
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    payment_status_filter: Optional[str] = None  # ALL | PAGO | PARCIAL | ABERTO | VENCIDO | NAO_PAGO | SEM_TITULO


# ── Motor Core de Levantamento & Cálculo SPA ──────────────────────────────────

def _fetch_horus_locals_by_branch(
    sql_client: HorusSQLClient,
    pairs: List[Tuple[int, int]],
) -> Dict[Tuple[int, int], List[Dict[str, Any]]]:
    """Busca todos os locais de estoque ativos no Horus (LOCAL_ESTOQUE_GERAL) por (Empresa, Filial)."""
    where_pairs = _format_pair_where(pairs)
    rows = sql_client.query(
        f"""
        SELECT
            COD_EMPRESA,
            COD_FILIAL,
            COD_LOCAL,
            CAST(RTRIM(LTRIM(ISNULL(NOM_LOCAL, ''))) AS NVARCHAR(120)) AS NOM_LOCAL,
            RTRIM(LTRIM(ISNULL(STA_ARMAZENAGEM, 'V'))) AS STA_ARMAZENAGEM,
            RTRIM(LTRIM(ISNULL(STA_ATIVO, 'S'))) AS STA_ATIVO,
            RTRIM(LTRIM(ISNULL(TIP_LOCAL, ''))) AS TIP_LOCAL
        FROM LOCAL_ESTOQUE_GERAL WITH (NOLOCK)
        WHERE {where_pairs}
          AND ISNULL(STA_ATIVO, 'S') = 'S'
        ORDER BY COD_EMPRESA, COD_FILIAL, COD_LOCAL
        """,
        max_rows=500,
    )
    out: Dict[Tuple[int, int], List[Dict[str, Any]]] = {}
    for r in rows:
        key = (_parse_int(r.get("COD_EMPRESA")), _parse_int(r.get("COD_FILIAL")))
        sta_arm = _clean_str(r.get("STA_ARMAZENAGEM")).upper() or "V"
        out.setdefault(key, []).append({
            "cod_local": _parse_int(r.get("COD_LOCAL")),
            "nom_local": _clean_str(r.get("NOM_LOCAL")) or f"Local {r.get('COD_LOCAL')}",
            "sta_armazenagem": sta_arm,
            "is_vendavel": sta_arm == "V",
            "tipo_label": "Vendável" if sta_arm == "V" else "Armazenagem / Avaria",
        })
    return out


def _resolve_effective_scopes(
    db: Session,
    company_id: int,
    contract_branches: List[Tuple[int, int]],
    stock_scopes: List[StockScopeFilter],
) -> Tuple[List[Tuple[int, int]], List[StockScopeFilter]]:
    configured = _load_configured_branches(db, company_id)
    if not contract_branches:
        first = configured[0]
        eff_contract_pairs = [(first["cod_empresa"], first["cod_filial"])]
    else:
        eff_contract_pairs = sorted({(int(e), int(f)) for e, f in contract_branches})

    if not stock_scopes:
        # Padrão: usa as próprias filiais de contrato (com seus locais configurados ou todos vendáveis)
        cfg_map = {(b["cod_empresa"], b["cod_filial"]): b["configured_locais"] for b in configured}
        eff_scopes = [
            StockScopeFilter(
                cod_empresa=e,
                cod_filial=f,
                cod_locais=cfg_map.get((e, f), []),
            )
            for e, f in eff_contract_pairs
        ]
    else:
        eff_scopes = stock_scopes

    return eff_contract_pairs, eff_scopes


def _run_spa_engine(
    sql_client: HorusSQLClient,
    contract_pairs: List[Tuple[int, int]],
    stock_scopes: List[StockScopeFilter],
    only_vendavel_when_all_locals: bool = True,
    include_events_in_scc: bool = True,
    sales_period_mode: str = "LAST_SETTLEMENT",
    days: int = 30,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    cod_fornecedor_filter: Optional[int] = None,
    cod_fornecedores_filter: Optional[List[int]] = None,
    cod_editora_filter: Optional[int] = None,
    cod_ctr_filter: Optional[int] = None,
    status_filter: str = "B",
    omit_completed_items: bool = True,
    include_qv: bool = True,
    multi_supplier_strategy: str = "FIFO_OLDEST_CONTRACT",
    include_location_breakdown: bool = False,
) -> Dict[str, Any]:
    """
    Motor central de levantamento SPA (usado tanto na Visão Massiva quanto na Grade Analítica do Fornecedor).
    100% SOMENTE LEITURA com WITH (NOLOCK).
    """
    where_contract_pairs = _format_pair_where(contract_pairs, "C")
    stock_pairs = sorted({(int(s.cod_empresa), int(s.cod_filial)) for s in stock_scopes})
    if not stock_pairs:
        stock_pairs = list(contract_pairs)
    all_scope_pairs = sorted(set(contract_pairs) | set(stock_pairs))

    # ── 1. Carregar todos os itens de contratos de fornecedor ativos (STA_TIPO_CONTRATO='C') ──
    extra_filters = []
    q_params: List[Any] = []
    if cod_fornecedor_filter:
        extra_filters.append("C.COD_FORNECEDOR = %s")
        q_params.append(int(cod_fornecedor_filter))
    elif cod_fornecedores_filter:
        clean_forns = sorted({int(x) for x in cod_fornecedores_filter if int(x) > 0})
        if clean_forns:
            extra_filters.append(f"C.COD_FORNECEDOR IN ({', '.join(str(x) for x in clean_forns)})")
    if cod_editora_filter:
        extra_filters.append("IE.COD_EDITORA = %s")
        q_params.append(int(cod_editora_filter))
    if cod_ctr_filter:
        extra_filters.append("C.COD_CTR = %s")
        q_params.append(int(cod_ctr_filter))

    st_up = (status_filter or "B").strip().upper()
    if st_up == "B":
        status_sql = "RTRIM(LTRIM(ISNULL(C.STA_CTR, ''))) = 'B'"
    elif st_up == "A":
        status_sql = "RTRIM(LTRIM(ISNULL(C.STA_CTR, ''))) = 'A'"
    else:
        status_sql = "RTRIM(LTRIM(ISNULL(C.STA_CTR, ''))) <> 'E'"

    omit_sql = (
        """
          AND (
              (ISNULL(I.QTD_ATENDIDA, 0) - ISNULL(I.QTD_VENDIDA, 0) - ISNULL(I.QTD_DEVOLVIDA, 0)) > 0
              OR ISNULL(I.QTD_GRAV_VENDA, 0) > 0
              OR ISNULL(I.QTD_VENDIDA, 0) <> ISNULL(I.qtd_faturada, 0)
          )
        """
        if omit_completed_items
        else ""
    )
    extra_sql = (" AND " + " AND ".join(extra_filters)) if extra_filters else ""

    contract_rows = sql_client.query(
        f"""
        SELECT
            C.COD_EMPRESA,
            C.COD_FILIAL,
            C.COD_CTR,
            RTRIM(LTRIM(ISNULL(C.STA_CTR, 'B'))) AS STA_CTR,
            C.DAT_CTR,
            C.COD_FORNECEDOR,
            C.COD_GRP_FORNECEDOR,
            CAST(RTRIM(LTRIM(ISNULL(F.NOM_FORNECEDOR, F.NOM_FANTASIA))) AS NVARCHAR(250)) AS NOM_FORNECEDOR,
            CAST(RTRIM(LTRIM(ISNULL(NULLIF(F.CNPF_CNPJ, ''), ISNULL(F.CPF, '')))) AS NVARCHAR(40)) AS CNPJ_FORNECEDOR,
            I.COD_ITEM,
            CAST(RTRIM(LTRIM(ISNULL(IE.COD_BARRA_ITEM, ISNULL(IE.COD_ISBN_ITEM, '')))) AS NVARCHAR(60)) AS ISBN,
            CAST(RTRIM(LTRIM(ISNULL(IE.NOM_ITEM, ''))) AS NVARCHAR(350)) AS NOM_ITEM,
            ISNULL(IE.COD_EDITORA, 0) AS COD_EDITORA,
            CAST(RTRIM(LTRIM(ISNULL(ED.NOM_FANTASIA, ISNULL(ED.NOM_EDITORA, '')))) AS NVARCHAR(200)) AS NOM_EDITORA,
            CAST(RTRIM(LTRIM(ISNULL(GN.NOM_GENERO, ''))) AS NVARCHAR(150)) AS NOM_GENERO,
            ISNULL(I.QTD_ATENDIDA, 0) AS QTD_ATENDIDA,
            ISNULL(I.QTD_VENDIDA, 0) AS QTD_VENDIDA,
            ISNULL(I.qtd_faturada, 0) AS QTD_FATURADA,
            ISNULL(I.QTD_DEVOLVIDA, 0) AS QTD_DEVOLVIDA,
            ISNULL(I.QTD_DEV_FAT, 0) AS QTD_DEV_FAT,
            ISNULL(I.QTD_GRAV_VENDA, 0) AS QTD_GRAV_VENDA,
            RTRIM(LTRIM(ISNULL(I.STA_CONFERENCIA, 'N'))) AS STA_CONFERENCIA,
            ISNULL(I.VLR_PRECO, 0) AS VLR_PRECO,
            ISNULL(I.VLR_DESCONTO, 0) AS VLR_DESCONTO,
            ISNULL(I.VLR_LIQUIDO, 0) AS VLR_LIQUIDO,
            (ISNULL(I.QTD_ATENDIDA, 0) - ISNULL(I.QTD_VENDIDA, 0) - ISNULL(I.QTD_DEVOLVIDA, 0)) AS SALDO_CTR
        FROM CONTRATO C WITH (NOLOCK)
        INNER JOIN ITENS_CONTRATO I WITH (NOLOCK)
            ON I.COD_EMPRESA = C.COD_EMPRESA
           AND I.COD_FILIAL = C.COD_FILIAL
           AND I.COD_CTR = C.COD_CTR
        LEFT JOIN FORNECEDORES_GERAL F WITH (NOLOCK)
            ON F.COD_EMPRESA = C.COD_EMPRESA
           AND F.COD_FILIAL = C.COD_FILIAL
           AND F.COD_FORNECEDOR = C.COD_FORNECEDOR
           AND (C.COD_GRP_FORNECEDOR IS NULL OR F.COD_GRP_FORNECEDOR = C.COD_GRP_FORNECEDOR)
        LEFT JOIN ITENS_ESTOQUE_GERAL IE WITH (NOLOCK)
            ON IE.COD_ITEM = I.COD_ITEM
        LEFT JOIN EDITORA ED WITH (NOLOCK)
            ON ED.COD_EDITORA = IE.COD_EDITORA
        LEFT JOIN TABELA_GENERO GN WITH (NOLOCK)
            ON GN.COD_GENERO = IE.COD_GENERO
        WHERE {where_contract_pairs}
          AND C.STA_TIPO_CONTRATO = 'C'
          AND {status_sql}
          {omit_sql}
          {extra_sql}
        ORDER BY C.DAT_CTR ASC, C.COD_CTR ASC, I.COD_ITEM ASC
        """,
        tuple(q_params) if q_params else None,
        max_rows=50000,
    )

    if not contract_rows:
        return {
            "items": [],
            "suppliers": [],
            "last_settlement_by_supplier": {},
            "summary": {
                "total_suppliers": 0,
                "suppliers_with_spa": 0,
                "total_items": 0,
                "items_with_spa": 0,
                "total_scf": 0,
                "total_spa": 0,
                "total_value_spa": 0.0,
                "multi_supplier_items_count": 0,
                "pending_conference_items_count": 0,
            },
        }

    # Deduplicar por segurança (caso FORNECEDORES_GERAL tenha múltiplas linhas sem COD_GRP_FORNECEDOR)
    seen_ckey = set()
    clean_contract_rows: List[Dict[str, Any]] = []
    for r in contract_rows:
        ckey = (
            _parse_int(r.get("COD_EMPRESA")),
            _parse_int(r.get("COD_FILIAL")),
            _parse_int(r.get("COD_CTR")),
            _parse_int(r.get("COD_ITEM")),
        )
        if ckey in seen_ckey:
            continue
        seen_ckey.add(ckey)
        clean_contract_rows.append(r)

    item_ids = sorted({_parse_int(r.get("COD_ITEM")) for r in clean_contract_rows if _parse_int(r.get("COD_ITEM")) > 0})
    supplier_keys = sorted({
        (_parse_int(r.get("COD_EMPRESA")), _parse_int(r.get("COD_FILIAL")), _parse_int(r.get("COD_FORNECEDOR")))
        for r in clean_contract_rows
        if _parse_int(r.get("COD_FORNECEDOR")) > 0
    })

    # ── 2. SGC (todos fornecedores 'C'), SCC (clientes 'V') e SCE (eventos 'E') no escopo de filiais ──
    where_all_pairs_c = _format_pair_where(all_scope_pairs, "C")
    sgc_map: Dict[int, int] = {}
    scc_map: Dict[int, int] = {}
    sce_map: Dict[int, int] = {}

    for chunk in _chunked(item_ids, 800):
        in_sql = ", ".join(str(x) for x in chunk)
        c_rows = sql_client.query(
            f"""
            SELECT
                I.COD_ITEM,
                C.STA_TIPO_CONTRATO,
                SUM(
                    CASE
                        WHEN (ISNULL(I.QTD_ATENDIDA, 0) - ISNULL(I.QTD_VENDIDA, 0) - ISNULL(I.QTD_DEVOLVIDA, 0)) > 0
                        THEN (ISNULL(I.QTD_ATENDIDA, 0) - ISNULL(I.QTD_VENDIDA, 0) - ISNULL(I.QTD_DEVOLVIDA, 0))
                        ELSE 0
                    END
                ) AS SALDO_TIPO
            FROM CONTRATO C WITH (NOLOCK)
            INNER JOIN ITENS_CONTRATO I WITH (NOLOCK)
                ON I.COD_EMPRESA = C.COD_EMPRESA
               AND I.COD_FILIAL = C.COD_FILIAL
               AND I.COD_CTR = C.COD_CTR
            WHERE {where_all_pairs_c}
              AND ISNULL(C.STA_CTR, '') <> 'E'
              AND C.STA_TIPO_CONTRATO IN ('C', 'V', 'E')
              AND I.COD_ITEM IN ({in_sql})
            GROUP BY I.COD_ITEM, C.STA_TIPO_CONTRATO
            """,
            max_rows=5000,
        )
        for cr in c_rows:
            cid = _parse_int(cr.get("COD_ITEM"))
            tipo = _clean_str(cr.get("STA_TIPO_CONTRATO")).upper()
            val = max(0, _parse_int(cr.get("SALDO_TIPO")))
            if tipo == "C":
                sgc_map[cid] = sgc_map.get(cid, 0) + val
            elif tipo == "V":
                scc_map[cid] = scc_map.get(cid, 0) + val
            elif tipo == "E":
                sce_map[cid] = sce_map.get(cid, 0) + val

    # ── 3. SDE (Saldo Disponível em Estoque nos locais e filiais filtrados — SEM descontar reservado!) ──
    scope_conds = []
    for sc in stock_scopes:
        emp = int(sc.cod_empresa)
        fil = int(sc.cod_filial)
        locais = [int(x) for x in (sc.cod_locais or []) if int(x) > 0]
        if locais:
            loc_in = ", ".join(str(x) for x in sorted(set(locais)))
            scope_conds.append(f"(T.COD_EMPRESA = {emp} AND T.COD_FILIAL = {fil} AND T.COD_LOCAL IN ({loc_in}))")
        else:
            if only_vendavel_when_all_locals:
                scope_conds.append(
                    f"(T.COD_EMPRESA = {emp} AND T.COD_FILIAL = {fil} AND ISNULL(L.STA_ATIVO, 'S') = 'S' AND ISNULL(L.STA_ARMAZENAGEM, 'V') = 'V')"
                )
            else:
                scope_conds.append(
                    f"(T.COD_EMPRESA = {emp} AND T.COD_FILIAL = {fil} AND ISNULL(L.STA_ATIVO, 'S') = 'S')"
                )
    where_stock_scopes = "(" + " OR ".join(scope_conds) + ")" if scope_conds else "1=0"

    sde_map: Dict[int, int] = {}
    sde_breakdown_map: Dict[int, List[Dict[str, Any]]] = {}

    for chunk in _chunked(item_ids, 800):
        in_sql = ", ".join(str(x) for x in chunk)
        if include_location_breakdown:
            st_rows = sql_client.query(
                f"""
                SELECT
                    T.COD_ITEM,
                    T.COD_EMPRESA,
                    T.COD_FILIAL,
                    T.COD_LOCAL,
                    CAST(RTRIM(LTRIM(ISNULL(L.NOM_LOCAL, ''))) AS NVARCHAR(100)) AS NOM_LOCAL,
                    RTRIM(LTRIM(ISNULL(L.STA_ARMAZENAGEM, 'V'))) AS STA_ARMAZENAGEM,
                    SUM(ISNULL(T.SALDO_TOTAL, 0)) AS SALDO_LOCAL
                FROM TABELA_SALDO_ITENS T WITH (NOLOCK)
                LEFT JOIN LOCAL_ESTOQUE_GERAL L WITH (NOLOCK)
                    ON L.COD_EMPRESA = T.COD_EMPRESA
                   AND L.COD_FILIAL = T.COD_FILIAL
                   AND L.COD_LOCAL = T.COD_LOCAL
                WHERE {where_stock_scopes}
                  AND T.COD_ITEM IN ({in_sql})
                GROUP BY T.COD_ITEM, T.COD_EMPRESA, T.COD_FILIAL, T.COD_LOCAL, L.NOM_LOCAL, L.STA_ARMAZENAGEM
                """,
                max_rows=20000,
            )
            for sr in st_rows:
                cid = _parse_int(sr.get("COD_ITEM"))
                sal = _parse_int(sr.get("SALDO_LOCAL"))
                sde_map[cid] = sde_map.get(cid, 0) + sal
                if sal != 0:
                    sde_breakdown_map.setdefault(cid, []).append({
                        "cod_empresa": _parse_int(sr.get("COD_EMPRESA")),
                        "cod_filial": _parse_int(sr.get("COD_FILIAL")),
                        "cod_local": _parse_int(sr.get("COD_LOCAL")),
                        "nom_local": _clean_str(sr.get("NOM_LOCAL")) or f"Local {sr.get('COD_LOCAL')}",
                        "sta_armazenagem": _clean_str(sr.get("STA_ARMAZENAGEM")) or "V",
                        "saldo": sal,
                    })
        else:
            st_rows = sql_client.query(
                f"""
                SELECT
                    T.COD_ITEM,
                    SUM(ISNULL(T.SALDO_TOTAL, 0)) AS SALDO_TOTAL
                FROM TABELA_SALDO_ITENS T WITH (NOLOCK)
                LEFT JOIN LOCAL_ESTOQUE_GERAL L WITH (NOLOCK)
                    ON L.COD_EMPRESA = T.COD_EMPRESA
                   AND L.COD_FILIAL = T.COD_FILIAL
                   AND L.COD_LOCAL = T.COD_LOCAL
                WHERE {where_stock_scopes}
                  AND T.COD_ITEM IN ({in_sql})
                GROUP BY T.COD_ITEM
                """,
                max_rows=5000,
            )
            for sr in st_rows:
                cid = _parse_int(sr.get("COD_ITEM"))
                sde_map[cid] = sde_map.get(cid, 0) + _parse_int(sr.get("SALDO_TOTAL"))

    # ── 4. Data do Último Acerto por Fornecedor (NF_ENTRADA ECOMPRA de acerto ou PEDIDOS_COMPRA COMPRA_CONSIG IN ('P','F')) ──
    last_settlement_map: Dict[Tuple[int, int, int], Optional[date]] = {}
    if supplier_keys:
        forn_ids = sorted({k[2] for k in supplier_keys})
        forn_in = ", ".join(str(x) for x in forn_ids)
        where_n_pairs = _format_pair_where(contract_pairs, "N")
        try:
            nf_last_rows = sql_client.query(
                f"""
                SELECT
                    N.COD_EMPRESA,
                    N.COD_FILIAL,
                    N.COD_FORNECEDOR,
                    MAX(COALESCE(N.DAT_RECEPCAO_NF, N.DAT_EMISSAO_NF)) AS LAST_DT
                FROM NF_ENTRADA N WITH (NOLOCK)
                INNER JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
                    ON PF.COD_EMPRESA = N.COD_EMPRESA
                   AND PF.COD_FILIAL = N.COD_FILIAL
                   AND PF.COD_PARAM_FISCAL = N.COD_PARAM_FISCAL
                LEFT JOIN TPO_MOVIMENTACAO TM WITH (NOLOCK)
                    ON TM.COD_MOVTO = PF.COD_MOVTO
                WHERE {where_n_pairs}
                  AND N.COD_FORNECEDOR IN ({forn_in})
                  AND ISNULL(N.SIT_NF, '') = 'FE'
                  AND RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'ECOMPRA'
                  AND (ISNULL(N.COD_CTR, 0) > 0 OR ISNULL(TM.MOV_ESTOQUE, 'S') = 'N')
                GROUP BY N.COD_EMPRESA, N.COD_FILIAL, N.COD_FORNECEDOR
                """,
                max_rows=5000,
            )
            for lr in nf_last_rows:
                key = (_parse_int(lr.get("COD_EMPRESA")), _parse_int(lr.get("COD_FILIAL")), _parse_int(lr.get("COD_FORNECEDOR")))
                dt = lr.get("LAST_DT")
                if isinstance(dt, datetime):
                    last_settlement_map[key] = dt.date()
                elif isinstance(dt, date):
                    last_settlement_map[key] = dt
        except Exception as e_last:
            log.warning("[HorusSupplierConsign] Aviso ao buscar ultimo acerto em NF_ENTRADA: %s", e_last)

        where_p_pairs = _format_pair_where(contract_pairs, "P")
        try:
            pc_last_rows = sql_client.query(
                f"""
                SELECT
                    P.COD_EMPRESA,
                    P.COD_FILIAL,
                    P.COD_FORNECEDOR,
                    MAX(P.DAT_PEDIDO) AS LAST_DT
                FROM PEDIDOS_COMPRA P WITH (NOLOCK)
                WHERE {where_p_pairs}
                  AND P.COD_FORNECEDOR IN ({forn_in})
                  AND P.COMPRA_CONSIG IN ('P', 'F')
                  AND ISNULL(P.STATUS_PEDIDO_COMPRA, '') <> 'CA'
                GROUP BY P.COD_EMPRESA, P.COD_FILIAL, P.COD_FORNECEDOR
                """,
                max_rows=5000,
            )
            for lr in pc_last_rows:
                key = (_parse_int(lr.get("COD_EMPRESA")), _parse_int(lr.get("COD_FILIAL")), _parse_int(lr.get("COD_FORNECEDOR")))
                dt = lr.get("LAST_DT")
                dt_d = dt.date() if isinstance(dt, datetime) else (dt if isinstance(dt, date) else None)
                if dt_d and (key not in last_settlement_map or (last_settlement_map[key] is None) or dt_d > last_settlement_map[key]):
                    last_settlement_map[key] = dt_d
        except Exception as e_pc:
            log.warning("[HorusSupplierConsign] Aviso ao buscar ultimo acerto em PEDIDOS_COMPRA: %s", e_pc)

    # ── 5. QV (Quantidade Vendida no Período ou desde o Último Acerto de cada Fornecedor) ──
    today = date.today()
    mode_up = (sales_period_mode or "LAST_SETTLEMENT").upper()
    fixed_dt_from: Optional[date] = None
    fixed_dt_to: date = today

    if mode_up == "CUSTOM" and date_from:
        try:
            fixed_dt_from = datetime.strptime(date_from[:10], "%Y-%m-%d").date()
        except Exception:
            fixed_dt_from = today - timedelta(days=30)
        if date_to:
            try:
                fixed_dt_to = datetime.strptime(date_to[:10], "%Y-%m-%d").date()
            except Exception:
                fixed_dt_to = today
    elif mode_up == "DAYS":
        d_clamped = max(1, min(365, int(days or 30)))
        fixed_dt_from = today - timedelta(days=d_clamped)
        fixed_dt_to = today

    where_sales_pairs = _format_pair_where(all_scope_pairs, "NM")
    qv_fixed_map: Dict[int, int] = {}
    qv_daily_map: Dict[int, List[Tuple[date, int]]] = {}

    if not include_qv:
        pass
    elif mode_up in ("CUSTOM", "DAYS") and fixed_dt_from:
        dt_from_str = fixed_dt_from.strftime("%Y-%m-%d 00:00:00")
        dt_to_str = (fixed_dt_to + timedelta(days=1)).strftime("%Y-%m-%d 00:00:00")
        for chunk in _chunked(item_ids, 800):
            in_sql = ", ".join(str(x) for x in chunk)
            try:
                s_rows = sql_client.query(
                    f"""
                    SELECT
                        NI.COD_ITEM,
                        SUM(ISNULL(NI.QTD_ITENS, 0)) AS QTD_VENDIDA_PER
                    FROM NF_ITENS NI WITH (NOLOCK)
                    INNER JOIN NF_MESTRE NM WITH (NOLOCK)
                        ON NM.COD_EMPRESA = NI.COD_EMPRESA
                       AND NM.COD_FILIAL = NI.COD_FILIAL
                       AND NM.COD_NF = NI.COD_NF
                       AND NM.COD_CLI = NI.COD_CLI
                    INNER JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
                        ON PF.COD_EMPRESA = NM.COD_EMPRESA
                       AND PF.COD_FILIAL = NM.COD_FILIAL
                       AND PF.COD_PARAM_FISCAL = NM.COD_PARAM_FISCAL
                    WHERE {where_sales_pairs}
                      AND NI.COD_ITEM IN ({in_sql})
                      AND ISNULL(NM.SIT_NF, '') <> 'CA'
                      AND RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'SVENDA'
                      AND NM.DAT_EMISSAO_NF >= %s
                      AND NM.DAT_EMISSAO_NF < %s
                    GROUP BY NI.COD_ITEM
                    """,
                    (dt_from_str, dt_to_str),
                    max_rows=5000,
                )
                for sr in s_rows:
                    cid = _parse_int(sr.get("COD_ITEM"))
                    qv_fixed_map[cid] = qv_fixed_map.get(cid, 0) + max(0, _parse_int(sr.get("QTD_VENDIDA_PER")))
            except Exception as e_qv:
                log.warning("[HorusSupplierConsign] Aviso ao calcular QV fixo: %s", e_qv)
    else:
        # Modo LAST_SETTLEMENT: determina a janela mínima global (limitada a 365 dias para performance)
        floor_date = today - timedelta(days=365)
        default_fallback_date = today - timedelta(days=max(1, min(365, int(days or 30))))
        candidate_dates = [
            max(floor_date, d) for d in last_settlement_map.values() if d is not None
        ]
        min_fetch_date = min(candidate_dates) if candidate_dates else default_fallback_date
        if any(last_settlement_map.get(sk) is None for sk in supplier_keys):
            min_fetch_date = min(min_fetch_date, default_fallback_date)

        dt_from_str = min_fetch_date.strftime("%Y-%m-%d 00:00:00")
        dt_to_str = (today + timedelta(days=1)).strftime("%Y-%m-%d 00:00:00")
        for chunk in _chunked(item_ids, 800):
            in_sql = ", ".join(str(x) for x in chunk)
            try:
                s_rows = sql_client.query(
                    f"""
                    SELECT
                        NI.COD_ITEM,
                        CAST(NM.DAT_EMISSAO_NF AS DATE) AS DT_VENDA,
                        SUM(ISNULL(NI.QTD_ITENS, 0)) AS QTD_DIA
                    FROM NF_ITENS NI WITH (NOLOCK)
                    INNER JOIN NF_MESTRE NM WITH (NOLOCK)
                        ON NM.COD_EMPRESA = NI.COD_EMPRESA
                       AND NM.COD_FILIAL = NI.COD_FILIAL
                       AND NM.COD_NF = NI.COD_NF
                       AND NM.COD_CLI = NI.COD_CLI
                    INNER JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
                        ON PF.COD_EMPRESA = NM.COD_EMPRESA
                       AND PF.COD_FILIAL = NM.COD_FILIAL
                       AND PF.COD_PARAM_FISCAL = NM.COD_PARAM_FISCAL
                    WHERE {where_sales_pairs}
                      AND NI.COD_ITEM IN ({in_sql})
                      AND ISNULL(NM.SIT_NF, '') <> 'CA'
                      AND RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'SVENDA'
                      AND NM.DAT_EMISSAO_NF >= %s
                      AND NM.DAT_EMISSAO_NF < %s
                    GROUP BY NI.COD_ITEM, CAST(NM.DAT_EMISSAO_NF AS DATE)
                    """,
                    (dt_from_str, dt_to_str),
                    max_rows=50000,
                )
                for sr in s_rows:
                    cid = _parse_int(sr.get("COD_ITEM"))
                    dt_v = sr.get("DT_VENDA")
                    if isinstance(dt_v, datetime):
                        dt_v = dt_v.date()
                    elif isinstance(dt_v, str):
                        try:
                            dt_v = datetime.strptime(dt_v[:10], "%Y-%m-%d").date()
                        except Exception:
                            continue
                    if isinstance(dt_v, date):
                        qv_daily_map.setdefault(cid, []).append((dt_v, max(0, _parse_int(sr.get("QTD_DIA")))))
            except Exception as e_qvd:
                log.warning("[HorusSupplierConsign] Aviso ao calcular QV desde ultimo acerto: %s", e_qvd)

    # ── 6. Montar cálculos SPA linha a linha + controle de item compartilhado (SGC > SCF) ──
    # Contar quantos contratos/fornecedores ativos existem por COD_ITEM
    contracts_count_by_item: Dict[int, int] = {}
    for r in clean_contract_rows:
        cid = _parse_int(r.get("COD_ITEM"))
        contracts_count_by_item[cid] = contracts_count_by_item.get(cid, 0) + 1

    # Pool restante de SPAG por item para estratégia FIFO_OLDEST_CONTRACT
    spag_pool_remaining: Dict[int, int] = {}
    default_fallback_date = today - timedelta(days=max(1, min(365, int(days or 30))))

    enriched_items: List[Dict[str, Any]] = []
    suppliers_agg: Dict[Tuple[int, int, int], Dict[str, Any]] = {}

    multi_supplier_items_count = 0
    pending_conference_items_count = 0

    for r in clean_contract_rows:
        emp = _parse_int(r.get("COD_EMPRESA"))
        fil = _parse_int(r.get("COD_FILIAL"))
        cod_ctr = _parse_int(r.get("COD_CTR"))
        cod_forn = _parse_int(r.get("COD_FORNECEDOR"))
        cod_item = _parse_int(r.get("COD_ITEM"))

        qtd_atendida = _parse_int(r.get("QTD_ATENDIDA"))
        qtd_vendida = _parse_int(r.get("QTD_VENDIDA"))
        qtd_faturada = _parse_int(r.get("QTD_FATURADA"))
        qtd_devolvida = _parse_int(r.get("QTD_DEVOLVIDA"))
        qtd_dev_fat = _parse_int(r.get("QTD_DEV_FAT"))
        qtd_grav_venda = _parse_int(r.get("QTD_GRAV_VENDA"))

        scf_raw = _parse_int(r.get("SALDO_CTR"))
        scf = max(0, scf_raw)

        # Se SGC no escopo for menor que SCF (ex: erro de escopo), garante SGC >= SCF
        sgc = max(scf, sgc_map.get(cod_item, scf))
        scc_clientes = scc_map.get(cod_item, 0)
        sce_eventos = sce_map.get(cod_item, 0)
        scc_total = scc_clientes + (sce_eventos if include_events_in_scc else 0)
        sde = max(0, sde_map.get(cod_item, 0))
        sep = max(0, (sde + scc_total) - sgc)

        spag_raw = sgc - scc_total - sde
        spag = max(0, spag_raw)

        # Fórmula oficial Horus (Print 1):
        # Caso SPAG > SCF então SPA = SCF; Caso SPAG <= SCF então SPA = SPAG (sempre >= 0)
        spa_teorico = min(spag, scf)

        is_multi_supplier = (sgc > scf) or (contracts_count_by_item.get(cod_item, 1) > 1)
        if is_multi_supplier:
            multi_supplier_items_count += 1

        if cod_item not in spag_pool_remaining:
            spag_pool_remaining[cod_item] = spag

        if multi_supplier_strategy == "FIFO_OLDEST_CONTRACT" and is_multi_supplier:
            avail_pool = spag_pool_remaining[cod_item]
            spa_alocado = min(avail_pool, scf)
            spag_pool_remaining[cod_item] = max(0, avail_pool - spa_alocado)
        else:
            spa_alocado = spa_teorico

        has_pending_conference = (qtd_grav_venda > 0) or (qtd_vendida != qtd_faturada) or (qtd_devolvida != qtd_dev_fat)
        pending_qty = max(qtd_grav_venda, max(0, qtd_vendida - qtd_faturada))
        if has_pending_conference:
            pending_conference_items_count += 1

        # QV por fornecedor (se LAST_SETTLEMENT e nunca teve acerto, usa data de criação do contrato limitada a 365d)
        skey = (emp, fil, cod_forn)
        last_dt = last_settlement_map.get(skey)
        dat_ctr = r.get("DAT_CTR")
        dat_ctr_date = dat_ctr.date() if isinstance(dat_ctr, datetime) else (dat_ctr if isinstance(dat_ctr, date) else None)
        if mode_up in ("CUSTOM", "DAYS"):
            qv = qv_fixed_map.get(cod_item, 0)
            qv_since = fixed_dt_from.isoformat() if fixed_dt_from else None
        else:
            if last_dt is not None:
                cutoff = last_dt
            elif dat_ctr_date is not None:
                cutoff = max(today - timedelta(days=365), dat_ctr_date)
            else:
                cutoff = default_fallback_date
            qv = sum(q for dt_v, q in qv_daily_map.get(cod_item, []) if dt_v >= cutoff)
            qv_since = cutoff.isoformat()

        vlr_preco = round(_parse_float(r.get("VLR_PRECO")), 2)
        vlr_desconto = round(_parse_float(r.get("VLR_DESCONTO")), 2)
        vlr_liquido = round(_parse_float(r.get("VLR_LIQUIDO")), 2)
        if vlr_liquido <= 0 and vlr_preco > 0:
            vlr_liquido = round(vlr_preco * (100.0 - vlr_desconto) / 100.0, 2)
        vlr_total_spa = round(spa_alocado * vlr_liquido, 2)

        dat_ctr_iso = dat_ctr.isoformat() if isinstance(dat_ctr, (datetime, date)) else (_clean_str(dat_ctr) or None)

        alerts: List[str] = []
        if has_pending_conference:
            alerts.append(
                f"Já existem {pending_qty} un. conferidas aguardando faturamento neste contrato."
            )
        if is_multi_supplier:
            if multi_supplier_strategy == "FIFO_OLDEST_CONTRACT":
                alerts.append(
                    f"Item consignado em múltiplos fornecedores (SGC={sgc} > SCF={scf}). Alocado {spa_alocado} un. pela ordem do contrato mais antigo."
                )
            else:
                alerts.append(
                    f"Item consignado em múltiplos fornecedores (SGC={sgc} > SCF={scf}). Revise antes de confirmar o acerto."
                )

        item_obj = {
            "cod_empresa": emp,
            "cod_filial": fil,
            "cod_ctr": cod_ctr,
            "sta_ctr": _clean_str(r.get("STA_CTR")) or "B",
            "dat_ctr": dat_ctr_iso,
            "cod_fornecedor": cod_forn,
            "nom_fornecedor": _clean_str(r.get("NOM_FORNECEDOR")) or f"Fornecedor #{cod_forn}",
            "cnpj_fornecedor": _clean_str(r.get("CNPJ_FORNECEDOR")),
            "cod_item": cod_item,
            "isbn": _clean_str(r.get("ISBN")),
            "nom_item": _clean_str(r.get("NOM_ITEM")) or f"Item #{cod_item}",
            "cod_editora": _parse_int(r.get("COD_EDITORA")),
            "nom_editora": _clean_str(r.get("NOM_EDITORA")),
            "nom_genero": _clean_str(r.get("NOM_GENERO")),
            "qtd_atendida": qtd_atendida,
            "qtd_vendida": qtd_vendida,
            "qtd_faturada": qtd_faturada,
            "qtd_devolvida": qtd_devolvida,
            "qtd_grav_venda": qtd_grav_venda,
            "pending_conference_qty": pending_qty,
            "has_pending_conference": has_pending_conference,
            "is_multi_supplier": is_multi_supplier,
            "scf": scf,
            "sgc": sgc,
            "scc_clientes": scc_clientes,
            "sce_eventos": sce_eventos,
            "scc_total": scc_total,
            "sde": sde,
            "sep": sep,
            "spag_raw": spag_raw,
            "spag": spag,
            "spa_teorico": spa_teorico,
            "spa": spa_alocado,
            "qv": qv,
            "qv_since": qv_since,
            "vlr_preco": vlr_preco,
            "vlr_desconto": vlr_desconto,
            "vlr_liquido": vlr_liquido,
            "vlr_total_spa": vlr_total_spa,
            "alerts": alerts,
        }
        if include_location_breakdown:
            item_obj["sde_by_location"] = sde_breakdown_map.get(cod_item, [])

        enriched_items.append(item_obj)

        # Agregar no resumo massivo do fornecedor
        if skey not in suppliers_agg:
            suppliers_agg[skey] = {
                "cod_empresa": emp,
                "cod_filial": fil,
                "cod_fornecedor": cod_forn,
                "nom_fornecedor": item_obj["nom_fornecedor"],
                "cnpj_fornecedor": item_obj["cnpj_fornecedor"],
                "contracts": set(),
                "last_settlement_date": last_dt.isoformat() if last_dt else None,
                "qv_since": qv_since,
                "total_items": 0,
                "items_with_spa": 0,
                "total_scf": 0,
                "total_sde": 0,
                "total_scc": 0,
                "total_sce": 0,
                "total_spa": 0,
                "total_qv": 0,
                "total_value_spa": 0.0,
                "multi_supplier_items": 0,
                "pending_conference_items": 0,
                "pending_conference_qty": 0,
            }
        sa = suppliers_agg[skey]
        sa["contracts"].add(cod_ctr)
        sa["total_items"] += 1
        sa["total_scf"] += scf
        sa["total_sde"] += sde
        sa["total_scc"] += scc_clientes
        sa["total_sce"] += sce_eventos
        sa["total_qv"] += qv
        if spa_alocado > 0:
            sa["items_with_spa"] += 1
            sa["total_spa"] += spa_alocado
            sa["total_value_spa"] = round(sa["total_value_spa"] + vlr_total_spa, 2)
        if is_multi_supplier:
            sa["multi_supplier_items"] += 1
        if has_pending_conference:
            sa["pending_conference_items"] += 1
            sa["pending_conference_qty"] += pending_qty

    suppliers_list = []
    for sa in suppliers_agg.values():
        sa["contracts"] = sorted(sa["contracts"])
        suppliers_list.append(sa)

    suppliers_list.sort(key=lambda x: (-x["total_value_spa"], -x["total_spa"], x["nom_fornecedor"]))

    total_scf_all = sum(x["scf"] for x in enriched_items)
    total_spa_all = sum(x["spa"] for x in enriched_items)
    total_val_all = round(sum(x["vlr_total_spa"] for x in enriched_items), 2)

    return {
        "items": enriched_items,
        "suppliers": suppliers_list,
        "last_settlement_by_supplier": {
            f"{k[0]}-{k[1]}-{k[2]}": (v.isoformat() if v else None)
            for k, v in last_settlement_map.items()
        },
        "summary": {
            "total_suppliers": len(suppliers_list),
            "suppliers_with_spa": sum(1 for s in suppliers_list if s["total_spa"] > 0),
            "total_items": len(enriched_items),
            "items_with_spa": sum(1 for x in enriched_items if x["spa"] > 0),
            "total_scf": total_scf_all,
            "total_spa": total_spa_all,
            "total_value_spa": total_val_all,
            "multi_supplier_items_count": multi_supplier_items_count,
            "pending_conference_items_count": pending_conference_items_count,
        },
    }


# ── Endpoints REST ────────────────────────────────────────────────────────────

@router.get("/context")
def get_consignment_context(
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Carrega filiais configuradas em /logistics/branches, locais de estoque reais de cada filial
    no Horus (LOCAL_ESTOQUE_GERAL) e glossário oficial das siglas do Cálculo SPA.
    """
    cid, is_master = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)

    branches = _load_configured_branches(db, cid, current_user=current_user)
    pairs = [(b["cod_empresa"], b["cod_filial"]) for b in branches]

    horus_locals_map: Dict[Tuple[int, int], List[Dict[str, Any]]] = {}
    warning_msg: Optional[str] = None
    try:
        sql_client = HorusSQLClient(db, cid)
        horus_locals_map = _fetch_horus_locals_by_branch(sql_client, pairs)
    except Exception as exc:
        log.warning("[HorusSupplierConsign] Aviso ao carregar locais do Horus (company=%s): %s", cid, exc)
        warning_msg = _friendly_horus_error(exc, "carregar os locais de estoque")

    enriched_branches = []
    for b in branches:
        key = (b["cod_empresa"], b["cod_filial"])
        locais_horus = horus_locals_map.get(key, [])
        enriched_branches.append({
            **b,
            "horus_locals": locais_horus,
        })

    return {
        "company_id": cid,
        "write_mode": HORUS_WRITE_MODE,
        "branches": enriched_branches,
        "glossary": SPA_GLOSSARY,
        "warning": warning_msg,
    }


@router.post("/filter-options")
def get_consignment_filter_options(
    payload: FilterOptionsRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Popula rapidamente os combos da tela (somente Fornecedores com contratos EM BALANÇO e saldo aberto,
    seus respectivos Contratos e Editoras) para a(s) filial(is) selecionada(s).
    """
    cid, is_master = _resolve_company_id(current_user, payload.company_id)
    _assert_feature_access(db, cid, is_master)

    contract_pairs, _ = _resolve_effective_scopes(db, cid, payload.contract_branches, [])
    where_pairs = _format_pair_where(contract_pairs, "C")

    st_up = (payload.status_filter or "B").strip().upper()
    if st_up == "A":
        status_sql = "RTRIM(LTRIM(ISNULL(C.STA_CTR, ''))) = 'A'"
    elif st_up == "AB":
        status_sql = "RTRIM(LTRIM(ISNULL(C.STA_CTR, ''))) IN ('A', 'B')"
    else:
        # Padrão seguro e oficial: SOMENTE contratos EM BALANÇO ('B')
        status_sql = "RTRIM(LTRIM(ISNULL(C.STA_CTR, ''))) = 'B'"

    try:
        sql_client = HorusSQLClient(db, cid)
        ctr_rows = sql_client.query(
            f"""
            WITH CTR_OPEN AS (
                SELECT
                    C.COD_EMPRESA,
                    C.COD_FILIAL,
                    C.COD_CTR,
                    RTRIM(LTRIM(ISNULL(C.STA_CTR, 'B'))) AS STA_CTR,
                    C.DAT_CTR,
                    C.COD_FORNECEDOR,
                    C.COD_GRP_FORNECEDOR,
                    COUNT(I.COD_ITEM) AS QTD_ITENS_ABERTOS,
                    SUM(
                        CASE
                            WHEN (ISNULL(I.QTD_ATENDIDA, 0) - ISNULL(I.QTD_VENDIDA, 0) - ISNULL(I.QTD_DEVOLVIDA, 0)) > 0
                            THEN (ISNULL(I.QTD_ATENDIDA, 0) - ISNULL(I.QTD_VENDIDA, 0) - ISNULL(I.QTD_DEVOLVIDA, 0))
                            ELSE 0
                        END
                    ) AS SALDO_SCF_TOTAL
                FROM CONTRATO C WITH (NOLOCK)
                INNER JOIN ITENS_CONTRATO I WITH (NOLOCK)
                    ON I.COD_EMPRESA = C.COD_EMPRESA
                   AND I.COD_FILIAL = C.COD_FILIAL
                   AND I.COD_CTR = C.COD_CTR
                WHERE {where_pairs}
                  AND C.STA_TIPO_CONTRATO = 'C'
                  AND {status_sql}
                  AND C.COD_FORNECEDOR IS NOT NULL
                  AND (
                      (ISNULL(I.QTD_ATENDIDA, 0) - ISNULL(I.QTD_VENDIDA, 0) - ISNULL(I.QTD_DEVOLVIDA, 0)) > 0
                      OR ISNULL(I.QTD_GRAV_VENDA, 0) > 0
                      OR ISNULL(I.QTD_VENDIDA, 0) <> ISNULL(I.qtd_faturada, 0)
                  )
                GROUP BY
                    C.COD_EMPRESA,
                    C.COD_FILIAL,
                    C.COD_CTR,
                    C.STA_CTR,
                    C.DAT_CTR,
                    C.COD_FORNECEDOR,
                    C.COD_GRP_FORNECEDOR
            )
            SELECT
                O.COD_EMPRESA,
                O.COD_FILIAL,
                O.COD_CTR,
                O.STA_CTR,
                O.DAT_CTR,
                O.COD_FORNECEDOR,
                O.QTD_ITENS_ABERTOS,
                O.SALDO_SCF_TOTAL,
                F.NOM_FORNECEDOR
            FROM CTR_OPEN O
            OUTER APPLY (
                SELECT TOP 1
                    CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FORNECEDOR, FG.NOM_FANTASIA))) AS NVARCHAR(250)) AS NOM_FORNECEDOR
                FROM FORNECEDORES_GERAL FG WITH (NOLOCK)
                WHERE FG.COD_EMPRESA = O.COD_EMPRESA
                  AND FG.COD_FILIAL = O.COD_FILIAL
                  AND FG.COD_FORNECEDOR = O.COD_FORNECEDOR
                  AND (O.COD_GRP_FORNECEDOR IS NULL OR FG.COD_GRP_FORNECEDOR = O.COD_GRP_FORNECEDOR)
            ) F
            ORDER BY F.NOM_FORNECEDOR ASC, O.COD_CTR DESC
            """,
            max_rows=5000,
        )

        ed_rows = sql_client.query(
            f"""
            SELECT DISTINCT
                ED.COD_EDITORA,
                CAST(RTRIM(LTRIM(ISNULL(ED.NOM_FANTASIA, ISNULL(ED.NOM_EDITORA, '')))) AS NVARCHAR(200)) AS NOM_EDITORA
            FROM CONTRATO C WITH (NOLOCK)
            INNER JOIN ITENS_CONTRATO I WITH (NOLOCK)
                ON I.COD_EMPRESA = C.COD_EMPRESA
               AND I.COD_FILIAL = C.COD_FILIAL
               AND I.COD_CTR = C.COD_CTR
            INNER JOIN ITENS_ESTOQUE_GERAL IE WITH (NOLOCK)
                ON IE.COD_ITEM = I.COD_ITEM
            INNER JOIN EDITORA ED WITH (NOLOCK)
                ON ED.COD_EDITORA = IE.COD_EDITORA
            WHERE {where_pairs}
              AND C.STA_TIPO_CONTRATO = 'C'
              AND {status_sql}
              AND (ISNULL(I.QTD_ATENDIDA, 0) - ISNULL(I.QTD_VENDIDA, 0) - ISNULL(I.QTD_DEVOLVIDA, 0)) > 0
            ORDER BY NOM_EDITORA ASC
            """,
            max_rows=2000,
        )
    except Exception as exc:
        log.warning("[HorusSupplierConsign] Aviso ao carregar combos de filtro: %s", exc)
        return {"suppliers": [], "publishers": [], "warning": _friendly_horus_error(exc, "carregar fornecedores e editoras")}

    sup_map: Dict[int, Dict[str, Any]] = {}
    seen_ctr = set()
    for r in ctr_rows:
        emp = _parse_int(r.get("COD_EMPRESA"))
        fil = _parse_int(r.get("COD_FILIAL"))
        ctr = _parse_int(r.get("COD_CTR"))
        forn = _parse_int(r.get("COD_FORNECEDOR"))
        qtd_it = _parse_int(r.get("QTD_ITENS_ABERTOS"))
        scf_tot = _parse_int(r.get("SALDO_SCF_TOTAL"))
        if forn <= 0 or (emp, fil, ctr) in seen_ctr:
            continue
        seen_ctr.add((emp, fil, ctr))
        nom = _clean_str(r.get("NOM_FORNECEDOR")) or f"Fornecedor #{forn}"
        if forn not in sup_map:
            sup_map[forn] = {
                "cod_fornecedor": forn,
                "nom_fornecedor": nom,
                "qtd_itens_abertos": 0,
                "saldo_scf_total": 0,
                "last_settlement_date": None,
                "contracts": [],
            }
        sup_map[forn]["qtd_itens_abertos"] += qtd_it
        sup_map[forn]["saldo_scf_total"] += scf_tot
        dat = r.get("DAT_CTR")
        sup_map[forn]["contracts"].append({
            "cod_empresa": emp,
            "cod_filial": fil,
            "cod_ctr": ctr,
            "sta_ctr": _clean_str(r.get("STA_CTR")) or "B",
            "dat_ctr": dat.isoformat()[:10] if isinstance(dat, (datetime, date)) else None,
            "qtd_itens_abertos": qtd_it,
            "saldo_scf_total": scf_tot,
        })

    # Buscar data do último acerto por fornecedor (NF_ENTRADA ECOMPRA de acerto + PEDIDOS_COMPRA COMPRA_CONSIG IN ('P','F'))
    forn_ids = sorted(sup_map.keys())
    if forn_ids:
        last_by_forn: Dict[int, date] = {}
        where_n_pairs = _format_pair_where(contract_pairs, "N")
        where_p_pairs = _format_pair_where(contract_pairs, "P")
        for chunk in _chunked(forn_ids, 500):
            forn_in = ", ".join(str(x) for x in chunk)
            try:
                nf_rows = sql_client.query(
                    f"""
                    SELECT
                        N.COD_FORNECEDOR,
                        MAX(COALESCE(N.DAT_RECEPCAO_NF, N.DAT_EMISSAO_NF)) AS LAST_DT
                    FROM NF_ENTRADA N WITH (NOLOCK)
                    INNER JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
                        ON PF.COD_EMPRESA = N.COD_EMPRESA
                       AND PF.COD_FILIAL = N.COD_FILIAL
                       AND PF.COD_PARAM_FISCAL = N.COD_PARAM_FISCAL
                    LEFT JOIN TPO_MOVIMENTACAO TM WITH (NOLOCK)
                        ON TM.COD_MOVTO = PF.COD_MOVTO
                    WHERE {where_n_pairs}
                      AND N.COD_FORNECEDOR IN ({forn_in})
                      AND ISNULL(N.SIT_NF, '') = 'FE'
                      AND RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'ECOMPRA'
                      AND (ISNULL(N.COD_CTR, 0) > 0 OR ISNULL(TM.MOV_ESTOQUE, 'S') = 'N')
                    GROUP BY N.COD_FORNECEDOR
                    """,
                    max_rows=5000,
                )
                for lr in nf_rows:
                    f_id = _parse_int(lr.get("COD_FORNECEDOR"))
                    dt = lr.get("LAST_DT")
                    dt_d = dt.date() if isinstance(dt, datetime) else (dt if isinstance(dt, date) else None)
                    if f_id > 0 and dt_d and (f_id not in last_by_forn or dt_d > last_by_forn[f_id]):
                        last_by_forn[f_id] = dt_d
            except Exception as e_nf:
                log.warning("[HorusSupplierConsign] Aviso ao buscar ultimo acerto (NF_ENTRADA) no combo: %s", e_nf)

            try:
                pc_rows = sql_client.query(
                    f"""
                    SELECT
                        P.COD_FORNECEDOR,
                        MAX(P.DAT_PEDIDO) AS LAST_DT
                    FROM PEDIDOS_COMPRA P WITH (NOLOCK)
                    WHERE {where_p_pairs}
                      AND P.COD_FORNECEDOR IN ({forn_in})
                      AND P.COMPRA_CONSIG IN ('P', 'F')
                      AND ISNULL(P.STATUS_PEDIDO_COMPRA, '') <> 'CA'
                    GROUP BY P.COD_FORNECEDOR
                    """,
                    max_rows=5000,
                )
                for lr in pc_rows:
                    f_id = _parse_int(lr.get("COD_FORNECEDOR"))
                    dt = lr.get("LAST_DT")
                    dt_d = dt.date() if isinstance(dt, datetime) else (dt if isinstance(dt, date) else None)
                    if f_id > 0 and dt_d and (f_id not in last_by_forn or dt_d > last_by_forn[f_id]):
                        last_by_forn[f_id] = dt_d
            except Exception as e_pc:
                log.warning("[HorusSupplierConsign] Aviso ao buscar ultimo acerto (PEDIDOS_COMPRA) no combo: %s", e_pc)

        for f_id, dt_d in last_by_forn.items():
            if f_id in sup_map:
                sup_map[f_id]["last_settlement_date"] = dt_d.isoformat()

    suppliers_list = sorted(sup_map.values(), key=lambda x: x["nom_fornecedor"].lower())
    publishers_list = [
        {"cod_editora": _parse_int(r.get("COD_EDITORA")), "nom_editora": _clean_str(r.get("NOM_EDITORA"))}
        for r in ed_rows
        if _parse_int(r.get("COD_EDITORA")) > 0 and _clean_str(r.get("NOM_EDITORA"))
    ]
    return {
        "status_filter": st_up,
        "total_suppliers": len(suppliers_list),
        "total_contracts": sum(len(s["contracts"]) for s in suppliers_list),
        "suppliers": suppliers_list,
        "publishers": publishers_list,
    }


@router.post("/massive-survey")
def run_massive_survey(
    payload: MassiveSurveyRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Levantamento Massivo (em lotes seguros via cod_fornecedores ou fornecedor único) de fornecedores
    com saldo consignado ativo, aplicando o Cálculo SPA multi-filial / multi-local.
    """
    cid, is_master = _resolve_company_id(current_user, payload.company_id)
    _assert_feature_access(db, cid, is_master)

    contract_pairs, eff_scopes = _resolve_effective_scopes(
        db, cid, payload.contract_branches, payload.stock_scopes
    )

    is_batch_massive = bool(payload.cod_fornecedores and not payload.cod_fornecedor)
    try:
        # Pool isolado no levantamento massivo para nunca competir com telas interativas do Horus Direct
        sql_client = HorusSQLClient(db, cid, pool_slot="consign_massivo") if is_batch_massive else HorusSQLClient(db, cid)
        result = _run_spa_engine(
            sql_client=sql_client,
            contract_pairs=contract_pairs,
            stock_scopes=eff_scopes,
            only_vendavel_when_all_locals=payload.only_vendavel_when_all_locals,
            include_events_in_scc=payload.include_events_in_scc,
            sales_period_mode=payload.sales_period_mode,
            days=payload.days,
            date_from=payload.date_from,
            date_to=payload.date_to,
            cod_fornecedor_filter=payload.cod_fornecedor,
            cod_fornecedores_filter=payload.cod_fornecedores,
            cod_editora_filter=payload.cod_editora,
            cod_ctr_filter=payload.cod_ctr,
            status_filter=payload.status_filter,
            omit_completed_items=payload.omit_completed_items,
            include_qv=payload.include_qv,
            multi_supplier_strategy=payload.multi_supplier_strategy,
            include_location_breakdown=bool(payload.cod_fornecedor),
        )
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("[HorusSupplierConsign] Erro no levantamento massivo (company=%s): %s", cid, exc)
        raise HTTPException(status_code=502, detail=_friendly_horus_error(exc, "realizar o levantamento massivo"))

    suppliers = result["suppliers"]
    if payload.only_with_spa:
        suppliers = [s for s in suppliers if s["total_spa"] > 0]

    if payload.search and payload.search.strip():
        term = payload.search.strip().lower()
        term_digits = re.sub(r"\D", "", term)
        suppliers = [
            s for s in suppliers
            if term in (s["nom_fornecedor"] or "").lower()
            or term == str(s["cod_fornecedor"])
            or (term_digits and term_digits in re.sub(r"\D", "", s["cnpj_fornecedor"] or ""))
            or any(term == str(c) for c in (s.get("contracts") or []))
        ]

    # Mapear também os itens com SPA > 0 por fornecedor para o botão "Gerar Acerto (Geral ou Por Fornecedor)"
    spa_items_by_supplier: Dict[str, List[Dict[str, Any]]] = {}
    for it in result["items"]:
        if it["spa"] > 0:
            skey = f"{it['cod_empresa']}-{it['cod_filial']}-{it['cod_fornecedor']}"
            spa_items_by_supplier.setdefault(skey, []).append(it)

    # Quando o usuário filtra um Fornecedor específico no combo, já devolve os itens diretos para a grade Excel
    direct_items = []
    if payload.cod_fornecedor:
        direct_items = result["items"]
        if payload.only_with_spa:
            direct_items = [x for x in direct_items if x["spa"] > 0]
        direct_items.sort(key=lambda x: (0 if x["spa"] > 0 else 1, -x["vlr_total_spa"], -x["spa"], x["nom_item"]))

    return {
        "write_mode": HORUS_WRITE_MODE,
        "qv_calculated": payload.include_qv,
        "summary": result["summary"],
        "suppliers": suppliers,
        "items": direct_items,
        "spa_items_by_supplier": spa_items_by_supplier,
        "applied_filters": {
            "contract_branches": contract_pairs,
            "stock_scopes": [s.model_dump() for s in eff_scopes],
            "include_events_in_scc": payload.include_events_in_scc,
            "sales_period_mode": payload.sales_period_mode,
            "days": payload.days,
            "date_from": payload.date_from,
            "date_to": payload.date_to,
            "include_qv": payload.include_qv,
            "multi_supplier_strategy": payload.multi_supplier_strategy,
        },
    }


@router.post("/supplier-items")
def get_supplier_items(
    payload: SupplierItemsRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Grade analítica detalhada (estilo Excel) de um fornecedor específico, com quebra de SDE por local/filial.
    """
    cid, is_master = _resolve_company_id(current_user, payload.company_id)
    _assert_feature_access(db, cid, is_master)

    contract_pairs = [(int(payload.cod_empresa), int(payload.cod_filial))]
    _, eff_scopes = _resolve_effective_scopes(db, cid, contract_pairs, payload.stock_scopes)

    try:
        sql_client = HorusSQLClient(db, cid)
        result = _run_spa_engine(
            sql_client=sql_client,
            contract_pairs=contract_pairs,
            stock_scopes=eff_scopes,
            only_vendavel_when_all_locals=payload.only_vendavel_when_all_locals,
            include_events_in_scc=payload.include_events_in_scc,
            sales_period_mode=payload.sales_period_mode,
            days=payload.days,
            date_from=payload.date_from,
            date_to=payload.date_to,
            cod_fornecedor_filter=payload.cod_fornecedor,
            cod_editora_filter=payload.cod_editora,
            cod_ctr_filter=payload.cod_ctr,
            status_filter=payload.status_filter,
            omit_completed_items=payload.omit_completed_items,
            include_qv=True,
            multi_supplier_strategy=payload.multi_supplier_strategy,
            include_location_breakdown=True,
        )
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("[HorusSupplierConsign] Erro ao carregar itens do fornecedor %s: %s", payload.cod_fornecedor, exc)
        raise HTTPException(status_code=502, detail=_friendly_horus_error(exc, "carregar os itens do fornecedor"))

    items = result["items"]
    if payload.only_with_spa:
        items = [x for x in items if x["spa"] > 0]

    if payload.search and payload.search.strip():
        term = payload.search.strip().lower()
        items = [
            x for x in items
            if term in (x["nom_item"] or "").lower()
            or term in (x["isbn"] or "").lower()
            or term in (x["nom_editora"] or "").lower()
            or term == str(x["cod_item"])
            or term == str(x["cod_ctr"])
        ]

    # Ordenar itens com sugestão de acerto (SPA > 0) no topo
    items.sort(key=lambda x: (0 if x["spa"] > 0 else 1, -x["vlr_total_spa"], -x["spa"], x["nom_item"]))

    supplier_header = result["suppliers"][0] if result["suppliers"] else None
    return {
        "write_mode": HORUS_WRITE_MODE,
        "supplier": supplier_header,
        "summary": result["summary"],
        "items": items,
    }


@router.post("/item-xray")
def get_item_spa_xray(
    payload: ItemXRayRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Raio-X completo do Cálculo SPA de 1 item (inspirado na aba 'Cálculo SPA' do Horus, porém detalhado):
    - Todos os locais de estoque em todas as filiais configuradas (destacando quais entraram no SDE)
    - Todos os contratos de fornecedores ('C') daquele item
    - Contratos de clientes ('V') e eventos/exposição ('E') daquele item
    """
    cid, is_master = _resolve_company_id(current_user, payload.company_id)
    _assert_feature_access(db, cid, is_master)

    configured = _load_configured_branches(db, cid, current_user=current_user)
    all_cfg_pairs = sorted({(b["cod_empresa"], b["cod_filial"]) for b in configured} | {(payload.cod_empresa, payload.cod_filial)})
    branch_name_map = {(b["cod_empresa"], b["cod_filial"]): b["nome"] for b in configured}

    selected_scope_pairs = {(int(s.cod_empresa), int(s.cod_filial)): set(int(x) for x in s.cod_locais) for s in payload.stock_scopes}
    if not selected_scope_pairs:
        selected_scope_pairs = {(payload.cod_empresa, payload.cod_filial): set()}

    try:
        sql_client = HorusSQLClient(db, cid)
        where_cfg = _format_pair_where(all_cfg_pairs, "T")

        # 1. Estoque em TODOS os locais das filiais configuradas
        loc_rows = sql_client.query(
            f"""
            SELECT
                T.COD_EMPRESA,
                T.COD_FILIAL,
                T.COD_LOCAL,
                CAST(RTRIM(LTRIM(ISNULL(L.NOM_LOCAL, ''))) AS NVARCHAR(120)) AS NOM_LOCAL,
                RTRIM(LTRIM(ISNULL(L.STA_ARMAZENAGEM, 'V'))) AS STA_ARMAZENAGEM,
                RTRIM(LTRIM(ISNULL(L.STA_ATIVO, 'S'))) AS STA_ATIVO,
                ISNULL(T.SALDO_TOTAL, 0) AS SALDO_TOTAL
            FROM TABELA_SALDO_ITENS T WITH (NOLOCK)
            LEFT JOIN LOCAL_ESTOQUE_GERAL L WITH (NOLOCK)
                ON L.COD_EMPRESA = T.COD_EMPRESA
               AND L.COD_FILIAL = T.COD_FILIAL
               AND L.COD_LOCAL = T.COD_LOCAL
            WHERE {where_cfg}
              AND T.COD_ITEM = %s
            ORDER BY T.COD_EMPRESA, T.COD_FILIAL, T.COD_LOCAL
            """,
            (int(payload.cod_item),),
            max_rows=200,
        )

        # 2. Contratos ativos (Fornecedores 'C', Clientes 'V', Eventos 'E')
        where_ctr_cfg = _format_pair_where(all_cfg_pairs, "C")
        ctr_rows = sql_client.query(
            f"""
            SELECT
                C.COD_EMPRESA,
                C.COD_FILIAL,
                C.COD_CTR,
                C.STA_TIPO_CONTRATO,
                C.STA_CTR,
                C.DAT_CTR,
                C.COD_FORNECEDOR,
                CAST(RTRIM(LTRIM(ISNULL(F.NOM_FORNECEDOR, ''))) AS NVARCHAR(200)) AS NOM_FORNECEDOR,
                C.COD_CLI,
                CAST(RTRIM(LTRIM(ISNULL(CL.NOM_CLI, ''))) AS NVARCHAR(200)) AS NOM_CLI,
                ISNULL(I.QTD_ATENDIDA, 0) AS QTD_ATENDIDA,
                ISNULL(I.QTD_VENDIDA, 0) AS QTD_VENDIDA,
                ISNULL(I.qtd_faturada, 0) AS QTD_FATURADA,
                ISNULL(I.QTD_DEVOLVIDA, 0) AS QTD_DEVOLVIDA,
                ISNULL(I.QTD_GRAV_VENDA, 0) AS QTD_GRAV_VENDA,
                (ISNULL(I.QTD_ATENDIDA, 0) - ISNULL(I.QTD_VENDIDA, 0) - ISNULL(I.QTD_DEVOLVIDA, 0)) AS SALDO
            FROM CONTRATO C WITH (NOLOCK)
            INNER JOIN ITENS_CONTRATO I WITH (NOLOCK)
                ON I.COD_EMPRESA = C.COD_EMPRESA
               AND I.COD_FILIAL = C.COD_FILIAL
               AND I.COD_CTR = C.COD_CTR
            LEFT JOIN FORNECEDORES_GERAL F WITH (NOLOCK)
                ON F.COD_EMPRESA = C.COD_EMPRESA
               AND F.COD_FILIAL = C.COD_FILIAL
               AND F.COD_FORNECEDOR = C.COD_FORNECEDOR
               AND (C.COD_GRP_FORNECEDOR IS NULL OR F.COD_GRP_FORNECEDOR = C.COD_GRP_FORNECEDOR)
            LEFT JOIN CLIENTES CL WITH (NOLOCK)
                ON CL.COD_CLI = C.COD_CLI
            WHERE {where_ctr_cfg}
              AND I.COD_ITEM = %s
              AND ISNULL(C.STA_CTR, '') <> 'E'
              AND C.STA_TIPO_CONTRATO IN ('C', 'V', 'E')
              AND (ISNULL(I.QTD_ATENDIDA, 0) - ISNULL(I.QTD_VENDIDA, 0) - ISNULL(I.QTD_DEVOLVIDA, 0)) > 0
            ORDER BY C.STA_TIPO_CONTRATO, C.DAT_CTR ASC, C.COD_CTR ASC
            """,
            (int(payload.cod_item),),
            max_rows=200,
        )
    except Exception as exc:
        log.exception("[HorusSupplierConsign] Erro no Raio-X item %s: %s", payload.cod_item, exc)
        raise HTTPException(status_code=502, detail=_friendly_horus_error(exc, "abrir o Raio-X do cálculo"))

    stock_locations = []
    sde_selected = 0
    sde_all_branches = 0
    for lr in loc_rows:
        emp = _parse_int(lr.get("COD_EMPRESA"))
        fil = _parse_int(lr.get("COD_FILIAL"))
        loc = _parse_int(lr.get("COD_LOCAL"))
        sal = _parse_int(lr.get("SALDO_TOTAL"))
        sta_arm = _clean_str(lr.get("STA_ARMAZENAGEM")).upper() or "V"
        sta_at = _clean_str(lr.get("STA_ATIVO")).upper() or "S"

        included = False
        if (emp, fil) in selected_scope_pairs:
            loc_set = selected_scope_pairs[(emp, fil)]
            if loc_set:
                included = loc in loc_set
            else:
                included = (sta_at == "S") and ((not payload.only_vendavel_when_all_locals) or sta_arm == "V")

        if included:
            sde_selected += sal
        if sta_at == "S":
            sde_all_branches += sal

        stock_locations.append({
            "cod_empresa": emp,
            "cod_filial": fil,
            "branch_name": branch_name_map.get((emp, fil), f"Emp {emp} / Fil {fil}"),
            "cod_local": loc,
            "nom_local": _clean_str(lr.get("NOM_LOCAL")) or f"Local {loc}",
            "sta_armazenagem": sta_arm,
            "tipo_label": "Vendável" if sta_arm == "V" else "Armazenagem / Avaria",
            "saldo": sal,
            "included_in_sde": included,
        })

    supplier_contracts = []
    client_contracts = []
    event_contracts = []
    seen_c = set()
    for cr in ctr_rows:
        emp = _parse_int(cr.get("COD_EMPRESA"))
        fil = _parse_int(cr.get("COD_FILIAL"))
        ctr = _parse_int(cr.get("COD_CTR"))
        if (emp, fil, ctr) in seen_c:
            continue
        seen_c.add((emp, fil, ctr))

        tipo = _clean_str(cr.get("STA_TIPO_CONTRATO")).upper()
        dat = cr.get("DAT_CTR")
        obj = {
            "cod_empresa": emp,
            "cod_filial": fil,
            "branch_name": branch_name_map.get((emp, fil), f"Emp {emp} / Fil {fil}"),
            "cod_ctr": ctr,
            "sta_ctr": _clean_str(cr.get("STA_CTR")),
            "dat_ctr": dat.isoformat() if isinstance(dat, (datetime, date)) else None,
            "saldo": max(0, _parse_int(cr.get("SALDO"))),
            "qtd_atendida": _parse_int(cr.get("QTD_ATENDIDA")),
            "qtd_vendida": _parse_int(cr.get("QTD_VENDIDA")),
            "qtd_faturada": _parse_int(cr.get("QTD_FATURADA")),
            "qtd_devolvida": _parse_int(cr.get("QTD_DEVOLVIDA")),
            "qtd_grav_venda": _parse_int(cr.get("QTD_GRAV_VENDA")),
            "is_current_contract": (payload.cod_ctr is not None and ctr == payload.cod_ctr and emp == payload.cod_empresa and fil == payload.cod_filial),
        }
        if tipo == "C":
            obj["cod_parceiro"] = _parse_int(cr.get("COD_FORNECEDOR"))
            obj["nom_parceiro"] = _clean_str(cr.get("NOM_FORNECEDOR")) or f"Fornecedor #{obj['cod_parceiro']}"
            supplier_contracts.append(obj)
        elif tipo == "V":
            obj["cod_parceiro"] = _parse_int(cr.get("COD_CLI"))
            obj["nom_parceiro"] = _clean_str(cr.get("NOM_CLI")) or f"Cliente #{obj['cod_parceiro']}"
            client_contracts.append(obj)
        elif tipo == "E":
            obj["cod_parceiro"] = _parse_int(cr.get("COD_CLI"))
            obj["nom_parceiro"] = _clean_str(cr.get("NOM_CLI")) or f"Evento #{obj['cod_parceiro']}"
            event_contracts.append(obj)

    return {
        "cod_item": payload.cod_item,
        "sde_selected": sde_selected,
        "sde_all_branches": sde_all_branches,
        "stock_locations": stock_locations,
        "supplier_contracts": supplier_contracts,
        "client_contracts": client_contracts,
        "event_contracts": event_contracts,
    }


def _safe_horus_username(user_name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_.\- ]", "", str(user_name or "")).strip()
    if not clean:
        return "CRONUZ_B2B"
    return f"CRZ:{clean}"[:20]


def _evaluate_settlement_item(
    it: SettlementItemInput,
    ctr_meta: Optional[Dict[str, Any]],
    st: Optional[Dict[str, Any]],
    auto_cap_to_max_balance: bool,
) -> Dict[str, Any]:
    """
    Avalia determinística e seguramente 1 item contra o estado real do Horus.
    Retorna dicionário padronizado com status ('VALIDATED', 'ADJUSTED_TO_MAX', 'BLOCKED'),
    qtd_confirmada (nunca > saldo_real e nunca < 0) e mensagem 100% em linguagem do usuário.
    """
    base_entry: Dict[str, Any] = {
        "cod_empresa": it.cod_empresa,
        "cod_filial": it.cod_filial,
        "cod_ctr": it.cod_ctr,
        "cod_fornecedor": it.cod_fornecedor,
        "nom_fornecedor": it.nom_fornecedor or f"Fornecedor #{it.cod_fornecedor}",
        "cod_item": it.cod_item,
        "isbn": it.isbn or "",
        "nom_item": it.nom_item or f"Item #{it.cod_item}",
        "qtd_solicitada": int(it.qtd_acertar),
        "qtd_confirmada": 0,
        "saldo_real_horus": st["saldo_real"] if st else 0,
        "vlr_liquido": st["vlr_liquido"] if (st and st["vlr_liquido"] > 0) else round(float(it.vlr_liquido or 0), 2),
        "status": "BLOCKED",
        "mensagem": "",
        "committed_to_horus": False,
    }

    if not ctr_meta:
        base_entry["mensagem"] = f"O contrato #{it.cod_ctr} não foi encontrado no Horus."
        return base_entry

    if ctr_meta["sta_tipo"] != "C":
        base_entry["mensagem"] = f"O contrato #{it.cod_ctr} não é um contrato de consignação com fornecedor."
        return base_entry

    if ctr_meta["sta_ctr"] == "E":
        base_entry["mensagem"] = f"O contrato #{it.cod_ctr} já está encerrado no Horus e não aceita novos acertos."
        return base_entry

    if not st:
        base_entry["mensagem"] = f"Este item não consta mais no contrato #{it.cod_ctr} do Horus."
        return base_entry

    if st["has_pending"]:
        base_entry["mensagem"] = (
            f"Bloqueado por segurança: este item já possui {st['pending_qty']} unidade(s) conferida(s) "
            f"aguardando faturamento no contrato #{it.cod_ctr}. Finalize a pendência no Horus para evitar duplicidade."
        )
        return base_entry

    saldo_real = st["saldo_real"]
    if saldo_real <= 0:
        base_entry["mensagem"] = f"Saldo consignado zerado no contrato #{it.cod_ctr}. Nada a acertar (proteção anti-negativação)."
        return base_entry

    req_qty = int(it.qtd_acertar)
    if req_qty > saldo_real:
        if auto_cap_to_max_balance:
            base_entry["qtd_confirmada"] = saldo_real
            base_entry["status"] = "ADJUSTED_TO_MAX"
            base_entry["mensagem"] = (
                f"Ajustado automaticamente de {req_qty} para {saldo_real} un. "
                f"(limite máximo disponível no contrato #{it.cod_ctr}, sem negativar)."
            )
        else:
            base_entry["mensagem"] = (
                f"A quantidade solicitada ({req_qty} un.) excede o saldo atual do contrato #{it.cod_ctr} ({saldo_real} un.)."
            )
    else:
        base_entry["qtd_confirmada"] = req_qty
        base_entry["status"] = "VALIDATED"
        base_entry["mensagem"] = (
            f"Validado com segurança no contrato #{it.cod_ctr} "
            f"({req_qty} de {saldo_real} un. disponíveis)."
        )

    return base_entry


@router.post("/generate-settlement")
def generate_supplier_settlement(
    payload: GenerateSettlementRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Botão 'Gerar Acerto' (Por Fornecedor ou Geral / Massivo) com blindagem total:
    - execution_mode='VALIDATE_ONLY': revalida EM TEMPO REAL contra o Horus, aplica todas as travas,
      registra auditoria no Cronuz e gera planilha .xlsx pronta (zero escrita no Horus).
    - execution_mode='COMMIT_HORUS': executa transação atômica dedicada por contrato (autocommit=False + UPDLOCK, ROWLOCK)
      gravando a conferência de acerto em ITENS_CONTRATO (QTD_VENDIDA, QTD_GRAV_VENDA, STA_CONFERENCIA='S', STA_ITEM='N', VLR_ULT_CONF)
      com trava anti-negativação no WHERE e snapshot completo Antes/Depois para estorno seguro antes do faturamento.
    """
    cid, is_master = _resolve_company_id(current_user, payload.company_id)
    _assert_feature_access(db, cid, is_master)
    user_id, user_name = _get_user_meta(current_user)

    exec_mode = (payload.execution_mode or "VALIDATE_ONLY").strip().upper()
    if exec_mode not in ("VALIDATE_ONLY", "COMMIT_HORUS"):
        raise HTTPException(
            status_code=400,
            detail="Modo de execução inválido. Escolha 'VALIDATE_ONLY' (Simular/Planilha) ou 'COMMIT_HORUS' (Gravar no Horus).",
        )

    requested_items = [it for it in payload.items if int(it.qtd_acertar or 0) > 0]
    if not requested_items:
        raise HTTPException(
            status_code=400,
            detail="Nenhum item com quantidade maior que zero foi selecionado para gerar o acerto.",
        )

    ctr_groups: Dict[Tuple[int, int, int], List[SettlementItemInput]] = {}
    for it in requested_items:
        ctr_groups.setdefault((it.cod_empresa, it.cod_filial, it.cod_ctr), []).append(it)

    results: List[Dict[str, Any]] = []
    approved_count = 0
    adjusted_count = 0
    blocked_count = 0
    committed_count = 0
    total_qty_approved = 0
    total_val_approved = Decimal("0.00")
    suppliers_seen = set()
    horus_user_tag = _safe_horus_username(user_name)

    try:
        sql_client = HorusSQLClient(db, cid)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=_friendly_horus_error(exc, "conectar ao Horus"))

    if exec_mode == "VALIDATE_ONLY":
        live_state: Dict[Tuple[int, int, int, int], Dict[str, Any]] = {}
        live_ctr_status: Dict[Tuple[int, int, int], Dict[str, Any]] = {}
        try:
            for (emp, fil, ctr), grp in ctr_groups.items():
                c_rows = sql_client.query(
                    """
                    SELECT TOP 1 COD_CTR, STA_TIPO_CONTRATO, STA_CTR, COD_FORNECEDOR
                    FROM CONTRATO WITH (NOLOCK)
                    WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_CTR = %s
                    """,
                    (emp, fil, ctr),
                    max_rows=1,
                )
                if c_rows:
                    live_ctr_status[(emp, fil, ctr)] = {
                        "sta_tipo": _clean_str(c_rows[0].get("STA_TIPO_CONTRATO")).upper(),
                        "sta_ctr": _clean_str(c_rows[0].get("STA_CTR")).upper(),
                        "cod_fornecedor": _parse_int(c_rows[0].get("COD_FORNECEDOR")),
                    }

                item_ids = sorted({int(x.cod_item) for x in grp})
                for chunk in _chunked(item_ids, 500):
                    in_sql = ", ".join(str(x) for x in chunk)
                    i_rows = sql_client.query(
                        f"""
                        SELECT
                            COD_ITEM,
                            ISNULL(QTD_ATENDIDA, 0) AS QTD_ATENDIDA,
                            ISNULL(QTD_VENDIDA, 0) AS QTD_VENDIDA,
                            ISNULL(qtd_faturada, 0) AS QTD_FATURADA,
                            ISNULL(QTD_DEVOLVIDA, 0) AS QTD_DEVOLVIDA,
                            ISNULL(QTD_DEV_FAT, 0) AS QTD_DEV_FAT,
                            ISNULL(QTD_GRAV_VENDA, 0) AS QTD_GRAV_VENDA,
                            RTRIM(LTRIM(ISNULL(STA_CONFERENCIA, 'N'))) AS STA_CONFERENCIA,
                            ISNULL(VLR_PRECO, 0) AS VLR_PRECO,
                            ISNULL(VLR_LIQUIDO, 0) AS VLR_LIQUIDO
                        FROM ITENS_CONTRATO WITH (NOLOCK)
                        WHERE COD_EMPRESA = %s
                          AND COD_FILIAL = %s
                          AND COD_CTR = %s
                          AND COD_ITEM IN ({in_sql})
                        """,
                        (emp, fil, ctr),
                        max_rows=1000,
                    )
                    for ir in i_rows:
                        qtd_at = _parse_int(ir.get("QTD_ATENDIDA"))
                        qtd_vd = _parse_int(ir.get("QTD_VENDIDA"))
                        qtd_ft = _parse_int(ir.get("QTD_FATURADA"))
                        qtd_dv = _parse_int(ir.get("QTD_DEVOLVIDA"))
                        qtd_df = _parse_int(ir.get("QTD_DEV_FAT"))
                        qtd_gv = _parse_int(ir.get("QTD_GRAV_VENDA"))
                        live_state[(emp, fil, ctr, _parse_int(ir.get("COD_ITEM")))] = {
                            "saldo_real": max(0, qtd_at - qtd_vd - qtd_dv),
                            "qtd_atendida": qtd_at,
                            "qtd_vendida": qtd_vd,
                            "qtd_faturada": qtd_ft,
                            "qtd_devolvida": qtd_dv,
                            "qtd_grav_venda": qtd_gv,
                            "sta_conferencia": _clean_str(ir.get("STA_CONFERENCIA")) or "N",
                            "pending_qty": max(qtd_gv, max(0, qtd_vd - qtd_ft)),
                            "has_pending": (qtd_gv > 0) or (qtd_vd != qtd_ft) or (qtd_dv != qtd_df),
                            "vlr_preco": round(_parse_float(ir.get("VLR_PRECO")), 2),
                            "vlr_liquido": round(_parse_float(ir.get("VLR_LIQUIDO")), 2),
                        }
        except Exception as exc:
            log.exception("[HorusSupplierConsign] Erro na revalidação real-time do acerto: %s", exc)
            raise HTTPException(
                status_code=502,
                detail=_friendly_horus_error(exc, "validar os saldos atuais dos contratos antes de gerar o acerto"),
            )

        for it in requested_items:
            suppliers_seen.add((it.cod_empresa, it.cod_filial, it.cod_fornecedor))
            entry = _evaluate_settlement_item(
                it=it,
                ctr_meta=live_ctr_status.get((it.cod_empresa, it.cod_filial, it.cod_ctr)),
                st=live_state.get((it.cod_empresa, it.cod_filial, it.cod_ctr, it.cod_item)),
                auto_cap_to_max_balance=payload.auto_cap_to_max_balance,
            )
            if entry["status"] == "BLOCKED":
                blocked_count += 1
            else:
                if entry["status"] == "ADJUSTED_TO_MAX":
                    adjusted_count += 1
                approved_count += 1
                total_qty_approved += entry["qtd_confirmada"]
                total_val_approved += Decimal(str(entry["qtd_confirmada"])) * Decimal(str(entry["vlr_liquido"]))
            results.append(entry)
    else:
        # ── COMMIT_HORUS: Transação atômica dedicada por contrato com UPDLOCK/ROWLOCK ──
        conn = None
        try:
            conn = sql_client.create_dedicated_connection(autocommit=False, timeout=180)
        except Exception as exc:
            log.exception("[HorusSupplierConsign] Falha ao abrir conexão dedicada de gravação: %s", exc)
            raise HTTPException(
                status_code=502,
                detail=_friendly_horus_error(exc, "conectar ao Horus para gravar a conferência de acerto"),
            )

        try:
            for (emp, fil, ctr), grp in ctr_groups.items():
                ctr_entries: List[Dict[str, Any]] = []
                ctr_committed_items = 0
                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            SELECT TOP 1 COD_CTR, STA_TIPO_CONTRATO, STA_CTR, COD_FORNECEDOR
                            FROM CONTRATO WITH (UPDLOCK, ROWLOCK)
                            WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_CTR = %s
                            """,
                            (emp, fil, ctr),
                        )
                        c_row = cur.fetchone()
                        ctr_meta = (
                            {
                                "sta_tipo": _clean_str(c_row.get("STA_TIPO_CONTRATO")).upper(),
                                "sta_ctr": _clean_str(c_row.get("STA_CTR")).upper(),
                                "cod_fornecedor": _parse_int(c_row.get("COD_FORNECEDOR")),
                            }
                            if c_row
                            else None
                        )

                        for it in grp:
                            suppliers_seen.add((it.cod_empresa, it.cod_filial, it.cod_fornecedor))
                            st = None
                            if ctr_meta and ctr_meta["sta_tipo"] == "C" and ctr_meta["sta_ctr"] != "E":
                                cur.execute(
                                    """
                                    SELECT TOP 1
                                        COD_ITEM,
                                        ISNULL(QTD_ATENDIDA, 0) AS QTD_ATENDIDA,
                                        ISNULL(QTD_VENDIDA, 0) AS QTD_VENDIDA,
                                        ISNULL(qtd_faturada, 0) AS QTD_FATURADA,
                                        ISNULL(QTD_DEVOLVIDA, 0) AS QTD_DEVOLVIDA,
                                        ISNULL(QTD_DEV_FAT, 0) AS QTD_DEV_FAT,
                                        ISNULL(QTD_GRAV_VENDA, 0) AS QTD_GRAV_VENDA,
                                        RTRIM(LTRIM(ISNULL(STA_CONFERENCIA, 'N'))) AS STA_CONFERENCIA,
                                        ISNULL(VLR_PRECO, 0) AS VLR_PRECO,
                                        ISNULL(VLR_LIQUIDO, 0) AS VLR_LIQUIDO
                                    FROM ITENS_CONTRATO WITH (UPDLOCK, ROWLOCK)
                                    WHERE COD_EMPRESA = %s
                                      AND COD_FILIAL = %s
                                      AND COD_CTR = %s
                                      AND COD_ITEM = %s
                                    """,
                                    (emp, fil, ctr, int(it.cod_item)),
                                )
                                ir = cur.fetchone()
                                if ir:
                                    qtd_at = _parse_int(ir.get("QTD_ATENDIDA"))
                                    qtd_vd = _parse_int(ir.get("QTD_VENDIDA"))
                                    qtd_ft = _parse_int(ir.get("QTD_FATURADA"))
                                    qtd_dv = _parse_int(ir.get("QTD_DEVOLVIDA"))
                                    qtd_df = _parse_int(ir.get("QTD_DEV_FAT"))
                                    qtd_gv = _parse_int(ir.get("QTD_GRAV_VENDA"))
                                    st = {
                                        "saldo_real": max(0, qtd_at - qtd_vd - qtd_dv),
                                        "qtd_atendida": qtd_at,
                                        "qtd_vendida": qtd_vd,
                                        "qtd_faturada": qtd_ft,
                                        "qtd_devolvida": qtd_dv,
                                        "qtd_grav_venda": qtd_gv,
                                        "sta_conferencia": _clean_str(ir.get("STA_CONFERENCIA")) or "N",
                                        "pending_qty": max(qtd_gv, max(0, qtd_vd - qtd_ft)),
                                        "has_pending": (qtd_gv > 0) or (qtd_vd != qtd_ft) or (qtd_dv != qtd_df),
                                        "vlr_preco": round(_parse_float(ir.get("VLR_PRECO")), 2),
                                        "vlr_liquido": round(_parse_float(ir.get("VLR_LIQUIDO")), 2),
                                    }

                            entry = _evaluate_settlement_item(
                                it=it,
                                ctr_meta=ctr_meta,
                                st=st,
                                auto_cap_to_max_balance=payload.auto_cap_to_max_balance,
                            )

                            if entry["status"] in ("VALIDATED", "ADJUSTED_TO_MAX") and entry["qtd_confirmada"] > 0 and st:
                                qtd_eff = int(entry["qtd_confirmada"])
                                cur.execute(
                                    """
                                    UPDATE ITENS_CONTRATO
                                    SET
                                        QTD_VENDIDA     = ISNULL(QTD_VENDIDA, 0) + %s,
                                        QTD_GRAV_VENDA  = ISNULL(QTD_GRAV_VENDA, 0) + %s,
                                        STA_CONFERENCIA = 'S',
                                        STA_ITEM        = 'N',
                                        VLR_ULT_CONF    = CASE WHEN ISNULL(VLR_PRECO, 0) > 0 THEN VLR_PRECO ELSE ISNULL(VLR_LIQUIDO, 0) END,
                                        DAT_ULT_ATL     = GETDATE(),
                                        NOM_USUARIO     = %s
                                    WHERE COD_EMPRESA = %s
                                      AND COD_FILIAL  = %s
                                      AND COD_CTR     = %s
                                      AND COD_ITEM    = %s
                                      AND (ISNULL(QTD_ATENDIDA, 0) - ISNULL(QTD_VENDIDA, 0) - ISNULL(QTD_DEVOLVIDA, 0)) >= %s
                                    """,
                                    (qtd_eff, qtd_eff, horus_user_tag, emp, fil, ctr, int(it.cod_item), qtd_eff),
                                )
                                rc = getattr(cur, "rowcount", 0) or 0
                                if rc != 1:
                                    entry["status"] = "BLOCKED"
                                    entry["qtd_confirmada"] = 0
                                    entry["committed_to_horus"] = False
                                    entry["mensagem"] = (
                                        f"O saldo do contrato #{ctr} foi alterado simultaneamente no Horus durante a gravação. "
                                        "Item não gravado por segurança (proteção anti-negativação)."
                                    )
                                else:
                                    entry["committed_to_horus"] = True
                                    entry["prev_qtd_vendida"] = st["qtd_vendida"]
                                    entry["prev_qtd_faturada"] = st["qtd_faturada"]
                                    entry["prev_qtd_grav_venda"] = st["qtd_grav_venda"]
                                    entry["prev_sta_conferencia"] = st["sta_conferencia"]
                                    entry["new_qtd_vendida"] = st["qtd_vendida"] + qtd_eff
                                    entry["new_qtd_grav_venda"] = st["qtd_grav_venda"] + qtd_eff
                                    if entry["status"] == "ADJUSTED_TO_MAX":
                                        entry["mensagem"] = (
                                            f"Conferência gravada no Horus com ajuste seguro: {qtd_eff} un. "
                                            f"(teto máximo disponível no contrato #{ctr})."
                                        )
                                    else:
                                        entry["mensagem"] = (
                                            f"Conferência gravada com sucesso no contrato #{ctr} ({qtd_eff} un.). "
                                            "Pronto para gerar o Pedido de Compra de Acerto no Horus."
                                        )
                                    ctr_committed_items += 1

                            ctr_entries.append(entry)

                    if ctr_committed_items > 0:
                        conn.commit()
                    else:
                        conn.rollback()

                    for e in ctr_entries:
                        if e["status"] == "BLOCKED":
                            blocked_count += 1
                        else:
                            if e["status"] == "ADJUSTED_TO_MAX":
                                adjusted_count += 1
                            approved_count += 1
                            if e.get("committed_to_horus"):
                                committed_count += 1
                            total_qty_approved += e["qtd_confirmada"]
                            total_val_approved += Decimal(str(e["qtd_confirmada"])) * Decimal(str(e["vlr_liquido"]))
                        results.append(e)

                except Exception as ctr_err:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    friendly = _friendly_horus_error(ctr_err, f"gravar a conferência do contrato #{ctr}")
                    log.exception("[HorusSupplierConsign] Rollback no contrato #%s: %s", ctr, ctr_err)
                    for it in grp:
                        suppliers_seen.add((it.cod_empresa, it.cod_filial, it.cod_fornecedor))
                        blocked_count += 1
                        results.append({
                            "cod_empresa": it.cod_empresa,
                            "cod_filial": it.cod_filial,
                            "cod_ctr": it.cod_ctr,
                            "cod_fornecedor": it.cod_fornecedor,
                            "nom_fornecedor": it.nom_fornecedor or f"Fornecedor #{it.cod_fornecedor}",
                            "cod_item": it.cod_item,
                            "isbn": it.isbn or "",
                            "nom_item": it.nom_item or f"Item #{it.cod_item}",
                            "qtd_solicitada": int(it.qtd_acertar),
                            "qtd_confirmada": 0,
                            "saldo_real_horus": 0,
                            "vlr_liquido": round(float(it.vlr_liquido or 0), 2),
                            "status": "BLOCKED",
                            "committed_to_horus": False,
                            "mensagem": f"Contrato #{ctr} não gravado (transação revertida por segurança): {friendly}",
                        })
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    batch_status = "COMPLETED"
    if approved_count == 0:
        batch_status = "FAILED"
    elif blocked_count > 0 or adjusted_count > 0:
        batch_status = "PARTIAL"

    first_item = requested_items[0]
    is_single = len(suppliers_seen) == 1
    if exec_mode == "COMMIT_HORUS":
        batch_mode = "HORUS_COMMIT_SINGLE" if is_single else "HORUS_COMMIT_BULK"
    else:
        batch_mode = "VALIDATED_BATCH_SINGLE" if is_single else "VALIDATED_BATCH_BULK"

    batch = HorusSupplierConsignBatch(
        company_id=cid,
        user_id=user_id,
        user_name=user_name,
        mode=batch_mode,
        status=batch_status,
        cod_empresa=first_item.cod_empresa,
        cod_filial=first_item.cod_filial,
        cod_fornecedor=first_item.cod_fornecedor if is_single else None,
        nom_fornecedor=(first_item.nom_fornecedor if is_single else f"Lote Geral ({len(suppliers_seen)} fornecedores)"),
        cod_ctr=first_item.cod_ctr if (is_single and len(ctr_groups) == 1) else None,
        filters_json={**(payload.filters_snapshot or {}), "execution_mode": exec_mode},
        total_suppliers=len(suppliers_seen),
        total_items=approved_count,
        total_qty_spa=total_qty_approved,
        total_value_net=total_val_approved.quantize(Decimal("0.01")),
        items_snapshot_json=results,
        error_summary=(
            f"{blocked_count} item(ns) bloqueado(s) pelas travas de segurança"
            if blocked_count > 0
            else None
        ),
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)

    if exec_mode == "COMMIT_HORUS":
        if committed_count > 0:
            user_notice = (
                f"Conferência de acerto gravada com sucesso no Horus ({committed_count} item(ns), "
                f"{total_qty_approved} exemplar(es))! Abra o contrato no Horus ERP para gerar o Pedido de Compra de Acerto "
                "ou estorne este lote no histórico caso precise ajustar antes do faturamento."
            )
        else:
            user_notice = (
                "Nenhum item foi gravado no Horus porque todas as linhas selecionadas foram bloqueadas pelas travas de segurança. "
                "Verifique os motivos abaixo."
            )
    else:
        user_notice = (
            "Lote validado em tempo real contra o Horus (modo Simulação/Planilha — nenhuma alteração gravada no ERP). "
            "Você pode baixar a planilha validada ou confirmar o envio direto para o Horus."
        )

    return {
        "batch_id": batch.id,
        "write_mode": HORUS_WRITE_MODE,
        "execution_mode": exec_mode,
        "status": batch_status,
        "message": user_notice,
        "summary": {
            "total_requested": len(requested_items),
            "approved_count": approved_count,
            "committed_count": committed_count,
            "adjusted_count": adjusted_count,
            "blocked_count": blocked_count,
            "total_suppliers": len(suppliers_seen),
            "total_qty_approved": total_qty_approved,
            "total_value_approved": float(total_val_approved.quantize(Decimal("0.01"))),
        },
        "results": results,
    }


@router.post("/batches/{batch_id}/rollback-horus")
def rollback_horus_batch(
    batch_id: int,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Estorno seguro de conferência gravada no Horus (antes de o contrato ser faturado no Horus ERP).
    Reverte atomicamente QTD_VENDIDA e QTD_GRAV_VENDA somente nos itens cuja qtd_faturada ainda não mudou.
    """
    cid, is_master = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)
    _, user_name = _get_user_meta(current_user)
    horus_user_tag = _safe_horus_username(user_name)

    batch = (
        db.query(HorusSupplierConsignBatch)
        .filter(HorusSupplierConsignBatch.id == batch_id, HorusSupplierConsignBatch.company_id == cid)
        .first()
    )
    if not batch:
        raise HTTPException(status_code=404, detail="Lote de acerto não encontrado.")
    if not str(batch.mode or "").startswith("HORUS_COMMIT_"):
        raise HTTPException(
            status_code=400,
            detail="Este lote foi apenas simulado/validado e não gravou conferência no Horus.",
        )
    if batch.status == "ROLLED_BACK":
        raise HTTPException(status_code=400, detail="Este lote já foi estornado anteriormente.")

    committed_rows = [r for r in (batch.items_snapshot_json or []) if r.get("committed_to_horus") and int(r.get("qtd_confirmada") or 0) > 0]
    if not committed_rows:
        raise HTTPException(status_code=400, detail="Este lote não possui itens gravados no Horus para estornar.")

    try:
        sql_client = HorusSQLClient(db, cid)
        conn = sql_client.create_dedicated_connection(autocommit=False, timeout=180)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=_friendly_horus_error(exc, "conectar ao Horus para estornar o lote"))

    reverted = 0
    skipped = 0
    details: List[Dict[str, Any]] = []
    try:
        with conn.cursor() as cur:
            for r in committed_rows:
                emp = int(r["cod_empresa"])
                fil = int(r["cod_filial"])
                ctr = int(r["cod_ctr"])
                item = int(r["cod_item"])
                qtd_c = int(r["qtd_confirmada"])
                prev_ft = int(r.get("prev_qtd_faturada") or 0)
                prev_sta = str(r.get("prev_sta_conferencia") or "N")

                cur.execute(
                    """
                    SELECT TOP 1
                        ISNULL(QTD_VENDIDA, 0) AS QTD_VENDIDA,
                        ISNULL(qtd_faturada, 0) AS QTD_FATURADA,
                        ISNULL(QTD_GRAV_VENDA, 0) AS QTD_GRAV_VENDA
                    FROM ITENS_CONTRATO WITH (UPDLOCK, ROWLOCK)
                    WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_CTR = %s AND COD_ITEM = %s
                    """,
                    (emp, fil, ctr, item),
                )
                cur_row = cur.fetchone()
                if not cur_row:
                    skipped += 1
                    details.append({"cod_ctr": ctr, "cod_item": item, "status": "SKIPPED", "mensagem": "Item não encontrado no contrato."})
                    continue

                cur_vd = _parse_int(cur_row.get("QTD_VENDIDA"))
                cur_ft = _parse_int(cur_row.get("QTD_FATURADA"))
                cur_gv = _parse_int(cur_row.get("QTD_GRAV_VENDA"))

                if cur_ft > prev_ft or cur_gv < qtd_c or cur_vd < qtd_c:
                    skipped += 1
                    details.append({
                        "cod_ctr": ctr,
                        "cod_item": item,
                        "status": "SKIPPED",
                        "mensagem": f"Item do contrato #{ctr} já foi faturado ou alterado no Horus e não pode ser estornado automaticamente.",
                    })
                    continue

                new_gv = cur_gv - qtd_c
                new_vd = cur_vd - qtd_c
                new_sta = prev_sta if (new_gv == 0 and cur_ft == 0) else "S"
                cur.execute(
                    """
                    UPDATE ITENS_CONTRATO
                    SET
                        QTD_VENDIDA     = %s,
                        QTD_GRAV_VENDA  = %s,
                        STA_CONFERENCIA = %s,
                        DAT_ULT_ATL     = GETDATE(),
                        NOM_USUARIO     = %s
                    WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_CTR = %s AND COD_ITEM = %s
                    """,
                    (new_vd, new_gv, new_sta, horus_user_tag, emp, fil, ctr, item),
                )
                reverted += 1
                details.append({
                    "cod_ctr": ctr,
                    "cod_item": item,
                    "status": "REVERTED",
                    "mensagem": f"Conferência de {qtd_c} un. estornada com sucesso no contrato #{ctr}.",
                })
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        log.exception("[HorusSupplierConsign] Erro ao estornar lote #%s: %s", batch_id, exc)
        raise HTTPException(status_code=502, detail=_friendly_horus_error(exc, "estornar a conferência no Horus"))
    finally:
        try:
            conn.close()
        except Exception:
            pass

    if reverted > 0:
        batch.status = "ROLLED_BACK" if skipped == 0 else "PARTIAL_ROLLBACK"
        batch.error_summary = f"Estornado por {user_name}: {reverted} revertido(s), {skipped} ignorado(s)."
        db.commit()

    return {
        "batch_id": batch.id,
        "status": batch.status,
        "reverted_count": reverted,
        "skipped_count": skipped,
        "message": (
            f"Estorno concluído: {reverted} item(ns) revertido(s) no Horus."
            if skipped == 0
            else f"Estorno parcial: {reverted} revertido(s) e {skipped} já faturado(s)/alterado(s) no Horus."
        ),
        "details": details,
    }


@router.post("/export-survey-excel")
def export_survey_excel(
    payload: ExportSurveyExcelRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Exporta diretamente o levantamento massivo (Resumo Fornecedores + Itens SPA) ou o analítico de 1 fornecedor."""
    cid, is_master = _resolve_company_id(current_user, payload.company_id)
    _assert_feature_access(db, cid, is_master)

    if payload.export_scope == "SUPPLIER_DETAIL" and payload.cod_empresa and payload.cod_filial:
        contract_pairs = [(int(payload.cod_empresa), int(payload.cod_filial))]
    else:
        contract_pairs = payload.contract_branches

    contract_pairs, eff_scopes = _resolve_effective_scopes(db, cid, contract_pairs, payload.stock_scopes)

    try:
        is_mass_export = payload.export_scope != "SUPPLIER_DETAIL" and not payload.cod_fornecedor
        sql_client = HorusSQLClient(db, cid, pool_slot="consign_massivo") if is_mass_export else HorusSQLClient(db, cid)
        result = _run_spa_engine(
            sql_client=sql_client,
            contract_pairs=contract_pairs,
            stock_scopes=eff_scopes,
            only_vendavel_when_all_locals=payload.only_vendavel_when_all_locals,
            include_events_in_scc=payload.include_events_in_scc,
            sales_period_mode=payload.sales_period_mode,
            days=payload.days,
            date_from=payload.date_from,
            date_to=payload.date_to,
            cod_fornecedor_filter=payload.cod_fornecedor,
            cod_fornecedores_filter=payload.cod_fornecedores,
            cod_editora_filter=payload.cod_editora,
            cod_ctr_filter=payload.cod_ctr,
            status_filter=payload.status_filter,
            omit_completed_items=payload.omit_completed_items,
            include_qv=payload.include_qv,
            multi_supplier_strategy=payload.multi_supplier_strategy,
            include_location_breakdown=False,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=_friendly_horus_error(exc, "exportar o levantamento em Excel"))

    wb = openpyxl.Workbook()
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=10)

    def _style_headers(ws, count: int):
        for idx in range(1, count + 1):
            c = ws.cell(row=1, column=idx)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center")

    def _autofit(ws):
        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(46, max(10, max_len + 3))

    if payload.export_scope != "SUPPLIER_DETAIL":
        ws_sup = wb.active
        ws_sup.title = "Resumo Fornecedores"
        sup_headers = [
            "Emp", "Filial", "Cód. Fornecedor", "Fornecedor", "CNPJ", "Contratos",
            "Último Acerto", "Itens c/ SPA", "Total Itens", "SCF", "SDE", "SCC", "SCE",
            "QV", "SPA (Sugerido)", "Valor Estimado (R$)", "Alertas Pend.",
        ]
        ws_sup.append(sup_headers)
        _style_headers(ws_sup, len(sup_headers))
        sup_rows = result["suppliers"]
        if payload.only_with_spa:
            sup_rows = [s for s in sup_rows if s["total_spa"] > 0]
        for s in sup_rows:
            ws_sup.append([
                s["cod_empresa"], s["cod_filial"], s["cod_fornecedor"], s["nom_fornecedor"], s["cnpj_fornecedor"],
                ", ".join(str(c) for c in s["contracts"]), s["last_settlement_date"] or "Sem registro",
                s["items_with_spa"], s["total_items"], s["total_scf"], s["total_sde"],
                s["total_scc"], s["total_sce"], s["total_qv"], s["total_spa"], s["total_value_spa"],
                s["pending_conference_items"],
            ])
        _autofit(ws_sup)
        ws_items = wb.create_sheet(title="Itens com Sugestao SPA")
    else:
        ws_items = wb.active
        ws_items.title = "Analitico Fornecedor"

    item_headers = [
        "Emp", "Filial", "Contrato", "Cód. Fornecedor", "Fornecedor", "Cód. Item", "ISBN", "Título", "Editora",
        "SCF", "SGC", "SCC (Clientes)", "SCE (Eventos)", "SDE (Estoque)", "SEP (Próprio)",
        "SPAG", "SPA (Sugerido)", "QV (Vendas)", "Vlr. Líquido (R$)", "Total SPA (R$)", "Alertas",
    ]
    ws_items.append(item_headers)
    _style_headers(ws_items, len(item_headers))

    export_items = result["items"]
    if payload.export_scope != "SUPPLIER_DETAIL" and payload.only_with_spa:
        export_items = [x for x in export_items if x["spa"] > 0]
    for it in export_items:
        ws_items.append([
            it["cod_empresa"], it["cod_filial"], it["cod_ctr"], it["cod_fornecedor"], it["nom_fornecedor"],
            it["cod_item"], it["isbn"], it["nom_item"], it["nom_editora"],
            it["scf"], it["sgc"], it["scc_clientes"], it["sce_eventos"], it["sde"], it["sep"],
            it["spag"], it["spa"], it["qv"], it["vlr_liquido"], it["vlr_total_spa"],
            " | ".join(it.get("alerts") or []),
        ])
    _autofit(ws_items)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    ts = datetime.now().strftime("%Y%m%d_%H%M")
    fname = (
        f"consignacao_fornecedor_{payload.cod_fornecedor}_{ts}.xlsx"
        if payload.export_scope == "SUPPLIER_DETAIL" and payload.cod_fornecedor
        else f"levantamento_consignacao_geral_{ts}.xlsx"
    )
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/batches")
def list_consignment_batches(
    company_id: Optional[int] = Query(None),
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Histórico de lotes validados / gravados / estornados de acertos de consignação com fornecedores."""
    cid, is_master = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)

    rows = (
        db.query(HorusSupplierConsignBatch)
        .filter(HorusSupplierConsignBatch.company_id == cid)
        .order_by(HorusSupplierConsignBatch.created_at.desc())
        .limit(limit)
        .all()
    )
    return {
        "batches": [
            {
                "id": b.id,
                "mode": b.mode,
                "status": b.status,
                "can_rollback": str(b.mode or "").startswith("HORUS_COMMIT_") and b.status in ("COMPLETED", "PARTIAL"),
                "user_name": b.user_name,
                "cod_empresa": b.cod_empresa,
                "cod_filial": b.cod_filial,
                "cod_fornecedor": b.cod_fornecedor,
                "nom_fornecedor": b.nom_fornecedor,
                "cod_ctr": b.cod_ctr,
                "total_suppliers": b.total_suppliers,
                "total_items": b.total_items,
                "total_qty_spa": b.total_qty_spa,
                "total_value_net": float(b.total_value_net or 0),
                "error_summary": b.error_summary,
                "created_at": b.created_at.isoformat() if b.created_at else None,
            }
            for b in rows
        ]
    }


@router.get("/batches/{batch_id}/export-excel")
def export_batch_excel(
    batch_id: int,
    company_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Baixa a planilha Excel oficial de conferência/acerto a partir de um lote auditado."""
    cid, is_master = _resolve_company_id(current_user, company_id)
    _assert_feature_access(db, cid, is_master)

    batch = (
        db.query(HorusSupplierConsignBatch)
        .filter(HorusSupplierConsignBatch.id == batch_id, HorusSupplierConsignBatch.company_id == cid)
        .first()
    )
    if not batch:
        raise HTTPException(status_code=404, detail="Lote de acerto não encontrado.")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Acerto Consignacao"

    headers = [
        "Emp", "Filial", "Contrato", "Cód. Fornecedor", "Fornecedor",
        "Cód. Item", "ISBN / Barras", "Título",
        "Saldo Real Contrato (SCF)", "Qtd. Solicitada", "Qtd. Confirmada (Acerto)",
        "Vlr. Líquido (R$)", "Total Acerto (R$)", "Status Validação", "Observação",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=10)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row in (batch.items_snapshot_json or []):
        qtd_conf = int(row.get("qtd_confirmada") or 0)
        vlr_liq = float(row.get("vlr_liquido") or 0)
        ws.append([
            row.get("cod_empresa"),
            row.get("cod_filial"),
            row.get("cod_ctr"),
            row.get("cod_fornecedor"),
            row.get("nom_fornecedor"),
            row.get("cod_item"),
            row.get("isbn"),
            row.get("nom_item"),
            row.get("saldo_real_horus"),
            row.get("qtd_solicitada"),
            qtd_conf,
            vlr_liq,
            round(qtd_conf * vlr_liq, 2),
            row.get("status"),
            row.get("mensagem"),
        ])

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(48, max(11, max_len + 3))

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"acerto_consignacao_lote_{batch.id}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Histórico de Acertos Mensais, Médias & Status Financeiro (Contas a Pagar) ──

_PT_MONTHS = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]


def _resolve_monthly_window(
    months: int = 6,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    today: Optional[date] = None,
) -> Tuple[date, date, List[str]]:
    ref_today = today or date.today()
    dt_from: Optional[date] = None
    dt_to: date = ref_today

    if date_from:
        try:
            dt_from = datetime.strptime(date_from[:10], "%Y-%m-%d").date()
        except Exception:
            dt_from = None
    if date_to:
        try:
            dt_to = datetime.strptime(date_to[:10], "%Y-%m-%d").date()
        except Exception:
            dt_to = ref_today

    if dt_from is None:
        m_clamped = max(1, min(36, int(months or 6)))
        total_m = (ref_today.year * 12 + (ref_today.month - 1)) - (m_clamped - 1)
        start_y, start_m0 = divmod(total_m, 12)
        dt_from = date(start_y, start_m0 + 1, 1)
        dt_to = ref_today
    else:
        if dt_from > dt_to:
            dt_from, dt_to = dt_to, dt_from
        # Limite de segurança de 36 meses
        if (dt_to - dt_from).days > 1100:
            dt_from = dt_to - timedelta(days=1100)

    month_keys: List[str] = []
    cur_y, cur_m = dt_from.year, dt_from.month
    end_idx = dt_to.year * 12 + dt_to.month
    while (cur_y * 12 + cur_m) <= end_idx:
        month_keys.append(f"{cur_y:04d}-{cur_m:02d}")
        if cur_m == 12:
            cur_y += 1
            cur_m = 1
        else:
            cur_m += 1
    return dt_from, dt_to, month_keys


def _format_month_label(ym: str) -> str:
    try:
        y_s, m_s = ym.split("-")
        m_idx = int(m_s) - 1
        return f"{_PT_MONTHS[m_idx]}/{y_s}"
    except Exception:
        return ym


def _classify_settlement_payment(
    qtd_titulos: int,
    qtd_pagos: int,
    qtd_vencidos: int,
    valor_pago: float,
    valor_aberto: float,
    valor_vencido: float,
) -> Tuple[str, str]:
    if qtd_titulos <= 0:
        return "SEM_TITULO", "Sem título CP"
    if valor_aberto <= 0.01 and (qtd_pagos > 0 or valor_pago > 0.01):
        return "PAGO", "Pago"
    if valor_pago > 0.01 and valor_aberto > 0.01:
        if qtd_vencidos > 0 or valor_vencido > 0.01:
            return "PARCIAL", f"Parcial ({qtd_pagos}/{qtd_titulos} • c/ vencido)"
        return "PARCIAL", f"Parcial ({qtd_pagos}/{qtd_titulos})"
    if valor_vencido > 0.01 or qtd_vencidos > 0:
        return "VENCIDO", "Vencido"
    return "ABERTO", "A Vencer"


def _run_monthly_history_engine(
    sql_client: HorusSQLClient,
    contract_pairs: List[Tuple[int, int]],
    cod_fornecedores: Optional[List[int]] = None,
    cod_ctr: Optional[int] = None,
    months: int = 6,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    payment_status_filter: Optional[str] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Motor somente-leitura (WITH NOLOCK) de histórico mensal de acertos de consignação com fornecedores:
    cruza NF_ENTRADA (ECOMPRA de acerto) x LANCTOS_CPAGAR_GERAL (status Pago / Parcial / A Vencer / Vencido)
    para entregar visão de valores mensais, médias do período e situação de pagamento.
    """
    dt_from, dt_to, month_keys = _resolve_monthly_window(months=months, date_from=date_from, date_to=date_to, today=today)
    dt_from_str = dt_from.strftime("%Y-%m-%d 00:00:00")
    dt_to_str = (dt_to + timedelta(days=1)).strftime("%Y-%m-%d 00:00:00")

    where_pairs = _format_pair_where(contract_pairs, "NE")
    extra_clauses: List[str] = []
    q_params: List[Any] = [dt_from_str, dt_to_str]

    if cod_fornecedores:
        clean_forns = sorted({int(x) for x in cod_fornecedores if int(x) > 0})
        if clean_forns:
            extra_clauses.append(f"NE.COD_FORNECEDOR IN ({', '.join(str(x) for x in clean_forns)})")
    if cod_ctr and int(cod_ctr) > 0:
        extra_clauses.append("NE.COD_CTR = %s")
        q_params.append(int(cod_ctr))

    extra_sql = (" AND " + " AND ".join(extra_clauses)) if extra_clauses else ""

    raw_rows = sql_client.query(
        f"""
        SELECT
            NE.COD_EMPRESA,
            NE.COD_FILIAL,
            NE.COD_NF_ENTRADA,
            CAST(RTRIM(LTRIM(ISNULL(CAST(NE.NRO_NOTA_FISCAL AS VARCHAR(40)), CAST(NE.COD_NF_ENTRADA AS VARCHAR(40))))) AS NVARCHAR(40)) AS NRO_NF,
            CAST(COALESCE(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) AS DATE) AS DATA_ACERTO,
            ISNULL(NE.COD_FORNECEDOR, 0) AS COD_FORNECEDOR,
            ISNULL(NE.COD_CTR, 0) AS COD_CTR,
            ISNULL(NE.COD_PEDIDO, 0) AS COD_PEDIDO,
            CAST(ISNULL(NE.VLR_LIQUIDO_NF, 0) AS FLOAT) AS VALOR_NF,
            CAST(RTRIM(LTRIM(ISNULL(PF.DESC_PARAM_FISCAL, ''))) AS NVARCHAR(160)) AS DESC_OPERACAO,
            ISNULL(F.NOM_FORNECEDOR, N'') AS NOM_FORNECEDOR,
            ISNULL(IT.QTD_EXEMPLARES, 0) AS QTD_EXEMPLARES,
            ISNULL(CP.QTD_TITULOS, 0) AS QTD_TITULOS,
            ISNULL(CP.QTD_PAGOS, 0) AS QTD_PAGOS,
            ISNULL(CP.QTD_ABERTOS, 0) AS QTD_ABERTOS,
            ISNULL(CP.QTD_VENCIDOS, 0) AS QTD_VENCIDOS,
            CAST(ISNULL(CP.VLR_TITULOS_TOTAL, 0) AS FLOAT) AS VLR_TITULOS_TOTAL,
            CAST(ISNULL(CP.VLR_PAGO, 0) AS FLOAT) AS VLR_PAGO,
            CAST(ISNULL(CP.VLR_ABERTO, 0) AS FLOAT) AS VLR_ABERTO,
            CAST(ISNULL(CP.VLR_VENCIDO, 0) AS FLOAT) AS VLR_VENCIDO,
            CP.MIN_VENC_ABERTO,
            CP.MAX_DAT_PAGTO
        FROM NF_ENTRADA NE WITH (NOLOCK)
        INNER JOIN PARAMETROS_FISCAIS PF WITH (NOLOCK)
            ON PF.COD_EMPRESA = NE.COD_EMPRESA
           AND PF.COD_FILIAL = NE.COD_FILIAL
           AND PF.COD_PARAM_FISCAL = NE.COD_PARAM_FISCAL
        LEFT JOIN TPO_MOVIMENTACAO TM WITH (NOLOCK)
            ON TM.COD_MOVTO = PF.COD_MOVTO
        OUTER APPLY (
            SELECT TOP 1
                CAST(RTRIM(LTRIM(ISNULL(FG.NOM_FORNECEDOR, FG.NOM_FANTASIA))) AS NVARCHAR(250)) AS NOM_FORNECEDOR
            FROM FORNECEDORES_GERAL FG WITH (NOLOCK)
            WHERE FG.COD_EMPRESA = NE.COD_EMPRESA
              AND FG.COD_FILIAL = NE.COD_FILIAL
              AND FG.COD_FORNECEDOR = NE.COD_FORNECEDOR
              AND (NE.COD_GRP_FORNECEDOR IS NULL OR FG.COD_GRP_FORNECEDOR = NE.COD_GRP_FORNECEDOR)
        ) F
        OUTER APPLY (
            SELECT SUM(ISNULL(INF.QTD_ITENS, 0)) AS QTD_EXEMPLARES
            FROM ITENS_NOTAS_FISCAIS INF WITH (NOLOCK)
            WHERE INF.COD_EMPRESA = NE.COD_EMPRESA
              AND INF.COD_FILIAL = NE.COD_FILIAL
              AND INF.COD_NF_ENTRADA = NE.COD_NF_ENTRADA
        ) IT
        OUTER APPLY (
            SELECT
                COUNT(*) AS QTD_TITULOS,
                SUM(CASE WHEN LP.STA_LANCTO_CPAGAR = 'PG' THEN 1 ELSE 0 END) AS QTD_PAGOS,
                SUM(CASE WHEN LP.STA_LANCTO_CPAGAR = 'AB' THEN 1 ELSE 0 END) AS QTD_ABERTOS,
                SUM(CASE WHEN LP.STA_LANCTO_CPAGAR = 'AB' AND LP.DAT_VENC_CPAGAR < CAST(GETDATE() AS DATE) THEN 1 ELSE 0 END) AS QTD_VENCIDOS,
                SUM(ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0))) AS VLR_TITULOS_TOTAL,
                SUM(
                    CASE
                        WHEN LP.STA_LANCTO_CPAGAR = 'PG'
                            THEN ISNULL(LP.VLR_LANCTO_PAGO, ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)))
                        ELSE ISNULL(LP.VLR_LANCTO_PAGO, 0)
                    END
                ) AS VLR_PAGO,
                SUM(
                    CASE
                        WHEN LP.STA_LANCTO_CPAGAR = 'AB' THEN
                            CASE
                                WHEN ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(LP.VLR_LANCTO_PAGO, 0) > 0
                                    THEN ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(LP.VLR_LANCTO_PAGO, 0)
                                ELSE ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0))
                            END
                        ELSE 0
                    END
                ) AS VLR_ABERTO,
                SUM(
                    CASE
                        WHEN LP.STA_LANCTO_CPAGAR = 'AB' AND LP.DAT_VENC_CPAGAR < CAST(GETDATE() AS DATE) THEN
                            CASE
                                WHEN ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(LP.VLR_LANCTO_PAGO, 0) > 0
                                    THEN ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0)) - ISNULL(LP.VLR_LANCTO_PAGO, 0)
                                ELSE ISNULL(LP.VLR_LANCTO_TOTAL, ISNULL(LP.VLR_LANCTO_CPAGAR, 0))
                            END
                        ELSE 0
                    END
                ) AS VLR_VENCIDO,
                MIN(CASE WHEN LP.STA_LANCTO_CPAGAR = 'AB' THEN CAST(LP.DAT_VENC_CPAGAR AS DATE) ELSE NULL END) AS MIN_VENC_ABERTO,
                MAX(CASE WHEN LP.STA_LANCTO_CPAGAR = 'PG' THEN CAST(LP.DAT_PAGTO_CPAGAR AS DATE) ELSE NULL END) AS MAX_DAT_PAGTO
            FROM LANCTOS_CPAGAR_GERAL LP WITH (NOLOCK)
            WHERE LP.COD_EMPRESA = NE.COD_EMPRESA
              AND LP.COD_FILIAL = NE.COD_FILIAL
              AND LP.COD_NF_ENTRADA = NE.COD_NF_ENTRADA
              AND ISNULL(LP.STA_LANCTO_CPAGAR, '') NOT IN ('C', 'CA', 'CAN')
        ) CP
        WHERE {where_pairs}
          AND ISNULL(NE.SIT_NF, '') = 'FE'
          AND RTRIM(LTRIM(ISNULL(PF.IDENTIFICADOR, ''))) = 'ECOMPRA'
          AND (ISNULL(NE.COD_CTR, 0) > 0 OR ISNULL(TM.MOV_ESTOQUE, 'S') = 'N')
          AND COALESCE(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) >= %s
          AND COALESCE(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) < %s
          {extra_sql}
        ORDER BY COALESCE(NE.DAT_RECEPCAO_NF, NE.DAT_EMISSAO_NF) DESC, NE.COD_NF_ENTRADA DESC
        """,
        tuple(q_params),
        max_rows=10000,
    )

    status_filter_up = (payment_status_filter or "ALL").strip().upper()
    settlements: List[Dict[str, Any]] = []

    for r in raw_rows:
        dt_raw = r.get("DATA_ACERTO")
        if isinstance(dt_raw, datetime):
            dt_iso = dt_raw.date().isoformat()
        elif isinstance(dt_raw, date):
            dt_iso = dt_raw.isoformat()
        else:
            dt_iso = str(dt_raw or "")[:10]
        m_key = dt_iso[:7] if len(dt_iso) >= 7 else ""

        qtd_tit = _parse_int(r.get("QTD_TITULOS"))
        qtd_pg = _parse_int(r.get("QTD_PAGOS"))
        qtd_venc = _parse_int(r.get("QTD_VENCIDOS"))
        vlr_nf = round(_parse_float(r.get("VALOR_NF")), 2)
        vlr_pago = round(max(0.0, _parse_float(r.get("VLR_PAGO"))), 2)
        vlr_aberto = round(max(0.0, _parse_float(r.get("VLR_ABERTO"))), 2)
        vlr_vencido = round(max(0.0, _parse_float(r.get("VLR_VENCIDO"))), 2)
        vlr_a_vencer = round(max(0.0, vlr_aberto - vlr_vencido), 2)

        p_status, p_label = _classify_settlement_payment(
            qtd_titulos=qtd_tit,
            qtd_pagos=qtd_pg,
            qtd_vencidos=qtd_venc,
            valor_pago=vlr_pago,
            valor_aberto=vlr_aberto,
            valor_vencido=vlr_vencido,
        )

        if status_filter_up and status_filter_up != "ALL":
            if status_filter_up == "NAO_PAGO":
                if p_status not in ("ABERTO", "VENCIDO", "PARCIAL"):
                    continue
            elif p_status != status_filter_up:
                continue

        min_venc = r.get("MIN_VENC_ABERTO")
        max_pg = r.get("MAX_DAT_PAGTO")
        cod_forn = _parse_int(r.get("COD_FORNECEDOR"))
        nom_forn = _clean_str(r.get("NOM_FORNECEDOR")) or f"Fornecedor #{cod_forn}"

        settlements.append({
            "cod_empresa": _parse_int(r.get("COD_EMPRESA")),
            "cod_filial": _parse_int(r.get("COD_FILIAL")),
            "cod_nf_entrada": _parse_int(r.get("COD_NF_ENTRADA")),
            "nro_nf": _clean_str(r.get("NRO_NF")) or str(_parse_int(r.get("COD_NF_ENTRADA"))),
            "data_acerto": dt_iso,
            "month_key": m_key,
            "month_label": _format_month_label(m_key),
            "cod_fornecedor": cod_forn,
            "nom_fornecedor": nom_forn,
            "cod_ctr": _parse_int(r.get("COD_CTR")),
            "cod_pedido": _parse_int(r.get("COD_PEDIDO")),
            "desc_operacao": _clean_str(r.get("DESC_OPERACAO")),
            "qtd_exemplares": _parse_int(r.get("QTD_EXEMPLARES")),
            "valor_nf": vlr_nf,
            "qtd_titulos": qtd_tit,
            "qtd_pagos": qtd_pg,
            "qtd_vencidos": qtd_venc,
            "valor_pago": vlr_pago,
            "valor_aberto": vlr_aberto,
            "valor_vencido": vlr_vencido,
            "valor_a_vencer": vlr_a_vencer,
            "proximo_vencimento": min_venc.isoformat()[:10] if isinstance(min_venc, (datetime, date)) else None,
            "ultima_data_pagto": max_pg.isoformat()[:10] if isinstance(max_pg, (datetime, date)) else None,
            "payment_status": p_status,
            "payment_label": p_label,
        })

    # Inicializar todos os meses do período (inclusive meses com R$ 0,00 para média real!)
    monthly_map: Dict[str, Dict[str, Any]] = {}
    monthly_suppliers_seen: Dict[str, set] = {}
    for mk in month_keys:
        monthly_map[mk] = {
            "month_key": mk,
            "month_label": _format_month_label(mk),
            "qtd_nfs": 0,
            "qtd_fornecedores": 0,
            "total_exemplares": 0,
            "valor_total": 0.0,
            "valor_pago": 0.0,
            "valor_a_vencer": 0.0,
            "valor_vencido": 0.0,
            "valor_aberto": 0.0,
            "valor_sem_titulo": 0.0,
            "pct_pago": 0.0,
            "payment_status": "SEM_MOVIMENTO",
            "payment_label": "Sem acerto",
            "vs_media_pct": 0.0,
        }
        monthly_suppliers_seen[mk] = set()

    supplier_map: Dict[Tuple[int, int, int], Dict[str, Any]] = {}
    supplier_months_seen: Dict[Tuple[int, int, int], set] = {}

    total_acertado = 0.0
    total_pago = 0.0
    total_aberto = 0.0
    total_vencido = 0.0
    total_a_vencer = 0.0
    total_sem_titulo = 0.0
    total_exemplares = 0
    all_forn_seen = set()

    for s in settlements:
        mk = s["month_key"]
        if mk not in monthly_map and mk:
            monthly_map[mk] = {
                "month_key": mk,
                "month_label": _format_month_label(mk),
                "qtd_nfs": 0,
                "qtd_fornecedores": 0,
                "total_exemplares": 0,
                "valor_total": 0.0,
                "valor_pago": 0.0,
                "valor_a_vencer": 0.0,
                "valor_vencido": 0.0,
                "valor_aberto": 0.0,
                "valor_sem_titulo": 0.0,
                "pct_pago": 0.0,
                "payment_status": "SEM_MOVIMENTO",
                "payment_label": "Sem acerto",
                "vs_media_pct": 0.0,
            }
            monthly_suppliers_seen[mk] = set()

        sem_tit_val = s["valor_nf"] if s["payment_status"] == "SEM_TITULO" else 0.0
        total_acertado += s["valor_nf"]
        total_pago += s["valor_pago"]
        total_aberto += s["valor_aberto"]
        total_vencido += s["valor_vencido"]
        total_a_vencer += s["valor_a_vencer"]
        total_sem_titulo += sem_tit_val
        total_exemplares += s["qtd_exemplares"]
        all_forn_seen.add((s["cod_empresa"], s["cod_filial"], s["cod_fornecedor"]))

        if mk in monthly_map:
            mb = monthly_map[mk]
            mb["qtd_nfs"] += 1
            mb["total_exemplares"] += s["qtd_exemplares"]
            mb["valor_total"] = round(mb["valor_total"] + s["valor_nf"], 2)
            mb["valor_pago"] = round(mb["valor_pago"] + s["valor_pago"], 2)
            mb["valor_a_vencer"] = round(mb["valor_a_vencer"] + s["valor_a_vencer"], 2)
            mb["valor_vencido"] = round(mb["valor_vencido"] + s["valor_vencido"], 2)
            mb["valor_aberto"] = round(mb["valor_aberto"] + s["valor_aberto"], 2)
            mb["valor_sem_titulo"] = round(mb["valor_sem_titulo"] + sem_tit_val, 2)
            monthly_suppliers_seen[mk].add((s["cod_empresa"], s["cod_filial"], s["cod_fornecedor"]))
            mb["qtd_fornecedores"] = len(monthly_suppliers_seen[mk])

        skey = (s["cod_empresa"], s["cod_filial"], s["cod_fornecedor"])
        if skey not in supplier_map:
            supplier_map[skey] = {
                "cod_empresa": s["cod_empresa"],
                "cod_filial": s["cod_filial"],
                "cod_fornecedor": s["cod_fornecedor"],
                "nom_fornecedor": s["nom_fornecedor"],
                "qtd_nfs": 0,
                "meses_ativos": 0,
                "total_exemplares": 0,
                "valor_total": 0.0,
                "media_mensal_periodo": 0.0,
                "media_mensal_ativa": 0.0,
                "valor_pago": 0.0,
                "valor_aberto": 0.0,
                "valor_vencido": 0.0,
                "valor_a_vencer": 0.0,
                "pct_pago": 0.0,
                "payment_status": "SEM_TITULO",
                "payment_label": "Sem título CP",
                "ultima_nf_data": s["data_acerto"],
            }
            supplier_months_seen[skey] = set()

        sb = supplier_map[skey]
        sb["qtd_nfs"] += 1
        sb["total_exemplares"] += s["qtd_exemplares"]
        sb["valor_total"] = round(sb["valor_total"] + s["valor_nf"], 2)
        sb["valor_pago"] = round(sb["valor_pago"] + s["valor_pago"], 2)
        sb["valor_aberto"] = round(sb["valor_aberto"] + s["valor_aberto"], 2)
        sb["valor_vencido"] = round(sb["valor_vencido"] + s["valor_vencido"], 2)
        sb["valor_a_vencer"] = round(sb["valor_a_vencer"] + s["valor_a_vencer"], 2)
        if mk:
            supplier_months_seen[skey].add(mk)
            sb["meses_ativos"] = len(supplier_months_seen[skey])
        if s["data_acerto"] and (not sb["ultima_nf_data"] or s["data_acerto"] > sb["ultima_nf_data"]):
            sb["ultima_nf_data"] = s["data_acerto"]

    months_count = max(1, len(monthly_map))
    meses_com_acerto = sum(1 for mb in monthly_map.values() if mb["qtd_nfs"] > 0)
    media_mensal_periodo = round(total_acertado / months_count, 2)
    media_mensal_com_acerto = round(total_acertado / meses_com_acerto, 2) if meses_com_acerto > 0 else 0.0
    media_por_nf = round(total_acertado / len(settlements), 2) if settlements else 0.0
    media_exemplares_mes = round(total_exemplares / months_count, 1)

    total_com_titulo = total_pago + total_aberto
    pct_pago_geral = round((total_pago / total_com_titulo) * 100.0, 1) if total_com_titulo > 0.01 else 0.0

    def _agg_status(v_total: float, v_pago: float, v_aberto: float, v_vencido: float, qtd_nfs: int) -> Tuple[str, str, float]:
        if qtd_nfs <= 0:
            return "SEM_MOVIMENTO", "Sem acerto", 0.0
        base_fin = v_pago + v_aberto
        pct = round((v_pago / base_fin) * 100.0, 1) if base_fin > 0.01 else 0.0
        if base_fin <= 0.01:
            return "SEM_TITULO", "Sem título CP", 0.0
        if v_aberto <= 0.01 and v_pago > 0.01:
            return "PAGO", "Pago", 100.0
        if v_pago > 0.01 and v_aberto > 0.01:
            return "PARCIAL", ("Parcial (c/ vencido)" if v_vencido > 0.01 else "Parcial"), pct
        if v_vencido > 0.01:
            return "VENCIDO", "Vencido", pct
        return "ABERTO", "A Vencer", pct

    monthly_list: List[Dict[str, Any]] = []
    for mk in sorted(monthly_map.keys()):
        mb = monthly_map[mk]
        st_code, st_lbl, pct_pg = _agg_status(
            mb["valor_total"], mb["valor_pago"], mb["valor_aberto"], mb["valor_vencido"], mb["qtd_nfs"]
        )
        mb["payment_status"] = st_code
        mb["payment_label"] = st_lbl
        mb["pct_pago"] = pct_pg
        mb["vs_media_pct"] = (
            round(((mb["valor_total"] - media_mensal_periodo) / media_mensal_periodo) * 100.0, 1)
            if media_mensal_periodo > 0.01
            else 0.0
        )
        monthly_list.append(mb)

    by_supplier_list: List[Dict[str, Any]] = []
    for sb in supplier_map.values():
        st_code, st_lbl, pct_pg = _agg_status(
            sb["valor_total"], sb["valor_pago"], sb["valor_aberto"], sb["valor_vencido"], sb["qtd_nfs"]
        )
        sb["payment_status"] = st_code
        sb["payment_label"] = st_lbl
        sb["pct_pago"] = pct_pg
        sb["media_mensal_periodo"] = round(sb["valor_total"] / months_count, 2)
        sb["media_mensal_ativa"] = round(sb["valor_total"] / max(1, sb["meses_ativos"]), 2)
        by_supplier_list.append(sb)

    by_supplier_list.sort(key=lambda x: (-x["valor_total"], x["nom_fornecedor"]))

    return {
        "period": {
            "date_from": dt_from.isoformat(),
            "date_to": dt_to.isoformat(),
            "months_count": months_count,
            "meses_com_acerto": meses_com_acerto,
        },
        "kpis": {
            "total_acertado": round(total_acertado, 2),
            "media_mensal_periodo": media_mensal_periodo,
            "media_mensal_com_acerto": media_mensal_com_acerto,
            "media_por_nf": media_por_nf,
            "total_exemplares": total_exemplares,
            "media_exemplares_mes": media_exemplares_mes,
            "total_nfs": len(settlements),
            "total_fornecedores": len(all_forn_seen),
            "total_pago": round(total_pago, 2),
            "total_aberto": round(total_aberto, 2),
            "total_vencido": round(total_vencido, 2),
            "total_a_vencer": round(total_a_vencer, 2),
            "total_sem_titulo": round(total_sem_titulo, 2),
            "pct_pago": pct_pago_geral,
        },
        "monthly": monthly_list,
        "by_supplier": by_supplier_list,
        "settlements": settlements,
    }


@router.post("/monthly-history")
def get_monthly_settlement_history(
    payload: MonthlyHistoryRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Histórico mensal de acertos de consignação com fornecedores (3m, 6m, 1 ano, 2 anos ou personalizado),
    trazendo valores por mês, média do período e status real de quitação no Contas a Pagar do Horus.
    """
    cid, is_master = _resolve_company_id(current_user, payload.company_id)
    _assert_feature_access(db, cid, is_master)

    contract_pairs, _ = _resolve_effective_scopes(db, cid, payload.contract_branches, [])
    try:
        sql_client = HorusSQLClient(db, cid)
        return _run_monthly_history_engine(
            sql_client=sql_client,
            contract_pairs=contract_pairs,
            cod_fornecedores=payload.cod_fornecedores,
            cod_ctr=payload.cod_ctr,
            months=payload.months,
            date_from=payload.date_from,
            date_to=payload.date_to,
            payment_status_filter=payload.payment_status_filter,
        )
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("[HorusSupplierConsign] Erro no histórico mensal de acertos (company=%s): %s", cid, exc)
        raise HTTPException(
            status_code=502,
            detail=_friendly_horus_error(exc, "consultar o histórico mensal de acertos e status de pagamento"),
        )


@router.post("/export-monthly-excel")
def export_monthly_settlement_excel(
    payload: MonthlyHistoryRequest,
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
):
    """Exporta em Excel (.xlsx) o histórico mensal de acertos, resumo por fornecedor e notas fiscais com status de pagamento."""
    cid, is_master = _resolve_company_id(current_user, payload.company_id)
    _assert_feature_access(db, cid, is_master)

    contract_pairs, _ = _resolve_effective_scopes(db, cid, payload.contract_branches, [])
    try:
        sql_client = HorusSQLClient(db, cid)
        data = _run_monthly_history_engine(
            sql_client=sql_client,
            contract_pairs=contract_pairs,
            cod_fornecedores=payload.cod_fornecedores,
            cod_ctr=payload.cod_ctr,
            months=payload.months,
            date_from=payload.date_from,
            date_to=payload.date_to,
            payment_status_filter=payload.payment_status_filter,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=_friendly_horus_error(exc, "exportar o histórico mensal em Excel"))

    wb = openpyxl.Workbook()
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=10)

    def _style_sheet(ws, headers: List[str]):
        ws.append(headers)
        for idx in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=idx)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center")

    def _autofit(ws):
        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(46, max(11, max_len + 3))

    # Aba 1: Resumo Mensal
    ws_m = wb.active
    ws_m.title = "Resumo Mensal"
    _style_sheet(ws_m, [
        "Mês", "Qtd. NFs", "Fornecedores", "Exemplares", "Valor Acertado (R$)",
        "vs. Média (%)", "Valor Pago (R$)", "A Vencer (R$)", "Vencido (R$)", "% Pago", "Status",
    ])
    for m in data["monthly"]:
        ws_m.append([
            m["month_label"], m["qtd_nfs"], m["qtd_fornecedores"], m["total_exemplares"],
            m["valor_total"], m["vs_media_pct"], m["valor_pago"], m["valor_a_vencer"],
            m["valor_vencido"], m["pct_pago"], m["payment_label"],
        ])
    k = data["kpis"]
    ws_m.append([])
    ws_m.append([
        "MÉDIA MENSAL PERÍODO", "", "", k["media_exemplares_mes"], k["media_mensal_periodo"],
        "", "", "", "", k["pct_pago"], f"{data['period']['months_count']} meses",
    ])
    ws_m.append([
        "TOTAL DO PERÍODO", k["total_nfs"], k["total_fornecedores"], k["total_exemplares"],
        k["total_acertado"], "", k["total_pago"], k["total_a_vencer"], k["total_vencido"], k["pct_pago"], "",
    ])
    _autofit(ws_m)

    # Aba 2: Por Fornecedor
    ws_s = wb.create_sheet(title="Por Fornecedor")
    _style_sheet(ws_s, [
        "Emp", "Filial", "Cód. Fornecedor", "Fornecedor", "Qtd. NFs", "Meses c/ Acerto",
        "Exemplares", "Total Período (R$)", "Média Mensal (R$)", "Pago (R$)",
        "Aberto (R$)", "Vencido (R$)", "% Pago", "Status", "Último Acerto",
    ])
    for s in data["by_supplier"]:
        ws_s.append([
            s["cod_empresa"], s["cod_filial"], s["cod_fornecedor"], s["nom_fornecedor"],
            s["qtd_nfs"], s["meses_ativos"], s["total_exemplares"], s["valor_total"],
            s["media_mensal_periodo"], s["valor_pago"], s["valor_aberto"], s["valor_vencido"],
            s["pct_pago"], s["payment_label"], s["ultima_nf_data"] or "",
        ])
    _autofit(ws_s)

    # Aba 3: Notas Fiscais
    ws_n = wb.create_sheet(title="Notas Fiscais")
    _style_sheet(ws_n, [
        "Data", "Mês", "Emp", "Filial", "Nº NF", "Cód. Fornecedor", "Fornecedor", "Contrato",
        "Exemplares", "Valor NF (R$)", "Parcelas Pagas", "Total Parcelas",
        "Pago (R$)", "Aberto (R$)", "Vencido (R$)", "Próx. Vencimento", "Últ. Pagamento", "Status",
    ])
    for it in data["settlements"]:
        ws_n.append([
            it["data_acerto"], it["month_label"], it["cod_empresa"], it["cod_filial"], it["nro_nf"],
            it["cod_fornecedor"], it["nom_fornecedor"], it["cod_ctr"] or "",
            it["qtd_exemplares"], it["valor_nf"], it["qtd_pagos"], it["qtd_titulos"],
            it["valor_pago"], it["valor_aberto"], it["valor_vencido"],
            it["proximo_vencimento"] or "", it["ultima_data_pagto"] or "", it["payment_label"],
        ])
    _autofit(ws_n)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    ts = datetime.now().strftime("%Y%m%d_%H%M")
    fname = f"acertos_mensais_consignacao_{ts}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
