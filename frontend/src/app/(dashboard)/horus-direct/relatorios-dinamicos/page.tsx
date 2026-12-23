'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  BarChart3,
  BookmarkCheck,
  Building2,
  Calendar,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  Columns3,
  Copy,
  DatabaseZap,
  Download,
  FileSpreadsheet,
  FileText,
  Filter,
  Info,
  Layers,
  Loader2,
  Package,
  Play,
  Plus,
  Receipt,
  RotateCcw,
  Save,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import { getToken, getUser } from '@/lib/auth';
import { CurrencyInput } from '@/components/CurrencyInput';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

// ── Tipos Multi-Domínio ──────────────────────────────────────────────────────
type DatasetId =
  | 'estoque_produtos'
  | 'vendas_faturamento'
  | 'notas_fiscais'
  | 'fornecedores_cadastro'
  | 'clientes_cnpj'
  | 'financeiro_receber'
  | 'financeiro_pagar'
  | 'fluxo_caixa';

type FieldType = 'text' | 'code' | 'integer' | 'decimal' | 'currency' | 'percent' | 'date';
type FilterOperator = 'contains' | 'eq' | 'neq' | 'gt' | 'gte' | 'lt' | 'lte';

interface FieldMeta {
  key: string;
  label: string;
  group: string;
  type: FieldType;
  align: 'left' | 'right' | 'center';
  filterable: boolean;
  sortable: boolean;
  default_visible: boolean;
  modes: string[];
  enum_options?: { value: string; label: string }[];
}

interface DatasetCatalog {
  id: DatasetId;
  label: string;
  short_label: string;
  description: string;
  requires_date_range: boolean;
  supports_date_range: boolean;
  supports_branches: boolean;
  supports_drilldown?: boolean;
  supports_chart?: boolean;
  default_group_by: string;
  default_spec: ReportSpec;
  fields: FieldMeta[];
  group_modes: { id: string; label: string; description: string }[];
  default_columns_by_group: Record<string, string[]>;
}

interface InvoiceDetailData {
  header: {
    tipo_nota: 'EMITIDA' | 'RECEBIDA';
    cod_nf: number;
    nro_nf: string;
    serie: string;
    filial_nome: string;
    data_emissao: string;
    data_recepcao: string;
    situacao_nf: string;
    identificador_fiscal: string;
    operacao_fiscal: string;
    parametro_fiscal: string;
    cfop: string;
    tipo_parceiro: string;
    cod_parceiro: number;
    parceiro_nome: string;
    parceiro_documento: string;
    volume_nf: number;
    peso_bruto: number;
    valor_bruto: number;
    valor_desconto: number;
    valor_frete: number;
    valor_liquido: number;
    cod_pedido: number;
    chave_nfe: string;
    observacao: string;
  };
  financial: {
    gerou_financeiro: boolean;
    tipo_financeiro: string;
    qtd_titulos: number;
    valor_total: number;
    valor_pago: number;
    saldo_aberto: number;
    titles: {
      nro_lancamento: number;
      parcela_doc: string;
      status_titulo: string;
      data_vencimento: string;
      data_pagamento: string;
      valor_original: number;
      valor_liquido: number;
      valor_pago: number;
      saldo_aberto: number;
    }[];
  };
  items: {
    cod_item: number;
    isbn: string;
    titulo: string;
    editora: string;
    cfop: string;
    quantidade: number;
    valor_bruto_unit: number;
    valor_liquido_unit: number;
    desconto_pct: number;
    valor_total_bruto: number;
    valor_total_liquido: number;
  }[];
  items_summary: {
    qtd_skus: number;
    qtd_exemplares: number;
    total_bruto: number;
    total_liquido: number;
  };
}

interface BranchOption {
  id: number;
  nome: string;
  cnpj: string;
  label: string;
}

interface ReportFilter {
  field: string;
  operator: FilterOperator;
  value: string | number;
}

interface ReportSpec {
  dataset_id: DatasetId;
  group_by: string;
  branch_ids: number[];
  date_from?: string | null;
  date_to?: string | null;
  columns: string[];
  filters: ReportFilter[];
  sort_by: string;
  sort_dir: 'ASC' | 'DESC';
  limit: number;
}

interface SystemPreset {
  code: string;
  name: string;
  description: string;
  spec: ReportSpec;
}

interface SavedTemplate {
  id: number;
  name: string;
  description: string;
  dataset_id: string;
  spec: ReportSpec;
  is_shared: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

interface QuotaStatus {
  gemini_configured: boolean;
  model: string;
  global_used: number;
  global_limit: number;
  seller_used: number;
  seller_limit: number;
  usage_pct: number;
  warning_80: boolean;
  blocked: boolean;
  status_message: string | null;
  resets_at: string;
}

interface GuidedOption {
  id: string;
  label: string;
  badge?: string;
  step:
    | 'branches'
    | 'stock_scope'
    | 'grouping'
    | 'publisher_scope'
    | 'genre_scope'
    | 'sorting'
    | 'date_range'
    | 'fiscal_scope'
    | 'invoice_direction'
    | 'invoice_operation'
    | 'invoice_search'
    | 'client_scope'
    | 'fin_status'
    | 'cashflow_origin'
    | 'entity_filter';
  value: any;
}

interface GuidedQuestion {
  step: GuidedOption['step'];
  question: string;
  helper?: string;
  allow_text_input?: boolean;
  allow_date_range_input?: boolean;
  text_placeholder?: string;
  options: GuidedOption[];
}

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  provider?: string;
  notice?: string | null;
}

interface KpiCard {
  title: string;
  value: number;
  type: 'integer' | 'currency' | 'percent';
  sub_label?: string | null;
  sub_value?: number | null;
  sub_type?: 'integer' | 'currency' | 'percent' | null;
}

interface ExecutionResult {
  spec: ReportSpec;
  columns: FieldMeta[];
  rows: Record<string, any>[];
  page: number;
  page_size: number;
  total_rows: number;
  total_pages: number;
  kpi_cards: KpiCard[];
  applied_rule: {
    duration_ms: number;
    executed_at_brt: string;
    tables_used: string[];
    branches_used: string[];
    uses_local_stock: boolean;
    pagination_mode?: string | null;
    sql_preview?: string | null;
  };
}

interface ErrorGuide {
  title: string;
  message: string;
  possible_causes: string[];
  suggested_actions: string[];
  technical_detail?: string;
}

interface ExportJobState {
  job_id: string;
  dataset_id: string;
  dataset_label: string;
  format: 'xlsx' | 'csv';
  status: 'running' | 'completed' | 'error' | 'cancelled';
  stage: string;
  stage_label: string;
  percent: number;
  rows_processed: number;
  total_rows: number;
  completed_safely: boolean;
  filename: string;
  file_size_bytes: number;
  elapsed_seconds: number;
  error_message?: string | null;
  error_guide?: ErrorGuide | null;
}

const ACTIVE_EXPORT_JOB_KEY = 'horus_dynamic_reports_active_export_job';

function formatFileSize(bytes: number): string {
  if (!bytes || bytes <= 0) return '';
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1).replace('.', ',')} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

function buildClientErrorGuide(
  rawMsg: string,
  context: 'consulta' | 'exportacao_xlsx' | 'exportacao_csv',
  httpStatus?: number
): ErrorGuide {
  const low = String(rawMsg || '').toLowerCase();
  const isNetworkOrTimeout =
    low.includes('failed to fetch') ||
    low.includes('networkerror') ||
    low.includes('network') ||
    low.includes('load failed') ||
    low.includes('aborted') ||
    httpStatus === 504 ||
    httpStatus === 502 ||
    httpStatus === 503;

  if (httpStatus === 401) {
    return {
      title: 'Sua sessão expirou',
      message: 'Por segurança, o acesso ao sistema expirou antes de concluir a operação.',
      possible_causes: ['Tempo prolongado de inatividade ou login encerrado em outra aba.'],
      suggested_actions: [
        'Faça login novamente e repita a geração/exportação do relatório.',
      ],
    };
  }

  if (httpStatus === 403) {
    return {
      title: 'Permissão insuficiente para este relatório ou filial',
      message: rawMsg || 'Seu usuário não possui permissão para consultar este assunto ou filial.',
      possible_causes: [
        'O assunto ou filial selecionada está restrito no perfil de permissões do seu usuário.',
      ],
      suggested_actions: [
        'Selecione apenas as filiais liberadas para o seu perfil na aba Colunas & Filtros (Alt+2).',
        'Caso precise de acesso, solicite ao administrador da empresa.',
      ],
    };
  }

  if (isNetworkOrTimeout) {
    return {
      title:
        context === 'consulta'
          ? 'A consulta demorou mais que o esperado ou houve oscilação de rede'
          : 'Oscilação de conexão durante a geração da planilha',
      message:
        'Não foi possível receber a resposta do servidor dentro do tempo esperado. Isso geralmente acontece em relatórios com volume muito alto ou instabilidade momentânea da internet.',
      possible_causes: [
        'Volume muito grande de registros sem filtro (ex.: estoque total incluindo itens zerados ou período muito extenso).',
        'Oscilação temporária na sua internet ou na comunicação com o servidor do Horus ERP.',
        'Alta carga momentânea de consultas simultâneas no servidor.',
      ],
      suggested_actions: [
        context === 'exportacao_xlsx'
          ? 'Para planilhas acima de 100.000 linhas, utilize "CSV Rápido (Excel Brasil)" — gera até 10× mais rápido e abre normalmente no Excel.'
          : 'Aplique filtros para diminuir o volume (ex.: Saldo > 0, uma filial específica, uma editora ou um período menor).',
        'Aguarde alguns segundos e clique em Tentar Novamente.',
        'Se o aviso persistir, verifique sua conexão e informe o suporte.',
      ],
    };
  }

  return {
    title:
      context === 'consulta'
        ? 'Não foi possível gerar o relatório'
        : 'Não foi possível concluir a exportação da planilha',
    message:
      rawMsg && !low.includes('failed to fetch')
        ? rawMsg
        : 'Ocorreu um imprevisto ao processar os dados solicitados no Horus Direct.',
    possible_causes: [
      'Algum filtro aplicado pode estar com valor inválido (ex.: data fora de ordem ou filial desatualizada).',
      'Instabilidade momentânea no banco de dados do Horus ERP.',
    ],
    suggested_actions: [
      'Revise os filtros e o período na aba "Colunas & Filtros (Alt+2)".',
      'Tente novamente em alguns instantes; se persistir, acione o suporte.',
    ],
  };
}

const FALLBACK_SPEC: ReportSpec = {
  dataset_id: 'estoque_produtos',
  group_by: 'NONE',
  branch_ids: [],
  columns: [
    'isbn',
    'titulo',
    'editora',
    'filial_nome',
    'saldo_disponivel',
    'preco_capa',
    'custo_medio',
    'valor_estoque_custo',
  ],
  filters: [{ field: 'saldo_disponivel', operator: 'gt', value: 0 }],
  sort_by: 'saldo_disponivel',
  sort_dir: 'DESC',
  limit: 100,
};

const QUICK_PROMPTS = [
  'Fluxo de caixa diário do mês atual (a receber, a pagar, recebido e pago)',
  'Contas a pagar agrupado por grupo de despesa e centro de custo',
  'Contas a pagar somente projeções dos próximos 30 dias',
  'Contas a receber agrupado por forma de recebimento',
  'Vendas confiáveis (SVENDA com financeiro) por local de estoque',
  'Notas fiscais emitidas e recebidas dos últimos 30 dias',
];

function formatCompactMoney(v: number): string {
  const abs = Math.abs(v);
  const sign = v < 0 ? '-' : '';
  if (abs >= 1_000_000) return `${sign}R$ ${(abs / 1_000_000).toLocaleString('pt-BR', { maximumFractionDigits: 1 })}M`;
  if (abs >= 1_000) return `${sign}R$ ${(abs / 1_000).toLocaleString('pt-BR', { maximumFractionDigits: 1 })}k`;
  return `${sign}R$ ${Math.round(abs).toLocaleString('pt-BR')}`;
}

function formatMoney(v: number): string {
  return (Number(v) || 0).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

function formatInt(v: number): string {
  return Math.round(Number(v) || 0).toLocaleString('pt-BR');
}

function formatPercent(v: number): string {
  return `${(Number(v) || 0).toLocaleString('pt-BR', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}%`;
}

function formatMetric(v: number, type: 'integer' | 'currency' | 'percent'): string {
  if (type === 'currency') return formatMoney(v);
  if (type === 'percent') return formatPercent(v);
  return formatInt(v);
}

function formatDecimal(v: number): string {
  return (Number(v) || 0).toLocaleString('pt-BR', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function formatCellValue(val: any, type: FieldType): string {
  if (val === null || val === undefined || val === '') return '—';
  if (type === 'currency') return formatMoney(Number(val));
  if (type === 'integer') return formatInt(Number(val));
  if (type === 'decimal') return formatDecimal(Number(val));
  if (type === 'percent') return formatPercent(Number(val));
  return String(val);
}

function isoDateDaysAgo(days: number): { from: string; to: string } {
  const now = new Date();
  const to = now.toISOString().slice(0, 10);
  const start = new Date(now.getTime() - Math.max(0, days - 1) * 86400000);
  const from = start.toISOString().slice(0, 10);
  return { from, to };
}

function formatIsoDateBR(iso?: string | null): string {
  if (!iso) return '—';
  const s = String(iso).slice(0, 10);
  if (s.length === 10 && s[4] === '-' && s[7] === '-') {
    return `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}`;
  }
  return s;
}

type CashflowChartMode = 'ambos' | 'previsto' | 'realizado';

function CashflowChart({
  rows,
  groupBy,
  selectedRowIndex,
  onSelectRow,
}: {
  rows: Record<string, any>[];
  groupBy: string;
  selectedRowIndex: number;
  onSelectRow: (idx: number) => void;
}) {
  const [mode, setMode] = useState<CashflowChartMode>('ambos');
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  const points = useMemo(() => {
    return rows.map((r, idx) => {
      let fullLabel = `#${idx + 1}`;
      let shortLabel = `#${idx + 1}`;
      if (groupBy === 'DIARIO') {
        fullLabel = String(r.data_referencia || 'Sem data');
        shortLabel = fullLabel.length >= 5 ? fullLabel.slice(0, 5) : fullLabel;
      } else if (groupBy === 'MENSAL') {
        fullLabel = String(r.competencia || 'Sem mês');
        shortLabel = fullLabel;
      } else if (groupBy === 'ORIGEM') {
        fullLabel = String(r.origem_lancamento || 'Sem origem');
        shortLabel = fullLabel.length > 14 ? `${fullLabel.slice(0, 13)}…` : fullLabel;
      } else if (groupBy === 'FILIAL') {
        fullLabel = String(r.filial_nome || 'Filial');
        shortLabel = fullLabel.length > 14 ? `${fullLabel.slice(0, 13)}…` : fullLabel;
      }
      const aReceber = Number(r.valor_a_receber || 0);
      const recebido = Number(r.valor_recebido || 0);
      const aPagar = Number(r.valor_a_pagar || 0);
      const pago = Number(r.valor_pago || 0);
      const saldoPrevisto = r.saldo_previsto !== undefined ? Number(r.saldo_previsto) : aReceber - aPagar;
      const saldoRealizado = r.saldo_realizado !== undefined ? Number(r.saldo_realizado) : recebido - pago;
      const saldoLiquido =
        r.saldo_liquido !== undefined ? Number(r.saldo_liquido) : aReceber + recebido - (aPagar + pago);
      return {
        idx,
        fullLabel,
        shortLabel,
        aReceber,
        recebido,
        aPagar,
        pago,
        totalEntradas: aReceber + recebido,
        totalSaidas: aPagar + pago,
        saldoPrevisto,
        saldoRealizado,
        saldoLiquido,
      };
    });
  }, [rows, groupBy]);

  const maxVal = useMemo(() => {
    let m = 0;
    for (const p of points) {
      if (mode === 'previsto') {
        m = Math.max(m, p.aReceber, p.aPagar);
      } else if (mode === 'realizado') {
        m = Math.max(m, p.recebido, p.pago);
      } else {
        m = Math.max(m, p.totalEntradas, p.totalSaidas);
      }
    }
    return m > 0 ? m : 1;
  }, [points, mode]);

  const activeIdx =
    hoveredIdx !== null && hoveredIdx >= 0 && hoveredIdx < points.length
      ? hoveredIdx
      : selectedRowIndex >= 0 && selectedRowIndex < points.length
      ? selectedRowIndex
      : 0;
  const activePoint = points[activeIdx];
  const yTicks = [1, 0.75, 0.5, 0.25, 0];

  if (!points.length) return null;

  return (
    <div className="w-full min-w-0 max-w-full overflow-hidden rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-4">
      {/* Cabeçalho + Seletor de Visão do Gráfico */}
      <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-3 min-w-0">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-xl bg-indigo-50 dark:bg-indigo-950/60 border border-indigo-100 dark:border-indigo-900 flex items-center justify-center shrink-0">
            <BarChart3 className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
          </div>
          <div>
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">
              Gráfico de Fluxo de Caixa — Entradas × Saídas
            </h3>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Passe o mouse ou clique em uma barra para detalhar Previsto (A Receber × A Pagar) e Realizado (Recebido × Pago).
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {[
            { id: 'ambos' as const, label: 'Completo (Prev. + Real.)' },
            { id: 'previsto' as const, label: 'Previsto (A Receber × A Pagar)' },
            { id: 'realizado' as const, label: 'Realizado (Recebido × Pago)' },
          ].map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setMode(opt.id)}
              className={`px-3 py-1.5 rounded-xl text-xs font-semibold border transition-colors cursor-pointer ${
                mode === opt.id
                  ? 'bg-indigo-600 text-white border-indigo-600 shadow-xs'
                  : 'bg-slate-50 dark:bg-slate-800/70 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-indigo-400'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      {/* Legenda */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs font-semibold text-slate-600 dark:text-slate-300">
        {mode === 'ambos' && (
          <>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-xs bg-emerald-600" />
              Recebido (Realizado)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-xs bg-emerald-300 dark:bg-emerald-400/70" />
              A Receber (Previsto)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-xs bg-rose-600" />
              Pago (Realizado)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-xs bg-rose-300 dark:bg-rose-400/70" />
              A Pagar (Previsto)
            </span>
          </>
        )}
        {mode === 'previsto' && (
          <>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-xs bg-emerald-500" />
              A Receber (Previsto)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-xs bg-rose-500" />
              A Pagar (Previsto)
            </span>
          </>
        )}
        {mode === 'realizado' && (
          <>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-xs bg-teal-600" />
              Recebido (Realizado)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-xs bg-amber-600" />
              Pago (Realizado)
            </span>
          </>
        )}
      </div>

      {/* Área do Gráfico com Eixo Y e Rolagem Horizontal Responsiva */}
      <div className="flex items-stretch gap-2 w-full min-w-0">
        {/* Eixo Y */}
        <div className="hidden sm:flex flex-col justify-between h-56 pb-7 text-right pr-2 shrink-0 w-20 text-xs font-mono text-slate-500 dark:text-slate-400 select-none">
          {yTicks.map((t) => (
            <span key={t}>{formatCompactMoney(maxVal * t)}</span>
          ))}
        </div>

        {/* Barras */}
        <div className="flex-1 min-w-0 overflow-x-auto pb-1">
          <div
            className="relative h-56 flex items-end gap-1.5 px-1.5 pt-2"
            style={{ minWidth: points.length > 10 ? `${points.length * 46}px` : '100%' }}
          >
            {/* Linhas horizontais de referência */}
            <div className="pointer-events-none absolute inset-x-0 top-2 bottom-7 flex flex-col justify-between">
              {yTicks.map((t) => (
                <div
                  key={t}
                  className="w-full border-t border-dashed border-slate-200 dark:border-slate-800"
                />
              ))}
            </div>

            {points.map((pt) => {
              const isSelected = pt.idx === activeIdx;
              const pct = (val: number) => Math.max(0, Math.min(100, (val / maxVal) * 100));

              return (
                <button
                  key={`${pt.fullLabel}-${pt.idx}`}
                  type="button"
                  onMouseEnter={() => setHoveredIdx(pt.idx)}
                  onMouseLeave={() => setHoveredIdx(null)}
                  onClick={() => onSelectRow(pt.idx)}
                  className={`relative z-10 flex-1 min-w-[40px] h-full flex flex-col items-center justify-end rounded-xl px-0.5 pt-1 transition-colors cursor-pointer ${
                    isSelected
                      ? 'bg-indigo-50/80 dark:bg-indigo-950/40 ring-1 ring-indigo-300 dark:ring-indigo-700'
                      : 'hover:bg-slate-50/90 dark:hover:bg-slate-800/40'
                  }`}
                  title={`${pt.fullLabel} • A Receber: ${formatMoney(pt.aReceber)} | Recebido: ${formatMoney(pt.recebido)} | A Pagar: ${formatMoney(pt.aPagar)} | Pago: ${formatMoney(pt.pago)}`}
                >
                  <div className="w-full flex-1 flex items-end justify-center gap-1 pb-1">
                    {mode === 'ambos' && (
                      <>
                        {/* Coluna Entradas (Empilhada: A Receber no topo, Recebido na base) */}
                        <div className="w-3 sm:w-3.5 h-full flex flex-col justify-end">
                          {pt.aReceber > 0 && (
                            <div
                              style={{ height: `${Math.max(pct(pt.aReceber), 2)}%` }}
                              className={`w-full bg-emerald-300 dark:bg-emerald-400/75 transition-all duration-300 ${
                                pt.recebido > 0 ? 'rounded-t-md' : 'rounded-t-md'
                              }`}
                            />
                          )}
                          {pt.recebido > 0 && (
                            <div
                              style={{ height: `${Math.max(pct(pt.recebido), 2)}%` }}
                              className={`w-full bg-emerald-600 dark:bg-emerald-500 transition-all duration-300 ${
                                pt.aReceber > 0 ? '' : 'rounded-t-md'
                              }`}
                            />
                          )}
                        </div>
                        {/* Coluna Saídas (Empilhada: A Pagar no topo, Pago na base) */}
                        <div className="w-3 sm:w-3.5 h-full flex flex-col justify-end">
                          {pt.aPagar > 0 && (
                            <div
                              style={{ height: `${Math.max(pct(pt.aPagar), 2)}%` }}
                              className="w-full bg-rose-300 dark:bg-rose-400/75 rounded-t-md transition-all duration-300"
                            />
                          )}
                          {pt.pago > 0 && (
                            <div
                              style={{ height: `${Math.max(pct(pt.pago), 2)}%` }}
                              className={`w-full bg-rose-600 dark:bg-rose-500 transition-all duration-300 ${
                                pt.aPagar > 0 ? '' : 'rounded-t-md'
                              }`}
                            />
                          )}
                        </div>
                      </>
                    )}

                    {mode === 'previsto' && (
                      <>
                        <div className="w-3 sm:w-3.5 h-full flex flex-col justify-end">
                          {pt.aReceber > 0 && (
                            <div
                              style={{ height: `${Math.max(pct(pt.aReceber), 2)}%` }}
                              className="w-full bg-emerald-500 rounded-t-md transition-all duration-300"
                            />
                          )}
                        </div>
                        <div className="w-3 sm:w-3.5 h-full flex flex-col justify-end">
                          {pt.aPagar > 0 && (
                            <div
                              style={{ height: `${Math.max(pct(pt.aPagar), 2)}%` }}
                              className="w-full bg-rose-500 rounded-t-md transition-all duration-300"
                            />
                          )}
                        </div>
                      </>
                    )}

                    {mode === 'realizado' && (
                      <>
                        <div className="w-3 sm:w-3.5 h-full flex flex-col justify-end">
                          {pt.recebido > 0 && (
                            <div
                              style={{ height: `${Math.max(pct(pt.recebido), 2)}%` }}
                              className="w-full bg-teal-600 rounded-t-md transition-all duration-300"
                            />
                          )}
                        </div>
                        <div className="w-3 sm:w-3.5 h-full flex flex-col justify-end">
                          {pt.pago > 0 && (
                            <div
                              style={{ height: `${Math.max(pct(pt.pago), 2)}%` }}
                              className="w-full bg-amber-600 rounded-t-md transition-all duration-300"
                            />
                          )}
                        </div>
                      </>
                    )}
                  </div>

                  {/* Rótulo X */}
                  <span
                    className={`h-6 flex items-center justify-center text-xs whitespace-nowrap ${
                      groupBy === 'DIARIO' || groupBy === 'MENSAL' ? 'font-mono' : 'font-medium'
                    } ${
                      isSelected
                        ? 'text-indigo-700 dark:text-indigo-300 font-bold'
                        : 'text-slate-600 dark:text-slate-400'
                    }`}
                  >
                    {pt.shortLabel}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Detalhe Interativo do Ponto Selecionado / Hover */}
      {activePoint && (
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-950/60 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-3 text-xs">
          <div className="flex items-center gap-2">
            <span className="px-2.5 py-1 rounded-lg bg-indigo-100 dark:bg-indigo-950/70 text-indigo-800 dark:text-indigo-200 font-bold">
              {activePoint.fullLabel}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 font-mono">
            <span>
              <span className="text-slate-500 font-sans">A Receber:</span>{' '}
              <strong className="text-emerald-700 dark:text-emerald-400">{formatMoney(activePoint.aReceber)}</strong>
            </span>
            <span>
              <span className="text-slate-500 font-sans">Recebido:</span>{' '}
              <strong className="text-teal-700 dark:text-teal-400">{formatMoney(activePoint.recebido)}</strong>
            </span>
            <span>
              <span className="text-slate-500 font-sans">A Pagar:</span>{' '}
              <strong className="text-rose-700 dark:text-rose-400">{formatMoney(activePoint.aPagar)}</strong>
            </span>
            <span>
              <span className="text-slate-500 font-sans">Pago:</span>{' '}
              <strong className="text-amber-700 dark:text-amber-400">{formatMoney(activePoint.pago)}</strong>
            </span>
            <span>
              <span className="text-slate-500 font-sans">Saldo Prev.:</span>{' '}
              <strong className={activePoint.saldoPrevisto < 0 ? 'text-rose-600 dark:text-rose-400' : 'text-emerald-700 dark:text-emerald-400'}>
                {formatMoney(activePoint.saldoPrevisto)}
              </strong>
            </span>
            <span>
              <span className="text-slate-500 font-sans">Saldo Real.:</span>{' '}
              <strong className={activePoint.saldoRealizado < 0 ? 'text-rose-600 dark:text-rose-400' : 'text-emerald-700 dark:text-emerald-400'}>
                {formatMoney(activePoint.saldoRealizado)}
              </strong>
            </span>
            <span>
              <span className="text-slate-500 font-sans">Saldo Geral:</span>{' '}
              <strong className={activePoint.saldoLiquido < 0 ? 'text-rose-600 dark:text-rose-400' : 'text-emerald-700 dark:text-emerald-400'}>
                {formatMoney(activePoint.saldoLiquido)}
              </strong>
            </span>
          </div>
        </div>
      )}
    </div>
  );
}

export default function HorusRelatoriosDinamicosPage() {
  // ── Bootstrap & Catálogo ───────────────────────────────────────────────────
  const [loadingBootstrap, setLoadingBootstrap] = useState(true);
  const [bootstrapError, setBootstrapError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<1 | 2 | 3 | 4>(1);

  const [isMaster, setIsMaster] = useState(false);
  const [horusSqlEnabled, setHorusSqlEnabled] = useState(false);
  const [branches, setBranches] = useState<BranchOption[]>([]);
  const [datasets, setDatasets] = useState<Record<string, DatasetCatalog>>({});
  const [datasetOrder, setDatasetOrder] = useState<DatasetId[]>([]);
  const [operators, setOperators] = useState<{ id: FilterOperator; label: string; types: FieldType[] }[]>([]);
  const [systemPresets, setSystemPresets] = useState<SystemPreset[]>([]);
  const [templates, setTemplates] = useState<SavedTemplate[]>([]);
  const [quota, setQuota] = useState<QuotaStatus | null>(null);
  const [roadmapNote, setRoadmapNote] = useState('');

  // ── Estado do Relatório Atual ──────────────────────────────────────────────
  const [spec, setSpec] = useState<ReportSpec>(FALLBACK_SPEC);
  const [activeTemplateId, setActiveTemplateId] = useState<number | null>(null);
  const [activeTemplateName, setActiveTemplateName] = useState<string>('Novo Relatório');

  // ── Assistente Guiado ──────────────────────────────────────────────────────
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([
    {
      id: 'welcome',
      role: 'assistant',
      text: 'Olá! Peça relatórios de Estoque, Vendas (fiscal + local de estoque), Notas Fiscais (emitidas/recebidas e itens), Fornecedores, Clientes/CNPJs, Contas a Receber, Contas a Pagar (4 classificações de despesas) ou Fluxo de Caixa (com gráfico).',
      provider: 'LOCAL_GUIDED',
    },
  ]);
  const [promptInput, setPromptInput] = useState('');
  const [inlineStepInput, setInlineStepInput] = useState('');
  const [inlineDateFrom, setInlineDateFrom] = useState('');
  const [inlineDateTo, setInlineDateTo] = useState('');
  const [answeredSteps, setAnsweredSteps] = useState<string[]>([]);
  const [nextQuestion, setNextQuestion] = useState<GuidedQuestion | null>(null);
  const [readyToRun, setReadyToRun] = useState(false);
  const [assistantLoading, setAssistantLoading] = useState(false);

  // ── Editor Manual ──────────────────────────────────────────────────────────
  const [fieldSearch, setFieldSearch] = useState('');
  const [publisherSuggestions, setPublisherSuggestions] = useState<{ cod_editora: number; nome: string }[]>([]);
  const [loadingPublishers, setLoadingPublishers] = useState(false);
  const [stockLocationSuggestions, setStockLocationSuggestions] = useState<{ cod_local: number; nome: string }[]>([]);
  const [loadingStockLocations, setLoadingStockLocations] = useState(false);
  const [genreSuggestions, setGenreSuggestions] = useState<{ cod_genero: number; nome: string }[]>([]);
  const [loadingGenres, setLoadingGenres] = useState(false);

  // ── Resultado & Planilha ───────────────────────────────────────────────────
  const [executing, setExecuting] = useState(false);
  const [executeElapsedSec, setExecuteElapsedSec] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [exportJob, setExportJob] = useState<ExportJobState | null>(null);
  const [result, setResult] = useState<ExecutionResult | null>(null);
  const [executeError, setExecuteError] = useState<string | null>(null);
  const [executeErrorGuide, setExecuteErrorGuide] = useState<ErrorGuide | null>(null);
  const [selectedRowIndex, setSelectedRowIndex] = useState<number>(0);
  const exportPollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const exportPollFailuresRef = useRef<number>(0);
  const autoDownloadedJobIdRef = useRef<string | null>(null);

  // ── Modais & Menus ─────────────────────────────────────────────────────────
  const [showSaveModal, setShowSaveModal] = useState(false);
  const [showExportMenu, setShowExportMenu] = useState(false);
  const [saveName, setSaveName] = useState('');
  const [saveDesc, setSaveDesc] = useState('');
  const [saveShared, setSaveShared] = useState(true);
  const [savingTemplate, setSavingTemplate] = useState(false);
  const [showRuleModal, setShowRuleModal] = useState(false);

  // ── Drill-down de Nota Fiscal (Cabeçalho + Financeiro + Itens) ─────────────
  const [showInvoiceModal, setShowInvoiceModal] = useState(false);
  const [loadingInvoiceDetail, setLoadingInvoiceDetail] = useState(false);
  const [invoiceDetail, setInvoiceDetail] = useState<InvoiceDetailData | null>(null);
  const [invoiceDetailError, setInvoiceDetailError] = useState<string | null>(null);

  const chatEndRef = useRef<HTMLDivElement | null>(null);

  const currentDataset: DatasetCatalog | undefined = datasets[spec.dataset_id];
  const fields = useMemo(() => currentDataset?.fields || [], [currentDataset]);
  const groupModes = useMemo(() => currentDataset?.group_modes || [], [currentDataset]);

  const fieldMap = useMemo(() => {
    const m: Record<string, FieldMeta> = {};
    for (const f of fields) m[f.key] = f;
    return m;
  }, [fields]);

  const allowedFieldsForMode = useMemo(
    () => fields.filter((f) => f.modes.includes(spec.group_by)),
    [fields, spec.group_by]
  );

  // ── Helper: Buscar próxima pergunta guiada (0 tokens) ──────────────────────
  const fetchInitialQuestionForSpec = useCallback(async (targetSpec: ReportSpec) => {
    const token = getToken();
    if (!token) return;
    try {
      const res = await fetch(`${API}/horus-direct/reports/assistant`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ message: '', current_spec: targetSpec, answered_steps: [] }),
      });
      if (res.ok) {
        const data = await res.json();
        setNextQuestion(data.next_question || null);
        setReadyToRun(Boolean(data.ready_to_run));
      }
    } catch {
      // silencioso
    }
  }, []);

  // ── Bootstrap ──────────────────────────────────────────────────────────────
  const loadBootstrap = useCallback(async () => {
    setLoadingBootstrap(true);
    setBootstrapError(null);
    const token = getToken();
    const user = getUser();
    if (!token) {
      setBootstrapError('Sessão expirada. Faça login novamente.');
      setLoadingBootstrap(false);
      return;
    }
    try {
      const qs = user?.company_id ? `?company_id=${user.company_id}` : '';
      const res = await fetch(`${API}/horus-direct/reports/bootstrap${qs}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setBootstrapError(err?.detail || `Erro ao carregar módulo (HTTP ${res.status}).`);
        return;
      }
      const data = await res.json();
      setIsMaster(Boolean(data.is_master));
      setHorusSqlEnabled(Boolean(data.horus_sql_enabled));
      setBranches(data.branches || []);
      const catalogDatasets = data.catalog?.datasets || {};
      const order: DatasetId[] = data.catalog?.dataset_order || [];
      setDatasets(catalogDatasets);
      setDatasetOrder(order);
      setOperators(data.catalog?.operators || []);
      setSystemPresets(data.catalog?.system_presets || []);
      setTemplates(data.templates || []);
      setQuota(data.quota || null);
      setRoadmapNote(data.roadmap_note || '');

      const firstDatasetId = order[0];
      if (!firstDatasetId || !catalogDatasets[firstDatasetId]) {
        setBootstrapError(
          'Nenhum assunto de relatório dinâmico está liberado para este usuário. Solicite ao administrador a liberação dos assuntos desejados no cadastro do login.'
        );
        return;
      }

      const initSpec = catalogDatasets[firstDatasetId]?.default_spec || FALLBACK_SPEC;
      setSpec(initSpec);
      setActiveTemplateName(catalogDatasets[firstDatasetId]?.label || 'Novo Relatório');
      await fetchInitialQuestionForSpec(initSpec);
    } catch (err: any) {
      setBootstrapError(`Erro de comunicação com o servidor: ${err?.message || err}`);
    } finally {
      setLoadingBootstrap(false);
    }
  }, [fetchInitialQuestionForSpec]);

  useEffect(() => {
    loadBootstrap();
  }, [loadBootstrap]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [chatMessages, nextQuestion]);

  useEffect(() => {
    if (spec.date_from) setInlineDateFrom(spec.date_from);
    if (spec.date_to) setInlineDateTo(spec.date_to);
  }, [spec.date_from, spec.date_to]);

  // ── Troca de Domínio ───────────────────────────────────────────────────────
  const handleSelectDataset = async (dsId: DatasetId) => {
    const ds = datasets[dsId];
    if (!ds) return;
    const nextSpec: ReportSpec = {
      ...ds.default_spec,
      branch_ids: spec.branch_ids,
    };
    setSpec(nextSpec);
    setActiveTemplateId(null);
    setActiveTemplateName(ds.label);
    setAnsweredSteps([]);
    setResult(null);
    setExecuteError(null);
    setInlineStepInput('');
    setChatMessages((prev) => [
      ...prev,
      {
        id: `ds-${Date.now()}`,
        role: 'assistant',
        text: `Alternamos para o módulo ${ds.label}. Responda às perguntas rápidas abaixo ou clique em Executar (F2).`,
      },
    ]);
    await fetchInitialQuestionForSpec(nextSpec);
  };

  // ── Cronômetro ao vivo durante a consulta do relatório ─────────────────────
  useEffect(() => {
    if (!executing) {
      setExecuteElapsedSec(0);
      return;
    }
    const started = Date.now();
    const id = setInterval(() => {
      setExecuteElapsedSec(Math.max(1, Math.round((Date.now() - started) / 1000)));
    }, 500);
    return () => clearInterval(id);
  }, [executing]);

  // ── Execução do Relatório ──────────────────────────────────────────────────
  const executeReport = useCallback(
    async (targetSpec: ReportSpec = spec, page = 1, pageSize = targetSpec.limit || 100) => {
      const token = getToken();
      if (!token) return;
      setExecuting(true);
      setExecuteError(null);
      setExecuteErrorGuide(null);
      setActiveTab(3);
      try {
        const res = await fetch(`${API}/horus-direct/reports/execute`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify({
            spec: targetSpec,
            page,
            page_size: pageSize,
            template_id: activeTemplateId,
          }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          const rawDetail = String(err?.detail || '');
          const guide = buildClientErrorGuide(rawDetail, 'consulta', res.status);
          setExecuteError(guide.message);
          setExecuteErrorGuide(guide);
          toast.error(guide.title);
          setActiveTab(3);
          return;
        }
        const data: ExecutionResult = await res.json();
        setResult(data);
        setSpec(data.spec);
        setSelectedRowIndex(0);
        setActiveTab(3);
        toast.success(
          `Relatório carregado: ${formatInt(data.total_rows)} registro(s) em ${(data.applied_rule.duration_ms / 1000).toFixed(2)}s.`
        );
      } catch (err: any) {
        const guide = buildClientErrorGuide(String(err?.message || err || ''), 'consulta');
        setExecuteError(guide.message);
        setExecuteErrorGuide(guide);
        toast.error(guide.title);
      } finally {
        setExecuting(false);
      }
    },
    [spec, activeTemplateId]
  );

  // ── Download do arquivo pronto de um Job de Exportação ─────────────────────
  const downloadExportJobFile = useCallback(async (job: ExportJobState) => {
    const token = getToken();
    if (!token) return;
    try {
      const res = await fetch(
        `${API}/horus-direct/reports/export-jobs/${encodeURIComponent(job.job_id)}/download`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        const guide = buildClientErrorGuide(
          String(err?.detail || ''),
          job.format === 'csv' ? 'exportacao_csv' : 'exportacao_xlsx',
          res.status
        );
        toast.error(guide.title);
        return;
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = job.filename || `relatorio_horus_${job.dataset_id}.${job.format}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success(
        job.format === 'csv'
          ? `Planilha CSV baixada com segurança (${formatInt(job.rows_processed)} linhas)!`
          : `Planilha Excel (.xlsx) baixada com segurança (${formatInt(job.rows_processed)} linhas)!`
      );
    } catch (err: any) {
      const guide = buildClientErrorGuide(
        String(err?.message || err || ''),
        job.format === 'csv' ? 'exportacao_csv' : 'exportacao_xlsx'
      );
      toast.error(guide.title);
    }
  }, []);

  // ── Polling resiliente do Job de Exportação (0% → 100%) ────────────────────
  const pollExportJob = useCallback(
    async (jobId: string) => {
      const token = getToken();
      if (!token) return;
      if (exportPollTimerRef.current) {
        clearTimeout(exportPollTimerRef.current);
        exportPollTimerRef.current = null;
      }
      try {
        const res = await fetch(
          `${API}/horus-direct/reports/export-jobs/${encodeURIComponent(jobId)}`,
          { headers: { Authorization: `Bearer ${token}` } }
        );
        if (!res.ok) {
          if (res.status === 404) {
            try {
              sessionStorage.removeItem(ACTIVE_EXPORT_JOB_KEY);
            } catch {}
            setExporting(false);
            return;
          }
          throw new Error(`HTTP ${res.status}`);
        }
        const job: ExportJobState = await res.json();
        exportPollFailuresRef.current = 0;
        setExportJob(job);

        if (job.status === 'running') {
          setExporting(true);
          exportPollTimerRef.current = setTimeout(() => pollExportJob(jobId), 1200);
        } else if (job.status === 'completed' && job.completed_safely) {
          setExporting(false);
          try {
            sessionStorage.removeItem(ACTIVE_EXPORT_JOB_KEY);
          } catch {}
          if (autoDownloadedJobIdRef.current !== job.job_id) {
            autoDownloadedJobIdRef.current = job.job_id;
            downloadExportJobFile(job);
          }
        } else {
          setExporting(false);
          try {
            sessionStorage.removeItem(ACTIVE_EXPORT_JOB_KEY);
          } catch {}
          if (job.status === 'error') {
            toast.error(job.error_guide?.title || 'Não foi possível concluir a exportação.');
          }
        }
      } catch (err: any) {
        exportPollFailuresRef.current += 1;
        // Tolera até 5 oscilações momentâneas de rede mantendo o processo ativo no servidor
        if (exportPollFailuresRef.current <= 5) {
          exportPollTimerRef.current = setTimeout(() => pollExportJob(jobId), 2000);
          return;
        }
        setExporting(false);
        const guide = buildClientErrorGuide(String(err?.message || err || ''), 'exportacao_xlsx');
        setExportJob((prev) =>
          prev
            ? {
                ...prev,
                status: 'error',
                stage: 'ERROR',
                stage_label: guide.title,
                error_message: guide.message,
                error_guide: guide,
              }
            : null
        );
        toast.error(guide.title);
      }
    },
    [downloadExportJobFile]
  );

  // Retoma automaticamente uma exportação em andamento se a página for recarregada
  useEffect(() => {
    try {
      const savedJobId = sessionStorage.getItem(ACTIVE_EXPORT_JOB_KEY);
      if (savedJobId) {
        setExporting(true);
        pollExportJob(savedJobId);
      }
    } catch {}
    return () => {
      if (exportPollTimerRef.current) {
        clearTimeout(exportPollTimerRef.current);
      }
    };
  }, [pollExportJob]);

  // ── Exportação 100% Segura via Job em Segundo Plano (Zero Failed to fetch) ─
  const handleExport = useCallback(
    async (format: 'xlsx' | 'csv') => {
      const token = getToken();
      if (!token) return;
      setShowExportMenu(false);
      setExporting(true);
      exportPollFailuresRef.current = 0;
      autoDownloadedJobIdRef.current = null;
      try {
        const res = await fetch(`${API}/horus-direct/reports/export-jobs`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify({
            spec,
            format,
            template_id: activeTemplateId,
            estimated_total_rows: result?.total_rows || 0,
          }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          const guide = buildClientErrorGuide(
            String(err?.detail || ''),
            format === 'csv' ? 'exportacao_csv' : 'exportacao_xlsx',
            res.status
          );
          setExporting(false);
          setExportJob({
            job_id: '',
            dataset_id: spec.dataset_id,
            dataset_label: currentDataset?.label || spec.dataset_id,
            format,
            status: 'error',
            stage: 'ERROR',
            stage_label: guide.title,
            percent: 0,
            rows_processed: 0,
            total_rows: result?.total_rows || 0,
            completed_safely: false,
            filename: '',
            file_size_bytes: 0,
            elapsed_seconds: 0,
            error_message: guide.message,
            error_guide: guide,
          });
          toast.error(guide.title);
          return;
        }
        const job: ExportJobState = await res.json();
        setExportJob(job);
        try {
          sessionStorage.setItem(ACTIVE_EXPORT_JOB_KEY, job.job_id);
        } catch {}
        exportPollTimerRef.current = setTimeout(() => pollExportJob(job.job_id), 900);
      } catch (err: any) {
        setExporting(false);
        const guide = buildClientErrorGuide(
          String(err?.message || err || ''),
          format === 'csv' ? 'exportacao_csv' : 'exportacao_xlsx'
        );
        setExportJob({
          job_id: '',
          dataset_id: spec.dataset_id,
          dataset_label: currentDataset?.label || spec.dataset_id,
          format,
          status: 'error',
          stage: 'ERROR',
          stage_label: guide.title,
          percent: 0,
          rows_processed: 0,
          total_rows: result?.total_rows || 0,
          completed_safely: false,
          filename: '',
          file_size_bytes: 0,
          elapsed_seconds: 0,
          error_message: guide.message,
          error_guide: guide,
        });
        toast.error(guide.title);
      }
    },
    [spec, activeTemplateId, result, currentDataset, pollExportJob]
  );

  const handleCancelExport = useCallback(async () => {
    if (!exportJob?.job_id) return;
    const token = getToken();
    if (!token) return;
    try {
      await fetch(`${API}/horus-direct/reports/export-jobs/${encodeURIComponent(exportJob.job_id)}/cancel`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.info('Solicitando cancelamento seguro da exportação...');
    } catch {
      // silencioso
    }
  }, [exportJob]);

  // ── Abrir Detalhes da Nota Fiscal (Cabeçalho + Financeiro + Itens) ─────────
  const openInvoiceDetails = useCallback(async (row: Record<string, any>) => {
    const codNf = Number(row._cod_nf || 0);
    const codEmp = Number(row._cod_empresa || 0);
    const codFil = Number(row._cod_filial || 0);
    const tipo = String(row._tipo_nota || row.tipo_nota || '').toUpperCase();
    if (!codNf || !codEmp || !codFil || (tipo !== 'EMITIDA' && tipo !== 'RECEBIDA')) {
      toast.warning('Não foi possível identificar os dados internos desta nota fiscal.');
      return;
    }
    const token = getToken();
    const user = getUser();
    if (!token) return;

    setShowInvoiceModal(true);
    setLoadingInvoiceDetail(true);
    setInvoiceDetail(null);
    setInvoiceDetailError(null);
    try {
      const qs = new URLSearchParams({
        tipo,
        cod_nf: String(codNf),
        cod_empresa: String(codEmp),
        cod_filial: String(codFil),
      });
      if (user?.company_id) qs.set('company_id', String(user.company_id));
      const res = await fetch(`${API}/horus-direct/reports/invoice-details?${qs.toString()}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setInvoiceDetailError(err?.detail || `Erro ao carregar detalhes da nota (HTTP ${res.status}).`);
        return;
      }
      const data: InvoiceDetailData = await res.json();
      setInvoiceDetail(data);
    } catch (err: any) {
      setInvoiceDetailError(`Erro de rede ao consultar detalhes da nota: ${err?.message || err}`);
    } finally {
      setLoadingInvoiceDetail(false);
    }
  }, []);

  // ── Atalhos de Teclado (Alt+1..4, F2, ↑ ↓ Home End Enter Esc) ──────────────
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.altKey && e.key === '1') {
        e.preventDefault();
        setActiveTab(1);
      } else if (e.altKey && e.key === '2') {
        e.preventDefault();
        setActiveTab(2);
      } else if (e.altKey && e.key === '3') {
        e.preventDefault();
        setActiveTab(3);
      } else if (e.altKey && e.key === '4') {
        e.preventDefault();
        setActiveTab(4);
      } else if (e.key === 'F2') {
        e.preventDefault();
        if (!executing) executeReport(spec, 1);
      } else if (e.key === 'Escape') {
        if (showInvoiceModal) setShowInvoiceModal(false);
        if (showSaveModal) setShowSaveModal(false);
        if (showRuleModal) setShowRuleModal(false);
        if (showExportMenu) setShowExportMenu(false);
      } else if (activeTab === 3 && result && result.rows.length > 0 && !showInvoiceModal) {
        const tag = (e.target as HTMLElement)?.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          setSelectedRowIndex((idx) => Math.min(result.rows.length - 1, idx + 1));
        } else if (e.key === 'ArrowUp') {
          e.preventDefault();
          setSelectedRowIndex((idx) => Math.max(0, idx - 1));
        } else if (e.key === 'Home') {
          e.preventDefault();
          setSelectedRowIndex(0);
        } else if (e.key === 'End') {
          e.preventDefault();
          setSelectedRowIndex(result.rows.length - 1);
        } else if (
          e.key === 'Enter' &&
          result.spec.dataset_id === 'notas_fiscais' &&
          result.spec.group_by === 'NONE'
        ) {
          e.preventDefault();
          const row = result.rows[selectedRowIndex];
          if (row) openInvoiceDetails(row);
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [
    activeTab,
    executing,
    executeReport,
    openInvoiceDetails,
    result,
    selectedRowIndex,
    showExportMenu,
    showInvoiceModal,
    showRuleModal,
    showSaveModal,
    spec,
  ]);

  // ── Assistente Guiado ──────────────────────────────────────────────────────
  const sendAssistantPrompt = async (customText?: string) => {
    const text = (customText ?? promptInput).trim();
    if (!text || assistantLoading) return;
    const token = getToken();
    if (!token) return;

    setChatMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: 'user', text }]);
    if (!customText) setPromptInput('');
    setAssistantLoading(true);

    try {
      const res = await fetch(`${API}/horus-direct/reports/assistant`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          message: text,
          current_spec: spec,
          answered_steps: answeredSteps,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast.error(err?.detail || 'Erro no assistente de relatórios.');
        return;
      }
      const data = await res.json();
      setSpec(data.spec);
      if (data.spec?.dataset_id && datasets[data.spec.dataset_id]) {
        setActiveTemplateName(datasets[data.spec.dataset_id].label);
      }
      setAnsweredSteps(data.answered_steps || []);
      setNextQuestion(data.next_question || null);
      setReadyToRun(Boolean(data.ready_to_run));
      if (data.quota !== undefined) setQuota(data.quota);
      setChatMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          text: data.assistant_message,
          provider: data.used_ai_provider,
          notice: data.ai_notice,
        },
      ]);
    } catch (err: any) {
      toast.error(`Erro ao contatar assistente: ${err?.message || err}`);
    } finally {
      setAssistantLoading(false);
    }
  };

  const handleQuickAnswer = async (opt: GuidedOption) => {
    const token = getToken();
    if (!token || assistantLoading) return;
    setChatMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: 'user', text: opt.label }]);
    setAssistantLoading(true);
    try {
      const res = await fetch(`${API}/horus-direct/reports/assistant`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          current_spec: spec,
          answered_steps: answeredSteps,
          quick_answer: { step: opt.step, value: opt.value },
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast.error(err?.detail || 'Erro ao aplicar resposta.');
        return;
      }
      const data = await res.json();
      setSpec(data.spec);
      setAnsweredSteps(data.answered_steps || []);
      setNextQuestion(data.next_question || null);
      setReadyToRun(Boolean(data.ready_to_run));
      if (data.quota !== undefined) setQuota(data.quota);
      setChatMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          text: data.assistant_message,
          provider: data.used_ai_provider,
        },
      ]);
    } catch (err: any) {
      toast.error(`Erro de rede: ${err?.message || err}`);
    } finally {
      setAssistantLoading(false);
    }
  };

  const handleRestartWizard = async () => {
    const initSpec = datasets[spec.dataset_id]?.default_spec || FALLBACK_SPEC;
    setSpec(initSpec);
    setAnsweredSteps([]);
    setActiveTemplateId(null);
    setActiveTemplateName(datasets[spec.dataset_id]?.label || 'Novo Relatório');
    setReadyToRun(false);
    setInlineStepInput('');
    setChatMessages([
      {
        id: `reset-${Date.now()}`,
        role: 'assistant',
        text: 'Reiniciamos o assistente! Escolha o assunto ou digite o relatório que você precisa.',
      },
    ]);
    await fetchInitialQuestionForSpec(initSpec);
  };

  // ── Editor Manual ──────────────────────────────────────────────────────────
  const handleToggleBranch = (branchId: number | 'ALL') => {
    if (branchId === 'ALL') {
      setSpec((prev) => ({ ...prev, branch_ids: [] }));
      return;
    }
    setSpec((prev) => {
      const exists = prev.branch_ids.includes(branchId);
      const next = exists ? prev.branch_ids.filter((id) => id !== branchId) : [...prev.branch_ids, branchId];
      return { ...prev, branch_ids: next };
    });
  };

  const handleChangeGroupMode = (mode: string) => {
    const ds = datasets[spec.dataset_id];
    if (!ds) return;
    setSpec((prev) => {
      const allowedKeys = new Set(ds.fields.filter((f) => f.modes.includes(mode)).map((f) => f.key));
      const defCols = ds.default_columns_by_group[mode] || [];
      const finalCols = defCols.length > 0 ? [...defCols] : prev.columns.filter((c) => allowedKeys.has(c));
      const nextSort = allowedKeys.has(prev.sort_by) ? prev.sort_by : finalCols[0] || '';
      return { ...prev, group_by: mode, columns: finalCols, sort_by: nextSort };
    });
  };

  const handleToggleColumn = (colKey: string) => {
    setSpec((prev) => {
      const exists = prev.columns.includes(colKey);
      if (exists && prev.columns.length <= 1) {
        toast.warning('Mantenha pelo menos 1 coluna selecionada.');
        return prev;
      }
      const next = exists ? prev.columns.filter((c) => c !== colKey) : [...prev.columns, colKey];
      return { ...prev, columns: next };
    });
  };

  const handleMoveColumn = (colKey: string, dir: -1 | 1) => {
    setSpec((prev) => {
      const idx = prev.columns.indexOf(colKey);
      if (idx === -1) return prev;
      const target = idx + dir;
      if (target < 0 || target >= prev.columns.length) return prev;
      const copy = [...prev.columns];
      const [item] = copy.splice(idx, 1);
      copy.splice(target, 0, item);
      return { ...prev, columns: copy };
    });
  };

  const handleAddFilter = () => {
    const firstFilterable = fields.find((f) => f.filterable);
    if (!firstFilterable) return;
    const isNum =
      firstFilterable.type === 'integer' ||
      firstFilterable.type === 'decimal' ||
      firstFilterable.type === 'currency' ||
      firstFilterable.type === 'percent';
    const hasEnum = Boolean(firstFilterable.enum_options && firstFilterable.enum_options.length > 0);
    setSpec((prev) => ({
      ...prev,
      filters: [
        ...prev.filters,
        {
          field: firstFilterable.key,
          operator: hasEnum ? 'eq' : isNum ? 'gt' : 'contains',
          value: hasEnum ? firstFilterable.enum_options![0].value : isNum ? 0 : '',
        },
      ],
    }));
  };

  const handleUpdateFilter = (idx: number, patch: Partial<ReportFilter>) => {
    setSpec((prev) => {
      const next = prev.filters.map((f, i) => {
        if (i !== idx) return f;
        const merged = { ...f, ...patch };
        if (patch.field && patch.field !== f.field) {
          const fMeta = fieldMap[patch.field];
          if (fMeta) {
            const isNumeric =
              fMeta.type === 'integer' ||
              fMeta.type === 'decimal' ||
              fMeta.type === 'currency' ||
              fMeta.type === 'percent';
            if (fMeta.enum_options && fMeta.enum_options.length > 0) {
              merged.operator = 'eq';
              merged.value = fMeta.enum_options[0].value;
            } else if (patch.field === 'status_titulo') {
              merged.operator = 'eq';
              merged.value = 'ABERTO';
            } else if (patch.field === 'tipo_pessoa') {
              merged.operator = 'eq';
              merged.value = 'PJ';
            } else if (patch.field === 'situacao' && spec.dataset_id === 'clientes_cnpj') {
              merged.operator = 'eq';
              merged.value = 'ATIVO';
            } else {
              merged.operator = isNumeric ? 'gt' : 'contains';
              merged.value = isNumeric ? 0 : '';
            }
          }
        }
        return merged;
      });
      return { ...prev, filters: next };
    });
  };

  const handleRemoveFilter = (idx: number) => {
    setSpec((prev) => ({ ...prev, filters: prev.filters.filter((_, i) => i !== idx) }));
  };

  const searchPublishers = async (term: string) => {
    const token = getToken();
    if (!token || !horusSqlEnabled) return;
    setLoadingPublishers(true);
    try {
      const res = await fetch(
        `${API}/horus-direct/reports/publishers?q=${encodeURIComponent(term)}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (res.ok) {
        const data = await res.json();
        setPublisherSuggestions(data.publishers || []);
      }
    } catch {
      // silencioso
    } finally {
      setLoadingPublishers(false);
    }
  };

  const searchStockLocations = async (term: string) => {
    const token = getToken();
    if (!token || !horusSqlEnabled) return;
    setLoadingStockLocations(true);
    try {
      const res = await fetch(
        `${API}/horus-direct/reports/stock-locations?q=${encodeURIComponent(term)}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (res.ok) {
        const data = await res.json();
        setStockLocationSuggestions(data.locations || []);
      }
    } catch {
      // silencioso
    } finally {
      setLoadingStockLocations(false);
    }
  };

  const searchGenres = async (term: string) => {
    const token = getToken();
    if (!token || !horusSqlEnabled) return;
    setLoadingGenres(true);
    try {
      const res = await fetch(
        `${API}/horus-direct/reports/genres?q=${encodeURIComponent(term)}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (res.ok) {
        const data = await res.json();
        setGenreSuggestions(data.genres || []);
      }
    } catch {
      // silencioso
    } finally {
      setLoadingGenres(false);
    }
  };

  // ── Salvar / Carregar / Excluir Modelos ────────────────────────────────────
  const openSaveModal = () => {
    setSaveName(activeTemplateId ? activeTemplateName : '');
    setSaveDesc('');
    setSaveShared(true);
    setShowSaveModal(true);
  };

  const handleSaveTemplate = async () => {
    const token = getToken();
    if (!token) return;
    if (saveName.trim().length < 2) {
      toast.error('Informe um nome com pelo menos 2 caracteres para o modelo.');
      return;
    }
    setSavingTemplate(true);
    try {
      const isUpdate = Boolean(activeTemplateId && saveName.trim() === activeTemplateName);
      const url = isUpdate
        ? `${API}/horus-direct/reports/templates/${activeTemplateId}`
        : `${API}/horus-direct/reports/templates`;
      const res = await fetch(url, {
        method: isUpdate ? 'PUT' : 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          name: saveName.trim(),
          description: saveDesc.trim() || null,
          spec,
          is_shared: saveShared,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast.error(err?.detail || 'Erro ao salvar modelo.');
        return;
      }
      const data = await res.json();
      const saved: SavedTemplate = data.template;
      setActiveTemplateId(saved.id);
      setActiveTemplateName(saved.name);
      setTemplates((prev) => {
        const exists = prev.some((t) => t.id === saved.id);
        return exists ? prev.map((t) => (t.id === saved.id ? saved : t)) : [saved, ...prev];
      });
      setShowSaveModal(false);
      toast.success(`Modelo "${saved.name}" salvo com sucesso!`);
    } catch (err: any) {
      toast.error(`Erro ao salvar modelo: ${err?.message || err}`);
    } finally {
      setSavingTemplate(false);
    }
  };

  const handleDeleteTemplate = async (tpl: SavedTemplate) => {
    const token = getToken();
    if (!token) return;
    try {
      const res = await fetch(`${API}/horus-direct/reports/templates/${tpl.id}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast.error(err?.detail || 'Erro ao excluir modelo.');
        return;
      }
      setTemplates((prev) => prev.filter((t) => t.id !== tpl.id));
      if (activeTemplateId === tpl.id) {
        setActiveTemplateId(null);
        setActiveTemplateName(currentDataset?.label || 'Novo Relatório');
      }
      toast.success(`Modelo "${tpl.name}" removido.`);
    } catch (err: any) {
      toast.error(`Erro de rede: ${err?.message || err}`);
    }
  };

  const applyPresetOrTemplate = (
    name: string,
    targetSpec: ReportSpec,
    tplId: number | null = null,
    autoRun = false
  ) => {
    setSpec(targetSpec);
    setActiveTemplateId(tplId);
    setActiveTemplateName(name);
    setAnsweredSteps([
      'branches',
      'stock_scope',
      'grouping',
      'publisher_scope',
      'genre_scope',
      'sorting',
      'date_range',
      'fiscal_scope',
      'invoice_direction',
      'invoice_operation',
      'invoice_search',
      'client_scope',
      'fin_status',
      'cashflow_origin',
      'entity_filter',
    ]);
    setNextQuestion(null);
    setReadyToRun(true);
    toast.success(`Modelo "${name}" carregado.`);
    if (autoRun) {
      executeReport(targetSpec, 1);
    } else {
      setActiveTab(2);
    }
  };

  const handleSortHeader = (colKey: string) => {
    const meta = fieldMap[colKey];
    if (!meta?.sortable) return;
    const nextDir: 'ASC' | 'DESC' =
      spec.sort_by === colKey && spec.sort_dir === 'DESC' ? 'ASC' : 'DESC';
    const nextSpec: ReportSpec = { ...spec, sort_by: colKey, sort_dir: nextDir };
    setSpec(nextSpec);
    executeReport(nextSpec, 1);
  };

  // ── Agrupamento Visual do Catálogo ─────────────────────────────────────────
  const groupedCatalogFields = useMemo(() => {
    const q = fieldSearch.trim().toLowerCase();
    const groups: Record<string, FieldMeta[]> = {};
    for (const f of allowedFieldsForMode) {
      if (q && !f.label.toLowerCase().includes(q) && !f.key.toLowerCase().includes(q) && !f.group.toLowerCase().includes(q)) {
        continue;
      }
      if (!groups[f.group]) groups[f.group] = [];
      groups[f.group].push(f);
    }
    return groups;
  }, [allowedFieldsForMode, fieldSearch]);

  const selectedBranchesLabel = useMemo(() => {
    if (!spec.branch_ids.length) {
      return branches.length > 1 ? `Todas as filiais (${branches.length})` : branches[0]?.nome || 'Filial Principal';
    }
    const names = branches.filter((b) => spec.branch_ids.includes(b.id)).map((b) => b.nome);
    return names.length ? names.join(', ') : `${spec.branch_ids.length} filial(is)`;
  }, [branches, spec.branch_ids]);

  // ── Loading / Erro Inicial ─────────────────────────────────────────────────
  if (loadingBootstrap) {
    return (
      <div className="p-4 md:p-6 flex items-center justify-center min-h-[60vh]">
        <div className="flex items-center gap-3 text-slate-600 dark:text-slate-300 text-sm font-medium">
          <Loader2 className="w-5 h-5 animate-spin text-indigo-600" />
          Carregando Relatórios Dinâmicos...
        </div>
      </div>
    );
  }

  if (bootstrapError) {
    return (
      <div className="p-4 md:p-6 max-w-3xl mx-auto">
        <div className="rounded-2xl border border-rose-200 dark:border-rose-900 bg-rose-50/70 dark:bg-rose-950/30 p-5 flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
          <div className="space-y-1">
            <h2 className="text-base font-bold text-rose-800 dark:text-rose-200">
              Não foi possível abrir Relatórios Dinâmicos
            </h2>
            <p className="text-sm text-rose-700 dark:text-rose-300">{bootstrapError}</p>
          </div>
        </div>
      </div>
    );
  }

  const currentRecordNumber =
    result && result.total_rows > 0
      ? (result.page - 1) * result.page_size + selectedRowIndex + 1
      : 0;

  return (
    <div className="space-y-4 w-full min-w-0 max-w-full">
      {/* ── BARRA DE COMANDO ÚNICA (SEM BOTÕES DUPLICADOS) ─────────────────── */}
      <div className="w-full min-w-0 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div className="flex items-start sm:items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-indigo-50 dark:bg-indigo-950/60 border border-indigo-100 dark:border-indigo-900 flex items-center justify-center shrink-0">
              <Sparkles className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-base font-bold text-slate-900 dark:text-white">
                  Relatórios Dinâmicos Horus Direct
                </h1>
                <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-indigo-50 dark:bg-indigo-950/50 text-indigo-700 dark:text-indigo-300">
                  {activeTemplateName}
                </span>
                {isMaster && quota && (
                  <span
                    title={quota.status_message || `Cota diária Gemini (${quota.resets_at})`}
                    className={`px-2.5 py-0.5 rounded-full text-xs font-semibold border ${
                      quota.blocked
                        ? 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700'
                        : quota.warning_80
                        ? 'bg-amber-50 dark:bg-amber-950/40 text-amber-800 dark:text-amber-300 border-amber-200 dark:border-amber-800'
                        : 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-800 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800'
                    }`}
                  >
                    {quota.blocked
                      ? 'Master: Modo Local'
                      : `IA Gemini: ${quota.seller_used}/${quota.seller_limit} hoje`}
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                {currentDataset?.description || 'Estoque, Vendas, Fornecedores, Clientes/CNPJs e Financeiro Multi-Filial'}
              </p>
            </div>
          </div>

          {/* Ações Primárias Únicas */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => executeReport(spec, 1)}
              disabled={executing || !horusSqlEnabled}
              className="inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-[13px] font-semibold shadow-sm transition-colors cursor-pointer"
            >
              {executing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
              Executar (F2)
            </button>

            <button
              type="button"
              onClick={openSaveModal}
              className="inline-flex items-center justify-center gap-2 px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 text-[13px] font-semibold transition-colors cursor-pointer"
            >
              <Save className="w-4 h-4 text-slate-500" />
              Salvar Modelo
            </button>

            <div className="relative">
              <button
                type="button"
                onClick={() => setShowExportMenu((v) => !v)}
                disabled={exporting || !horusSqlEnabled}
                className="inline-flex items-center justify-center gap-2 px-3.5 py-2 rounded-xl border border-emerald-200 dark:border-emerald-800 bg-emerald-50/70 dark:bg-emerald-950/30 hover:bg-emerald-100/80 dark:hover:bg-emerald-900/40 disabled:opacity-50 text-emerald-800 dark:text-emerald-300 text-[13px] font-semibold transition-colors cursor-pointer"
              >
                {exporting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
                Exportar
                <ChevronDown className="w-3.5 h-3.5" />
              </button>

              {showExportMenu && (
                <div className="absolute right-0 mt-1.5 w-64 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-lg py-1.5 z-30">
                  <button
                    type="button"
                    onClick={() => handleExport('xlsx')}
                    className="w-full px-3.5 py-2 text-left hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors cursor-pointer"
                  >
                    <p className="text-[13px] font-semibold text-slate-900 dark:text-white">
                      Excel (.xlsx)
                    </p>
                    <p className="text-xs text-slate-500">
                      Planilha completa com resumo (até 300.000 linhas)
                    </p>
                  </button>
                  <button
                    type="button"
                    onClick={() => handleExport('csv')}
                    className="w-full px-3.5 py-2 text-left hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors cursor-pointer border-t border-slate-100 dark:border-slate-800"
                  >
                    <p className="text-[13px] font-semibold text-slate-900 dark:text-white">
                      CSV Rápido (Excel Brasil)
                    </p>
                    <p className="text-xs text-slate-500">
                      Exportação integral sem limite (ideal &gt; 100k linhas)
                    </p>
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Seletor Rápido de Assunto / Domínio */}
        {datasetOrder.length > 0 && (
          <div className="mt-3 pt-3 border-t border-slate-100 dark:border-slate-800 flex items-center gap-2 overflow-x-auto pb-0.5">
            <span className="text-xs font-bold uppercase text-slate-500 shrink-0">Assunto:</span>
            {datasetOrder.map((dsId) => {
              const ds = datasets[dsId];
              if (!ds) return null;
              const active = spec.dataset_id === dsId;
              return (
                <button
                  key={dsId}
                  type="button"
                  onClick={() => handleSelectDataset(dsId)}
                  className={`shrink-0 px-3 py-1.5 rounded-xl text-[13px] font-semibold border transition-colors cursor-pointer ${
                    active
                      ? 'bg-slate-900 dark:bg-indigo-600 text-white border-slate-900 dark:border-indigo-600'
                      : 'bg-slate-50 dark:bg-slate-800/60 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-indigo-400'
                  }`}
                >
                  {ds.short_label}
                </button>
              );
            })}
          </div>
        )}

        {!horusSqlEnabled && (
          <div className="mt-3 rounded-xl border border-amber-200 dark:border-amber-900 bg-amber-50/70 dark:bg-amber-950/30 px-3.5 py-2.5 flex items-center gap-2.5 text-[13px] text-amber-800 dark:text-amber-300">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>
              A conexão com o banco do Horus ainda não está ativa nesta empresa. Você já pode montar e salvar modelos; para executar consultas, ative a integração em Configurações.
            </span>
          </div>
        )}

        {isMaster && quota?.warning_80 && quota.status_message && (
          <div className="mt-3 rounded-xl border border-amber-200 dark:border-amber-900 bg-amber-50/70 dark:bg-amber-950/30 px-3.5 py-2 flex items-center gap-2.5 text-[13px] text-amber-800 dark:text-amber-300">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{quota.status_message}</span>
          </div>
        )}
      </div>

      {/* ── BARRA DE PROGRESSO SEGURA DE EXPORTAÇÃO (0% → 100% — REGRA 18 & 19) ─ */}
      {exportJob && (
        <div
          className={`w-full min-w-0 rounded-2xl border p-4 shadow-sm space-y-3 ${
            exportJob.status === 'completed'
              ? 'border-emerald-200 dark:border-emerald-900 bg-emerald-50/70 dark:bg-emerald-950/30'
              : exportJob.status === 'error'
              ? 'border-rose-200 dark:border-rose-900 bg-rose-50/80 dark:bg-rose-950/30'
              : exportJob.status === 'cancelled'
              ? 'border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900'
              : 'border-indigo-200 dark:border-indigo-900 bg-indigo-50/60 dark:bg-indigo-950/30'
          }`}
        >
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div className="flex items-start sm:items-center gap-2.5 min-w-0">
              {exportJob.status === 'running' ? (
                <Loader2 className="w-5 h-5 animate-spin text-indigo-600 dark:text-indigo-400 shrink-0 mt-0.5 sm:mt-0" />
              ) : exportJob.status === 'completed' ? (
                <ShieldCheck className="w-5 h-5 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5 sm:mt-0" />
              ) : (
                <AlertTriangle className="w-5 h-5 text-rose-600 dark:text-rose-400 shrink-0 mt-0.5 sm:mt-0" />
              )}
              <div className="min-w-0">
                <p className="text-sm font-bold text-slate-900 dark:text-white">
                  {exportJob.status === 'running'
                    ? `Gerando planilha ${exportJob.format === 'csv' ? 'CSV (Excel Brasil)' : 'Excel (.xlsx)'} em segundo plano...`
                    : exportJob.status === 'completed'
                    ? 'Exportação 100% concluída com segurança!'
                    : exportJob.status === 'cancelled'
                    ? 'Exportação cancelada com segurança'
                    : exportJob.error_guide?.title || 'Não foi possível concluir a exportação'}
                </p>
                <p className="text-[13px] text-slate-700 dark:text-slate-300 mt-0.5">
                  {exportJob.status === 'error'
                    ? exportJob.error_guide?.message || exportJob.error_message || exportJob.stage_label
                    : exportJob.stage_label}
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 shrink-0">
              {exportJob.status === 'running' && (
                <>
                  <span className="px-2.5 py-1 rounded-lg bg-white/80 dark:bg-slate-900/80 border border-indigo-200 dark:border-indigo-800 text-xs font-mono font-bold text-indigo-700 dark:text-indigo-300">
                    {exportJob.percent}% • {Math.round(exportJob.elapsed_seconds)}s
                  </span>
                  <button
                    type="button"
                    onClick={handleCancelExport}
                    className="px-3 py-1.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-rose-50 dark:hover:bg-rose-950/40 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:text-rose-700 cursor-pointer"
                  >
                    Cancelar
                  </button>
                </>
              )}
              {exportJob.status === 'completed' && exportJob.completed_safely && (
                <button
                  type="button"
                  onClick={() => downloadExportJobFile(exportJob)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shadow-xs cursor-pointer"
                >
                  <Download className="w-3.5 h-3.5" />
                  Baixar Planilha{exportJob.file_size_bytes > 0 ? ` (${formatFileSize(exportJob.file_size_bytes)})` : ''}
                </button>
              )}
              {exportJob.status === 'error' && (
                <>
                  <button
                    type="button"
                    onClick={() => handleExport(exportJob.format)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold cursor-pointer"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    Tentar Novamente
                  </button>
                  {exportJob.format === 'xlsx' && (
                    <button
                      type="button"
                      onClick={() => handleExport('csv')}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-emerald-300 dark:border-emerald-800 bg-white dark:bg-slate-900 hover:bg-emerald-50 text-emerald-700 dark:text-emerald-300 text-xs font-semibold cursor-pointer"
                    >
                      <FileSpreadsheet className="w-3.5 h-3.5" />
                      Usar CSV Rápido
                    </button>
                  )}
                </>
              )}
              {exportJob.status !== 'running' && (
                <button
                  type="button"
                  onClick={() => setExportJob(null)}
                  className="p-1.5 rounded-lg text-slate-500 hover:bg-white/60 dark:hover:bg-slate-800 cursor-pointer"
                  title="Fechar aviso"
                >
                  <X className="w-4 h-4" />
                </button>
              )}
            </div>
          </div>

          {/* Barra de progresso real */}
          {(exportJob.status === 'running' || exportJob.status === 'completed') && (
            <div className="space-y-1.5">
              <div className="w-full h-2.5 rounded-full bg-white/80 dark:bg-slate-900/80 overflow-hidden border border-slate-200/80 dark:border-slate-800">
                <div
                  style={{ width: `${Math.max(2, Math.min(100, exportJob.percent))}%` }}
                  className={`h-full rounded-full transition-all duration-500 ${
                    exportJob.status === 'completed'
                      ? 'bg-emerald-500'
                      : 'bg-indigo-600'
                  }`}
                />
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600 dark:text-slate-400">
                <span className="font-mono">
                  {exportJob.rows_processed > 0
                    ? exportJob.total_rows > 0
                      ? `${formatInt(exportJob.rows_processed)} de ${formatInt(exportJob.total_rows)} linhas processadas`
                      : `${formatInt(exportJob.rows_processed)} linhas processadas`
                    : 'Preparando lotes no servidor (operação segura — sem risco de queda de conexão)...'}
                </span>
                {exportJob.status === 'running' &&
                  exportJob.format === 'xlsx' &&
                  exportJob.total_rows >= 80000 && (
                    <span className="text-indigo-700 dark:text-indigo-300 font-medium">
                      Dica: para {formatInt(exportJob.total_rows)} linhas, o processamento roda com segurança no servidor — aguarde concluir ou prefira CSV Rápido para geração instantânea.
                    </span>
                  )}
              </div>
            </div>
          )}

          {/* Guia detalhado de possíveis causas e como corrigir (Regra 19) */}
          {exportJob.status === 'error' && exportJob.error_guide && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1">
              {exportJob.error_guide.possible_causes?.length > 0 && (
                <div className="rounded-xl bg-white/80 dark:bg-slate-900/70 border border-rose-200/70 dark:border-rose-900/60 p-3">
                  <p className="text-xs font-bold uppercase text-rose-700 dark:text-rose-300 mb-1.5">
                    Possíveis causas
                  </p>
                  <ul className="list-disc pl-4 space-y-1 text-[13px] text-slate-700 dark:text-slate-300">
                    {exportJob.error_guide.possible_causes.map((c, i) => (
                      <li key={i}>{c}</li>
                    ))}
                  </ul>
                </div>
              )}
              {exportJob.error_guide.suggested_actions?.length > 0 && (
                <div className="rounded-xl bg-white/80 dark:bg-slate-900/70 border border-indigo-200/70 dark:border-indigo-900/60 p-3">
                  <p className="text-xs font-bold uppercase text-indigo-700 dark:text-indigo-300 mb-1.5">
                    Como ajustar ou corrigir
                  </p>
                  <ul className="list-disc pl-4 space-y-1 text-[13px] text-slate-700 dark:text-slate-300">
                    {exportJob.error_guide.suggested_actions.map((a, i) => (
                      <li key={i}>{a}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* ── ABAS DE JORNADA (Alt+1 .. Alt+4) ───────────────────────────────── */}
      <div className="flex items-center gap-2 overflow-x-auto pb-1">
        {[
          { id: 1 as const, label: 'Assistente Guiado', shortcut: 'Alt+1', icon: Sparkles },
          { id: 2 as const, label: 'Colunas & Filtros', shortcut: 'Alt+2', icon: Columns3 },
          {
            id: 3 as const,
            label: result ? `Planilha (${formatInt(result.total_rows)})` : 'Planilha de Resultado',
            shortcut: 'Alt+3',
            icon: FileSpreadsheet,
          },
          {
            id: 4 as const,
            label: `Modelos (${templates.length + systemPresets.length})`,
            shortcut: 'Alt+4',
            icon: BookmarkCheck,
          },
        ].map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`shrink-0 inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-[13px] font-semibold border transition-colors cursor-pointer ${
                active
                  ? 'bg-indigo-600 text-white border-indigo-600 shadow-sm'
                  : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800'
              }`}
            >
              <Icon className="w-4 h-4" />
              <span>{tab.label}</span>
              <span
                className={`hidden md:inline-block px-1.5 py-0.5 rounded text-xs font-mono ${
                  active
                    ? 'bg-indigo-500/80 text-white'
                    : 'bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400'
                }`}
              >
                {tab.shortcut}
              </span>
            </button>
          );
        })}
      </div>

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* ETAPA 1 — ASSISTENTE GUIADO                                         */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {activeTab === 1 && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-8 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm flex flex-col min-h-[540px]">
            <div className="px-4 py-3 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-indigo-600" />
                <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                  Montagem Guiada por Perguntas
                </h2>
              </div>
              <button
                type="button"
                onClick={handleRestartWizard}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                Recomeçar
              </button>
            </div>

            <div className="flex-1 p-4 space-y-3 overflow-y-auto max-h-[430px]">
              {chatMessages.map((msg) => (
                <div
                  key={msg.id}
                  className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
                >
                  <div
                    className={`max-w-[88%] rounded-2xl px-4 py-2.5 text-[13px] leading-relaxed ${
                      msg.role === 'user'
                        ? 'bg-indigo-600 text-white'
                        : 'bg-slate-50 dark:bg-slate-800/80 border border-slate-200 dark:border-slate-700 text-slate-800 dark:text-slate-200'
                    }`}
                  >
                    <p>{msg.text}</p>
                    {isMaster && msg.notice && (
                      <p className="mt-1.5 text-xs text-amber-700 dark:text-amber-300 flex items-center gap-1">
                        <Info className="w-3.5 h-3.5 shrink-0" />
                        <span>{msg.notice}</span>
                      </p>
                    )}
                  </div>
                </div>
              ))}

              {nextQuestion && (
                <div className="rounded-2xl border border-indigo-200 dark:border-indigo-900 bg-indigo-50/50 dark:bg-indigo-950/30 p-4 space-y-3">
                  <div>
                    <p className="text-sm font-bold text-indigo-950 dark:text-indigo-200">
                      {nextQuestion.question}
                    </p>
                    {nextQuestion.helper && (
                      <p className="text-xs text-slate-600 dark:text-slate-400 mt-0.5">
                        {nextQuestion.helper}
                      </p>
                    )}
                  </div>

                  <div className="flex flex-wrap gap-2">
                    {nextQuestion.options.map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        disabled={assistantLoading}
                        onClick={() => handleQuickAnswer(opt)}
                        className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-indigo-200 dark:border-indigo-800 bg-white dark:bg-slate-900 hover:bg-indigo-600 hover:text-white hover:border-indigo-600 text-slate-800 dark:text-slate-200 text-[13px] font-semibold transition-colors cursor-pointer shadow-xs"
                      >
                        <span>{opt.label}</span>
                        {opt.badge && (
                          <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 text-xs font-medium">
                            {opt.badge}
                          </span>
                        )}
                      </button>
                    ))}
                  </div>

                  {nextQuestion.allow_date_range_input && (
                    <div className="pt-2 border-t border-indigo-200/70 dark:border-indigo-900/60 space-y-2">
                      <p className="text-xs font-bold uppercase text-indigo-900 dark:text-indigo-300 flex items-center gap-1.5">
                        <Calendar className="w-3.5 h-3.5" />
                        Ou selecione por período específico
                      </p>
                      <div className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-end">
                        <div className="sm:col-span-4">
                          <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                            Data Inicial
                          </label>
                          <input
                            type="date"
                            value={inlineDateFrom}
                            onChange={(e) => setInlineDateFrom(e.target.value)}
                            className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                          />
                        </div>
                        <div className="sm:col-span-4">
                          <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                            Data Final
                          </label>
                          <input
                            type="date"
                            value={inlineDateTo}
                            onChange={(e) => setInlineDateTo(e.target.value)}
                            className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                          />
                        </div>
                        <div className="sm:col-span-4">
                          <button
                            type="button"
                            disabled={!inlineDateFrom || !inlineDateTo || assistantLoading}
                            onClick={() =>
                              handleQuickAnswer({
                                id: 'date_range_custom',
                                label: `Período: ${formatIsoDateBR(inlineDateFrom)} até ${formatIsoDateBR(inlineDateTo)}`,
                                step: 'date_range',
                                value: { date_from: inlineDateFrom, date_to: inlineDateTo },
                              })
                            }
                            className="w-full px-4 py-2 rounded-xl bg-slate-900 dark:bg-indigo-600 hover:bg-slate-800 text-white text-[13px] font-semibold disabled:opacity-40 cursor-pointer"
                          >
                            Aplicar Período
                          </button>
                        </div>
                      </div>
                    </div>
                  )}

                  {nextQuestion.allow_text_input && (
                    <div className="flex flex-col sm:flex-row gap-2 pt-1">
                      <input
                        type="text"
                        list={
                          nextQuestion.step === 'genre_scope'
                            ? 'inline-genre-list'
                            : nextQuestion.step === 'publisher_scope'
                            ? 'inline-pub-list'
                            : undefined
                        }
                        value={inlineStepInput}
                        onFocus={() => {
                          if (nextQuestion.step === 'genre_scope' && genreSuggestions.length === 0) {
                            searchGenres(inlineStepInput);
                          }
                          if (nextQuestion.step === 'publisher_scope' && publisherSuggestions.length === 0) {
                            searchPublishers(inlineStepInput);
                          }
                        }}
                        onChange={(e) => {
                          setInlineStepInput(e.target.value);
                          if (nextQuestion.step === 'genre_scope' && e.target.value.length >= 2) {
                            searchGenres(e.target.value);
                          }
                          if (nextQuestion.step === 'publisher_scope' && e.target.value.length >= 2) {
                            searchPublishers(e.target.value);
                          }
                        }}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' && inlineStepInput.trim()) {
                            handleQuickAnswer({
                              id: 'inline_custom',
                              label: inlineStepInput.trim(),
                              step: nextQuestion.step,
                              value: inlineStepInput.trim(),
                            });
                            setInlineStepInput('');
                          }
                        }}
                        placeholder={nextQuestion.text_placeholder || 'Digite para filtrar...'}
                        className="flex-1 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      />
                      {nextQuestion.step === 'genre_scope' && (
                        <datalist id="inline-genre-list">
                          {genreSuggestions.map((g) => (
                            <option key={g.cod_genero} value={g.nome} />
                          ))}
                        </datalist>
                      )}
                      {nextQuestion.step === 'publisher_scope' && (
                        <datalist id="inline-pub-list">
                          {publisherSuggestions.map((p) => (
                            <option key={p.cod_editora} value={p.nome} />
                          ))}
                        </datalist>
                      )}
                      <button
                        type="button"
                        disabled={!inlineStepInput.trim() || assistantLoading}
                        onClick={() => {
                          handleQuickAnswer({
                            id: 'inline_custom',
                            label: inlineStepInput.trim(),
                            step: nextQuestion.step,
                            value: inlineStepInput.trim(),
                          });
                          setInlineStepInput('');
                        }}
                        className="px-4 py-2 rounded-xl bg-slate-900 dark:bg-indigo-600 text-white text-[13px] font-semibold disabled:opacity-40 cursor-pointer"
                      >
                        Aplicar Filtro
                      </button>
                    </div>
                  )}
                </div>
              )}

              {readyToRun && !nextQuestion && (
                <div className="rounded-2xl border border-emerald-200 dark:border-emerald-900 bg-emerald-50/60 dark:bg-emerald-950/30 p-3.5 flex items-center gap-2.5 text-[13px] text-emerald-900 dark:text-emerald-200">
                  <ShieldCheck className="w-5 h-5 text-emerald-600 shrink-0" />
                  <span>
                    Relatório estruturado e pronto! Clique em <strong>Executar (F2)</strong> no topo para gerar a planilha ou personalize colunas em <strong>Colunas &amp; Filtros (Alt+2)</strong>.
                  </span>
                </div>
              )}
              <div ref={chatEndRef} />
            </div>

            <div className="p-4 border-t border-slate-100 dark:border-slate-800 space-y-2.5 bg-slate-50/50 dark:bg-slate-950/40 rounded-b-2xl">
              <div className="flex items-center gap-2 overflow-x-auto pb-1">
                <span className="text-xs font-semibold text-slate-500 shrink-0">Exemplos:</span>
                {QUICK_PROMPTS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    disabled={assistantLoading}
                    onClick={() => sendAssistantPrompt(q)}
                    className="shrink-0 px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-indigo-400 text-xs font-medium text-slate-700 dark:text-slate-300 cursor-pointer"
                  >
                    {q}
                  </button>
                ))}
              </div>

              <div className="flex gap-2">
                <input
                  type="text"
                  value={promptInput}
                  onChange={(e) => setPromptInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      sendAssistantPrompt();
                    }
                  }}
                  placeholder="Peça em português: fluxo de caixa, contas a pagar por despesa, vendas por local, notas fiscais ou estoque..."
                  className="flex-1 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3.5 py-2.5 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
                <button
                  type="button"
                  disabled={!promptInput.trim() || assistantLoading}
                  onClick={() => sendAssistantPrompt()}
                  className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-slate-900 dark:bg-indigo-600 hover:bg-slate-800 dark:hover:bg-indigo-700 disabled:opacity-40 text-white text-[13px] font-semibold cursor-pointer"
                >
                  {assistantLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
                  <span className="hidden sm:inline">Enviar</span>
                </button>
              </div>
              {isMaster && quota?.blocked && quota.status_message && (
                <p className="text-xs text-slate-500 dark:text-slate-400">{quota.status_message}</p>
              )}
            </div>
          </div>

          {/* Resumo em Montagem */}
          <div className="lg:col-span-4 space-y-4">
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                  Resumo em Montagem
                </h2>
                <button
                  type="button"
                  onClick={() => setActiveTab(2)}
                  className="text-xs font-semibold text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer"
                >
                  Personalizar (Alt+2)
                </button>
              </div>

              <div className="space-y-3 text-[13px]">
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-100 dark:border-slate-800">
                  <p className="text-xs font-semibold text-slate-500 uppercase">Assunto</p>
                  <p className="font-semibold text-slate-900 dark:text-white mt-0.5">
                    {currentDataset?.label || spec.dataset_id}
                  </p>
                </div>

                {currentDataset?.supports_branches && (
                  <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-100 dark:border-slate-800">
                    <p className="text-xs font-semibold text-slate-500 uppercase">Filiais Selecionadas</p>
                    <p className="font-semibold text-slate-900 dark:text-white mt-0.5 flex items-center gap-1.5">
                      <Building2 className="w-4 h-4 text-indigo-600 shrink-0" />
                      <span>{selectedBranchesLabel}</span>
                    </p>
                  </div>
                )}

                {currentDataset?.supports_date_range && (
                  <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-100 dark:border-slate-800 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs font-semibold text-slate-500 uppercase flex items-center gap-1.5">
                        <Calendar className="w-3.5 h-3.5 text-indigo-600" />
                        Período
                      </p>
                      {(spec.date_from || spec.date_to) && (
                        <span className="text-xs font-mono font-semibold text-indigo-700 dark:text-indigo-300">
                          {formatIsoDateBR(spec.date_from)} → {formatIsoDateBR(spec.date_to)}
                        </span>
                      )}
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        type="date"
                        aria-label="Data Inicial"
                        value={spec.date_from || ''}
                        onChange={(e) => setSpec((p) => ({ ...p, date_from: e.target.value || null }))}
                        className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1.5 text-xs font-mono text-slate-900 dark:text-white"
                      />
                      <input
                        type="date"
                        aria-label="Data Final"
                        value={spec.date_to || ''}
                        onChange={(e) => setSpec((p) => ({ ...p, date_to: e.target.value || null }))}
                        className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1.5 text-xs font-mono text-slate-900 dark:text-white"
                      />
                    </div>
                  </div>
                )}

                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-100 dark:border-slate-800">
                  <p className="text-xs font-semibold text-slate-500 uppercase">Visão / Agrupamento</p>
                  <p className="font-semibold text-slate-900 dark:text-white mt-0.5 flex items-center gap-1.5">
                    <Layers className="w-4 h-4 text-indigo-600 shrink-0" />
                    <span>{groupModes.find((m) => m.id === spec.group_by)?.label || spec.group_by}</span>
                  </p>
                </div>

                {/* Ordenação rápida antes de gerar */}
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-100 dark:border-slate-800 space-y-2">
                  <p className="text-xs font-semibold text-slate-500 uppercase flex items-center gap-1.5">
                    <ArrowUpDown className="w-3.5 h-3.5 text-indigo-600" />
                    Ordenação (antes de gerar)
                  </p>
                  <div className="grid grid-cols-1 sm:grid-cols-12 gap-2">
                    <select
                      aria-label="Ordenar relatório por"
                      value={spec.sort_by}
                      onChange={(e) => setSpec((p) => ({ ...p, sort_by: e.target.value }))}
                      className="sm:col-span-7 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-semibold text-slate-900 dark:text-white"
                    >
                      {allowedFieldsForMode
                        .filter((f) => f.sortable)
                        .map((f) => (
                          <option key={f.key} value={f.key}>
                            {f.label}
                          </option>
                        ))}
                    </select>
                    <select
                      aria-label="Direção da ordenação"
                      value={spec.sort_dir}
                      onChange={(e) =>
                        setSpec((p) => ({ ...p, sort_dir: e.target.value as 'ASC' | 'DESC' }))
                      }
                      className="sm:col-span-5 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1.5 text-xs font-semibold text-slate-900 dark:text-white"
                    >
                      <option value="DESC">Maior → Menor</option>
                      <option value="ASC">A → Z / Menor</option>
                    </select>
                  </div>
                </div>

                <div>
                  <p className="text-xs font-semibold text-slate-500 uppercase mb-1.5">
                    Colunas ({spec.columns.length})
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {spec.columns.map((c) => (
                      <span
                        key={c}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-indigo-50 dark:bg-indigo-950/50 border border-indigo-100 dark:border-indigo-900 text-xs font-semibold text-indigo-800 dark:text-indigo-300"
                      >
                        {fieldMap[c]?.label || c}
                        {spec.columns.length > 1 && (
                          <button
                            type="button"
                            onClick={() => handleToggleColumn(c)}
                            className="hover:text-rose-600 cursor-pointer"
                            aria-label={`Remover ${c}`}
                          >
                            <X className="w-3 h-3" />
                          </button>
                        )}
                      </span>
                    ))}
                  </div>
                </div>

                <div>
                  <p className="text-xs font-semibold text-slate-500 uppercase mb-1.5">
                    Filtros Ativos ({spec.filters.length})
                  </p>
                  {spec.filters.length === 0 ? (
                    <p className="text-xs text-slate-500">Nenhum filtro adicional aplicado.</p>
                  ) : (
                    <div className="space-y-1.5">
                      {spec.filters.map((f, idx) => (
                        <div
                          key={`${f.field}-${idx}`}
                          className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-xs"
                        >
                          <span className="font-medium text-slate-800 dark:text-slate-200">
                            <strong>{fieldMap[f.field]?.label || f.field}</strong>{' '}
                            {operators.find((o) => o.id === f.operator)?.label || f.operator}{' '}
                            <span className="font-mono text-indigo-700 dark:text-indigo-300">
                              {fieldMap[f.field]?.type === 'currency'
                                ? formatMoney(Number(f.value))
                                : fieldMap[f.field]?.type === 'percent'
                                ? formatPercent(Number(f.value))
                                : String(f.value)}
                            </span>
                          </span>
                          <button
                            type="button"
                            onClick={() => handleRemoveFilter(idx)}
                            className="text-slate-400 hover:text-rose-600 cursor-pointer"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>

            {roadmapNote && (
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/60 p-3.5 text-xs text-slate-600 dark:text-slate-400 flex items-start gap-2">
                <DatabaseZap className="w-4 h-4 text-slate-500 shrink-0 mt-0.5" />
                <span>{roadmapNote}</span>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* ETAPA 2 — CONSTRUTOR MANUAL                                         */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {activeTab === 2 && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-5 space-y-4">
            {/* Filiais */}
            {currentDataset?.supports_branches && (
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-3">
                <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                  <Building2 className="w-4 h-4 text-indigo-600" />
                  1. Filiais
                </h2>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => handleToggleBranch('ALL')}
                    className={`px-3 py-1.5 rounded-xl text-[13px] font-semibold border transition-colors cursor-pointer ${
                      spec.branch_ids.length === 0
                        ? 'bg-indigo-600 text-white border-indigo-600'
                        : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700'
                    }`}
                  >
                    Todas as filiais ({branches.length})
                  </button>
                  {branches.map((b) => {
                    const active = spec.branch_ids.includes(b.id);
                    return (
                      <button
                        key={b.id}
                        type="button"
                        onClick={() => handleToggleBranch(b.id)}
                        className={`px-3 py-1.5 rounded-xl text-[13px] font-semibold border transition-colors cursor-pointer text-left ${
                          active
                            ? 'bg-indigo-600 text-white border-indigo-600'
                            : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-indigo-400'
                        }`}
                      >
                        {b.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Período (Vendas / Financeiro) */}
            {currentDataset?.supports_date_range && (
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                    <Calendar className="w-4 h-4 text-indigo-600" />
                    Período {currentDataset.requires_date_range ? '(Obrigatório)' : '(Opcional — Vencimento)'}
                  </h2>
                  {!currentDataset.requires_date_range && (spec.date_from || spec.date_to) && (
                    <button
                      type="button"
                      onClick={() => setSpec((p) => ({ ...p, date_from: null, date_to: null }))}
                      className="text-xs font-semibold text-rose-600 hover:underline cursor-pointer"
                    >
                      Limpar datas
                    </button>
                  )}
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {[
                    { label: '7 dias', days: 7 },
                    { label: '30 dias', days: 30 },
                    { label: '90 dias', days: 90 },
                  ].map((d) => (
                    <button
                      key={d.days}
                      type="button"
                      onClick={() => {
                        const r = isoDateDaysAgo(d.days);
                        setSpec((p) => ({ ...p, date_from: r.from, date_to: r.to }));
                      }}
                      className="px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-300 hover:border-indigo-400 cursor-pointer"
                    >
                      Últimos {d.label}
                    </button>
                  ))}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <div>
                    <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                      Data Inicial
                    </label>
                    <input
                      type="date"
                      value={spec.date_from || ''}
                      onChange={(e) => setSpec((p) => ({ ...p, date_from: e.target.value || null }))}
                      className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                      Data Final
                    </label>
                    <input
                      type="date"
                      value={spec.date_to || ''}
                      onChange={(e) => setSpec((p) => ({ ...p, date_to: e.target.value || null }))}
                      className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                    />
                  </div>
                </div>
              </div>
            )}

            {/* Agrupamento */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <Layers className="w-4 h-4 text-indigo-600" />
                2. Nível de Agrupamento
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {groupModes.map((m) => {
                  const active = spec.group_by === m.id;
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => handleChangeGroupMode(m.id)}
                      className={`p-3 rounded-xl border text-left transition-colors cursor-pointer ${
                        active
                          ? 'border-indigo-600 bg-indigo-50/70 dark:bg-indigo-950/40'
                          : 'border-slate-200 dark:border-slate-800 hover:border-slate-300'
                      }`}
                    >
                      <p className="text-[13px] font-bold text-slate-900 dark:text-white">{m.label}</p>
                      <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{m.description}</p>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Catálogo de Campos */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <Columns3 className="w-4 h-4 text-indigo-600" />
                3. Catálogo de Campos
              </h2>
              <div className="relative">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={fieldSearch}
                  onChange={(e) => setFieldSearch(e.target.value)}
                  placeholder="Buscar campo..."
                  className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>

              <div className="space-y-3 max-h-[360px] overflow-y-auto pr-1">
                {Object.entries(groupedCatalogFields).map(([grp, grpFields]) => (
                  <div key={grp} className="space-y-1.5">
                    <p className="text-xs font-bold uppercase text-slate-500 dark:text-slate-400">
                      {grp}
                    </p>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                      {grpFields.map((f) => {
                        const checked = spec.columns.includes(f.key);
                        return (
                          <button
                            key={f.key}
                            type="button"
                            onClick={() => handleToggleColumn(f.key)}
                            className={`flex items-center justify-between gap-2 px-3 py-2 rounded-xl border text-[13px] font-medium transition-colors cursor-pointer ${
                              checked
                                ? 'bg-indigo-50 dark:bg-indigo-950/40 border-indigo-400 text-indigo-900 dark:text-indigo-200'
                                : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800'
                            }`}
                          >
                            <span className="truncate">{f.label}</span>
                            {checked && <Check className="w-4 h-4 text-indigo-600 shrink-0" />}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="lg:col-span-7 space-y-4">
            {/* Ordem das Colunas */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                Ordem das Colunas na Planilha ({spec.columns.length})
              </h2>
              <div className="flex flex-wrap gap-2">
                {spec.columns.map((colKey, idx) => (
                  <div
                    key={colKey}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-[13px] font-semibold text-slate-800 dark:text-slate-200"
                  >
                    <span className="text-xs font-mono text-slate-400">{idx + 1}.</span>
                    <span>{fieldMap[colKey]?.label || colKey}</span>
                    <button
                      type="button"
                      disabled={idx === 0}
                      onClick={() => handleMoveColumn(colKey, -1)}
                      className="p-0.5 text-slate-500 hover:text-indigo-600 disabled:opacity-25 cursor-pointer"
                      title="Mover para esquerda"
                    >
                      <ArrowUp className="w-3.5 h-3.5 -rotate-90" />
                    </button>
                    <button
                      type="button"
                      disabled={idx === spec.columns.length - 1}
                      onClick={() => handleMoveColumn(colKey, 1)}
                      className="p-0.5 text-slate-500 hover:text-indigo-600 disabled:opacity-25 cursor-pointer"
                      title="Mover para direita"
                    >
                      <ArrowDown className="w-3.5 h-3.5 -rotate-90" />
                    </button>
                    {spec.columns.length > 1 && (
                      <button
                        type="button"
                        onClick={() => handleToggleColumn(colKey)}
                        className="p-0.5 text-slate-400 hover:text-rose-600 cursor-pointer"
                        title="Remover coluna"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>

            {/* Filtros Dinâmicos */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                  <Filter className="w-4 h-4 text-indigo-600" />
                  Filtros do Relatório ({spec.filters.length})
                </h2>
                <button
                  type="button"
                  onClick={handleAddFilter}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-100 dark:bg-slate-800 hover:bg-indigo-50 dark:hover:bg-indigo-950/50 text-[13px] font-semibold text-indigo-700 dark:text-indigo-300 cursor-pointer"
                >
                  <Plus className="w-4 h-4" />
                  Adicionar Filtro
                </button>
              </div>

              {spec.filters.length === 0 ? (
                <p className="text-[13px] text-slate-500 py-3">
                  Nenhum filtro ativo. Clique em <strong>Adicionar Filtro</strong> para refinar a consulta.
                </p>
              ) : (
                <div className="space-y-2.5">
                  {spec.filters.map((flt, idx) => {
                    const meta = fieldMap[flt.field];
                    const fType: FieldType = meta?.type || 'text';
                    const validOps = operators.filter((op) => op.types.includes(fType));
                    const enumOptions = meta?.enum_options;
                    const useEnumDropdown =
                      Boolean(enumOptions && enumOptions.length > 0) &&
                      (flt.operator === 'eq' || flt.operator === 'neq');
                    const isEnumStatus = flt.field === 'status_titulo';
                    const isEnumTipoPessoa = flt.field === 'tipo_pessoa';
                    const isEnumCliSit = flt.field === 'situacao' && spec.dataset_id === 'clientes_cnpj';

                    return (
                      <div
                        key={`flt-${idx}`}
                        className="grid grid-cols-1 md:grid-cols-12 gap-2 items-center p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700"
                      >
                        <select
                          value={flt.field}
                          onChange={(e) => handleUpdateFilter(idx, { field: e.target.value })}
                          className="md:col-span-4 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-2 text-[13px] text-slate-900 dark:text-white"
                        >
                          {fields
                            .filter((f) => f.filterable)
                            .map((f) => (
                              <option key={f.key} value={f.key}>
                                {f.label}
                              </option>
                            ))}
                        </select>

                        <select
                          value={flt.operator}
                          disabled={isEnumStatus || isEnumTipoPessoa || isEnumCliSit}
                          onChange={(e) =>
                            handleUpdateFilter(idx, { operator: e.target.value as FilterOperator })
                          }
                          className="md:col-span-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-2 text-[13px] text-slate-900 dark:text-white disabled:opacity-60"
                        >
                          {validOps.map((op) => (
                            <option key={op.id} value={op.id}>
                              {op.label}
                            </option>
                          ))}
                        </select>

                        <div className="md:col-span-4">
                          {useEnumDropdown && enumOptions ? (
                            <select
                              value={String(flt.value || enumOptions[0].value)}
                              onChange={(e) => handleUpdateFilter(idx, { value: e.target.value })}
                              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-2 text-[13px] text-slate-900 dark:text-white"
                            >
                              {!enumOptions.some((o) => o.value === String(flt.value)) && flt.value ? (
                                <option value={String(flt.value)}>{String(flt.value)}</option>
                              ) : null}
                              {enumOptions.map((opt) => (
                                <option key={opt.value} value={opt.value}>
                                  {opt.label}
                                </option>
                              ))}
                            </select>
                          ) : isEnumTipoPessoa ? (
                            <select
                              value={String(flt.value || 'PJ')}
                              onChange={(e) => handleUpdateFilter(idx, { operator: 'eq', value: e.target.value })}
                              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-2 text-[13px] text-slate-900 dark:text-white"
                            >
                              <option value="PJ">Pessoa Jurídica (CNPJ)</option>
                              <option value="PF">Pessoa Física (CPF)</option>
                            </select>
                          ) : isEnumCliSit ? (
                            <select
                              value={String(flt.value || 'ATIVO')}
                              onChange={(e) => handleUpdateFilter(idx, { operator: 'eq', value: e.target.value })}
                              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-2 text-[13px] text-slate-900 dark:text-white"
                            >
                              <option value="ATIVO">Somente Ativos</option>
                              <option value="INATIVO">Somente Inativos</option>
                            </select>
                          ) : fType === 'currency' ? (
                            <CurrencyInput
                              value={Number(flt.value) || 0}
                              onChangeValue={(v) => handleUpdateFilter(idx, { value: v })}
                              prefixStr="R$ "
                              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] font-mono text-slate-900 dark:text-white"
                            />
                          ) : fType === 'percent' ? (
                            <CurrencyInput
                              value={Number(flt.value) || 0}
                              onChangeValue={(v) => handleUpdateFilter(idx, { value: v })}
                              suffixStr="%"
                              max={100}
                              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] font-mono text-slate-900 dark:text-white"
                            />
                          ) : fType === 'decimal' ? (
                            <CurrencyInput
                              value={Number(flt.value) || 0}
                              onChangeValue={(v) => handleUpdateFilter(idx, { value: v })}
                              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] font-mono text-slate-900 dark:text-white"
                            />
                          ) : fType === 'integer' ? (
                            <input
                              type="text"
                              inputMode="numeric"
                              value={String(flt.value ?? '')}
                              onChange={(e) => {
                                const cleaned = e.target.value.replace(/[^0-9-]/g, '');
                                handleUpdateFilter(idx, {
                                  value: cleaned === '' || cleaned === '-' ? cleaned : Number(cleaned),
                                });
                              }}
                              placeholder="0"
                              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] font-mono text-slate-900 dark:text-white"
                            />
                          ) : (
                            <div className="relative">
                              <input
                                type="text"
                                list={
                                  flt.field === 'editora'
                                    ? `pub-list-${idx}`
                                    : flt.field === 'assunto'
                                    ? `genre-list-${idx}`
                                    : flt.field === 'local_estoque' || flt.field === 'cod_local'
                                    ? `loc-list-${idx}`
                                    : undefined
                                }
                                value={String(flt.value ?? '')}
                                onFocus={() => {
                                  if (flt.field === 'editora' && publisherSuggestions.length === 0) {
                                    searchPublishers(String(flt.value || ''));
                                  }
                                  if (flt.field === 'assunto' && genreSuggestions.length === 0) {
                                    searchGenres(String(flt.value || ''));
                                  }
                                  if (
                                    (flt.field === 'local_estoque' || flt.field === 'cod_local') &&
                                    stockLocationSuggestions.length === 0
                                  ) {
                                    searchStockLocations(String(flt.value || ''));
                                  }
                                }}
                                onChange={(e) => {
                                  handleUpdateFilter(idx, { value: e.target.value });
                                  if (flt.field === 'editora' && e.target.value.length >= 2) {
                                    searchPublishers(e.target.value);
                                  }
                                  if (flt.field === 'assunto' && e.target.value.length >= 2) {
                                    searchGenres(e.target.value);
                                  }
                                  if (
                                    (flt.field === 'local_estoque' || flt.field === 'cod_local') &&
                                    e.target.value.length >= 2
                                  ) {
                                    searchStockLocations(e.target.value);
                                  }
                                }}
                                placeholder={
                                  flt.field === 'editora'
                                    ? 'Digite a editora...'
                                    : flt.field === 'assunto'
                                    ? 'Digite o gênero / assunto...'
                                    : flt.field === 'local_estoque'
                                    ? 'Digite o nome do local de estoque...'
                                    : flt.field === 'cod_local'
                                    ? 'Código do local (ex.: 12)...'
                                    : 'Digite o valor...'
                                }
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                              />
                              {flt.field === 'editora' && (
                                <datalist id={`pub-list-${idx}`}>
                                  {publisherSuggestions.map((p) => (
                                    <option key={p.cod_editora} value={p.nome} />
                                  ))}
                                </datalist>
                              )}
                              {flt.field === 'assunto' && (
                                <datalist id={`genre-list-${idx}`}>
                                  {genreSuggestions.map((g) => (
                                    <option key={g.cod_genero} value={g.nome} />
                                  ))}
                                </datalist>
                              )}
                              {(flt.field === 'local_estoque' || flt.field === 'cod_local') && (
                                <datalist id={`loc-list-${idx}`}>
                                  {stockLocationSuggestions.map((loc) => (
                                    <option
                                      key={loc.cod_local}
                                      value={flt.field === 'cod_local' ? String(loc.cod_local) : loc.nome}
                                    >
                                      {loc.cod_local} — {loc.nome}
                                    </option>
                                  ))}
                                </datalist>
                              )}
                              {((flt.field === 'editora' && loadingPublishers) ||
                                (flt.field === 'assunto' && loadingGenres) ||
                                ((flt.field === 'local_estoque' || flt.field === 'cod_local') &&
                                  loadingStockLocations)) && (
                                <Loader2 className="w-3.5 h-3.5 animate-spin text-slate-400 absolute right-2.5 top-1/2 -translate-y-1/2" />
                              )}
                            </div>
                          )}
                        </div>

                        <div className="md:col-span-1 flex justify-end">
                          <button
                            type="button"
                            onClick={() => handleRemoveFilter(idx)}
                            className="p-2 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/30 cursor-pointer"
                            title="Remover filtro"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Ordenação */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white mb-3 flex items-center gap-2">
                <ArrowUpDown className="w-4 h-4 text-indigo-600" />
                Ordenação e Tamanho da Página
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Ordenar por
                  </label>
                  <select
                    value={spec.sort_by}
                    onChange={(e) => setSpec((prev) => ({ ...prev, sort_by: e.target.value }))}
                    className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                  >
                    {allowedFieldsForMode
                      .filter((f) => f.sortable)
                      .map((f) => (
                        <option key={f.key} value={f.key}>
                          {f.label}
                        </option>
                      ))}
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Direção
                  </label>
                  <select
                    value={spec.sort_dir}
                    onChange={(e) =>
                      setSpec((prev) => ({ ...prev, sort_dir: e.target.value as 'ASC' | 'DESC' }))
                    }
                    className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                  >
                    <option value="DESC">Decrescente (Maior → Menor)</option>
                    <option value="ASC">Crescente (A → Z / Menor → Maior)</option>
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Linhas por página
                  </label>
                  <select
                    value={spec.limit}
                    onChange={(e) => setSpec((prev) => ({ ...prev, limit: Number(e.target.value) }))}
                    className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                  >
                    <option value={50}>50 registros</option>
                    <option value={100}>100 registros</option>
                    <option value={200}>200 registros</option>
                  </select>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* ETAPA 3 — PLANILHA RESULTADO                                        */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {activeTab === 3 && (
        <div className="space-y-4 w-full min-w-0 max-w-full">
          {/* Barra de carregamento ao vivo durante execução do relatório */}
          {executing && (
            <div className="rounded-2xl border border-indigo-200 dark:border-indigo-900 bg-indigo-50/70 dark:bg-indigo-950/30 p-4 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <Loader2 className="w-5 h-5 animate-spin text-indigo-600 dark:text-indigo-400 shrink-0" />
                  <div>
                    <p className="text-sm font-bold text-indigo-950 dark:text-indigo-100">
                      Consultando {currentDataset?.label || 'relatório'} no Horus Direct...
                    </p>
                    <p className="text-xs text-indigo-800/80 dark:text-indigo-300">
                      {executeElapsedSec < 4
                        ? 'Conectando em modo somente-leitura e aplicando seus filtros...'
                        : executeElapsedSec < 12
                        ? 'Consolidando totais e paginando os dados em tempo real...'
                        : 'Consulta de alto volume em andamento com segurança — aguarde alguns instantes...'}
                    </p>
                  </div>
                </div>
                <span className="px-2.5 py-1 rounded-lg bg-white/80 dark:bg-slate-900/80 border border-indigo-200 dark:border-indigo-800 text-xs font-mono font-bold text-indigo-700 dark:text-indigo-300">
                  {executeElapsedSec}s
                </span>
              </div>
              <div className="w-full h-2 rounded-full bg-white/80 dark:bg-slate-900/80 overflow-hidden">
                <div
                  style={{ width: `${Math.min(92, 18 + executeElapsedSec * 7)}%` }}
                  className="h-full rounded-full bg-indigo-600 transition-all duration-500"
                />
              </div>
            </div>
          )}

          {/* Card de Erro Orientativo (Regra 19) */}
          {(executeErrorGuide || executeError) && (
            <div className="rounded-2xl border border-rose-200 dark:border-rose-900 bg-rose-50/80 dark:bg-rose-950/30 p-4 space-y-3 text-[13px] text-rose-900 dark:text-rose-200">
              <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                  <AlertTriangle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
                  <div>
                    <p className="text-sm font-bold">
                      {executeErrorGuide?.title || 'Não foi possível consultar o relatório'}
                    </p>
                    <p className="mt-0.5 text-[13px]">
                      {executeErrorGuide?.message || executeError}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => executeReport(spec, 1)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold cursor-pointer"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    Tentar Novamente
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveTab(2)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 text-xs font-semibold cursor-pointer"
                  >
                    <Filter className="w-3.5 h-3.5" />
                    Ajustar Filtros
                  </button>
                </div>
              </div>

              {executeErrorGuide && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {executeErrorGuide.possible_causes?.length > 0 && (
                    <div className="rounded-xl bg-white/80 dark:bg-slate-900/70 border border-rose-200/70 dark:border-rose-900/60 p-3">
                      <p className="text-xs font-bold uppercase text-rose-700 dark:text-rose-300 mb-1.5">
                        Possíveis causas
                      </p>
                      <ul className="list-disc pl-4 space-y-1 text-[13px] text-slate-700 dark:text-slate-300">
                        {executeErrorGuide.possible_causes.map((c, i) => (
                          <li key={i}>{c}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {executeErrorGuide.suggested_actions?.length > 0 && (
                    <div className="rounded-xl bg-white/80 dark:bg-slate-900/70 border border-indigo-200/70 dark:border-indigo-900/60 p-3">
                      <p className="text-xs font-bold uppercase text-indigo-700 dark:text-indigo-300 mb-1.5">
                        Como ajustar ou corrigir
                      </p>
                      <ul className="list-disc pl-4 space-y-1 text-[13px] text-slate-700 dark:text-slate-300">
                        {executeErrorGuide.suggested_actions.map((a, i) => (
                          <li key={i}>{a}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {!result && !executing && !executeError && (
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-8 text-center space-y-2">
              <FileSpreadsheet className="w-10 h-10 text-slate-300 dark:text-slate-700 mx-auto" />
              <p className="text-sm font-bold text-slate-800 dark:text-slate-200">
                Nenhum relatório executado ainda
              </p>
              <p className="text-[13px] text-slate-500">
                Clique em <strong>Executar (F2)</strong> no topo para consultar os dados em tempo real.
              </p>
            </div>
          )}

          {result && (
            <>
              {/* KPIs Dinâmicos do Domínio */}
              <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3 w-full min-w-0">
                {result.kpi_cards.map((kpi, idx) => {
                  const isCashflow = result.spec.dataset_id === 'fluxo_caixa';
                  const valueColorClass = isCashflow
                    ? idx === 0
                      ? 'text-emerald-700 dark:text-emerald-400'
                      : idx === 1
                      ? 'text-rose-700 dark:text-rose-400'
                      : Number(kpi.value) < 0
                      ? 'text-rose-600 dark:text-rose-400'
                      : 'text-emerald-700 dark:text-emerald-400'
                    : idx === 1
                    ? 'text-indigo-700 dark:text-indigo-400'
                    : idx === 2
                    ? 'text-emerald-700 dark:text-emerald-400'
                    : 'text-slate-900 dark:text-white';
                  return (
                    <div
                      key={`${kpi.title}-${idx}`}
                      className="min-w-0 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4"
                    >
                      <p className="text-xs font-semibold text-slate-500 uppercase truncate">{kpi.title}</p>
                      <p className={`text-base sm:text-lg font-bold font-mono mt-1 truncate ${valueColorClass}`}>
                        {formatMetric(kpi.value, kpi.type)}
                      </p>
                      {kpi.sub_label && (
                        <p className="text-xs text-slate-500 mt-0.5">
                          {kpi.sub_label}
                          {kpi.sub_value !== null && kpi.sub_value !== undefined && kpi.sub_type ? (
                            <>
                              :{' '}
                              <span
                                className={`font-mono font-semibold ${
                                  isCashflow && idx >= 2 && Number(kpi.sub_value) < 0
                                    ? 'text-rose-600 dark:text-rose-400'
                                    : 'text-slate-700 dark:text-slate-300'
                                }`}
                              >
                                {formatMetric(kpi.sub_value, kpi.sub_type)}
                              </span>
                            </>
                          ) : null}
                        </p>
                      )}
                    </div>
                  );
                })}
              </div>

              {/* Faixa de Resumo */}
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/70 px-3.5 py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs text-slate-600 dark:text-slate-400">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="font-semibold text-slate-800 dark:text-slate-200">
                    Atualizado em {result.applied_rule.executed_at_brt} ({(result.applied_rule.duration_ms / 1000).toFixed(2)}s)
                  </span>
                  {result.applied_rule.branches_used.length > 0 && (
                    <span>• Filiais: {result.applied_rule.branches_used.join(' | ')}</span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => setShowRuleModal(true)}
                  className="inline-flex items-center gap-1.5 font-semibold text-indigo-600 dark:text-indigo-400 hover:underline shrink-0 cursor-pointer"
                >
                  <ShieldCheck className="w-4 h-4" />
                  Detalhes da Consulta
                </button>
              </div>

              {/* Gráfico Interativo de Fluxo de Caixa (A Receber × A Pagar / Recebido × Pago) */}
              {result.spec.dataset_id === 'fluxo_caixa' &&
                result.spec.group_by !== 'NONE' &&
                result.rows.length > 0 && (
                  <CashflowChart
                    rows={result.rows}
                    groupBy={result.spec.group_by}
                    selectedRowIndex={selectedRowIndex}
                    onSelectRow={(idx) => setSelectedRowIndex(idx)}
                  />
                )}

              {/* Dica de Drill-Down em Notas Fiscais */}
              {result.spec.dataset_id === 'notas_fiscais' && result.spec.group_by === 'NONE' && result.rows.length > 0 && (
                <div className="rounded-xl border border-indigo-200 dark:border-indigo-900 bg-indigo-50/70 dark:bg-indigo-950/30 px-3.5 py-2 flex items-center gap-2 text-xs text-indigo-900 dark:text-indigo-200">
                  <Receipt className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
                  <span>
                    Clique em qualquer nota fiscal (ou pressione <strong>Enter</strong> na linha selecionada) para abrir <strong>volumes, status financeiro (títulos) e todos os itens da nota</strong>.
                  </span>
                </div>
              )}

              {/* Grade Estilo Excel */}
              <div className="w-full max-w-full overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
                <table className="min-w-full divide-y divide-slate-200 dark:divide-slate-800">
                  <thead className="bg-slate-50 dark:bg-slate-950 sticky top-0 z-10">
                    <tr>
                      <th className="px-3 py-2.5 text-left text-xs font-bold text-slate-500 w-12">
                        #
                      </th>
                      {result.columns.map((col) => {
                        const isSorted = spec.sort_by === col.key;
                        return (
                          <th
                            key={col.key}
                            onClick={() => handleSortHeader(col.key)}
                            className={`px-3 py-2.5 text-xs font-bold uppercase tracking-wide text-slate-700 dark:text-slate-300 select-none whitespace-nowrap ${
                              col.align === 'right'
                                ? 'text-right'
                                : col.align === 'center'
                                ? 'text-center'
                                : 'text-left'
                            } ${col.sortable ? 'cursor-pointer hover:bg-slate-100 dark:hover:bg-slate-800' : ''}`}
                          >
                            <span className="inline-flex items-center gap-1">
                              {col.label}
                              {isSorted &&
                                (spec.sort_dir === 'ASC' ? (
                                  <ArrowUp className="w-3.5 h-3.5 text-indigo-600" />
                                ) : (
                                  <ArrowDown className="w-3.5 h-3.5 text-indigo-600" />
                                ))}
                            </span>
                          </th>
                        );
                      })}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {result.rows.length === 0 ? (
                      <tr>
                        <td
                          colSpan={result.columns.length + 1}
                          className="px-4 py-10 text-center text-[13px] text-slate-500"
                        >
                          Nenhum registro encontrado para os filtros informados.
                        </td>
                      </tr>
                    ) : (
                      result.rows.map((row, idx) => {
                        const isSelected = idx === selectedRowIndex;
                        const absIdx = (result.page - 1) * result.page_size + idx + 1;
                        const canOpenInvoice =
                          result.spec.dataset_id === 'notas_fiscais' &&
                          result.spec.group_by === 'NONE' &&
                          Boolean(row._cod_nf);
                        return (
                          <tr
                            key={`row-${absIdx}`}
                            onClick={() => {
                              setSelectedRowIndex(idx);
                              if (canOpenInvoice) {
                                openInvoiceDetails(row);
                              }
                            }}
                            className={`transition-colors cursor-pointer ${
                              isSelected
                                ? 'bg-indigo-50/80 dark:bg-indigo-950/50'
                                : idx % 2 === 1
                                ? 'bg-slate-50/40 dark:bg-slate-900/50 hover:bg-slate-100/60 dark:hover:bg-slate-800/50'
                                : 'hover:bg-slate-100/60 dark:hover:bg-slate-800/50'
                            }`}
                          >
                            <td className="px-3 py-2 text-xs font-mono text-slate-400 whitespace-nowrap">
                              {absIdx}
                            </td>
                            {result.columns.map((col) => {
                              const isMono = col.type !== 'text';
                              const rawVal = row[col.key];
                              const strVal = String(rawVal ?? '');
                              const isBalanceCol =
                                col.key === 'saldo_previsto' ||
                                col.key === 'saldo_realizado' ||
                                col.key === 'saldo_liquido' ||
                                col.key === 'venda_liquida_real';
                              const isPositiveBalance = isBalanceCol && Number(rawVal) > 0;
                              const isDanger =
                                (col.key === 'saldo_disponivel' && Number(rawVal) <= 0) ||
                                (col.key === 'status_titulo' && strVal === 'VENCIDO') ||
                                (col.key === 'situacao_nf' && strVal === 'CANCELADA') ||
                                (col.key === 'valor_vencido' && Number(rawVal) > 0) ||
                                ((col.key === 'valor_devolvido' || col.key === 'qtd_devolvida') && Number(rawVal) > 0) ||
                                (isBalanceCol && Number(rawVal) < 0);
                              return (
                                <td
                                  key={col.key}
                                  className={`px-3 py-2 text-[13px] whitespace-nowrap ${
                                    isMono ? 'font-mono' : 'max-w-[340px] truncate'
                                  } ${
                                    col.align === 'right'
                                      ? 'text-right'
                                      : col.align === 'center'
                                      ? 'text-center'
                                      : 'text-left'
                                  } ${
                                    isDanger
                                      ? 'text-rose-600 dark:text-rose-400 font-semibold'
                                      : isPositiveBalance
                                      ? 'text-emerald-700 dark:text-emerald-400 font-semibold'
                                      : 'text-slate-800 dark:text-slate-200'
                                  }`}
                                  title={strVal}
                                >
                                  {col.key === 'gerou_financeiro' && strVal ? (
                                    <span
                                      className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-bold ${
                                        strVal === 'SIM'
                                          ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300'
                                          : strVal === 'DEVOLUÇÃO'
                                          ? 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
                                          : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400'
                                      }`}
                                    >
                                      {strVal}
                                    </span>
                                  ) : col.key === 'tipo_nota' && (strVal === 'EMITIDA' || strVal === 'RECEBIDA') ? (
                                    <span
                                      className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-bold ${
                                        strVal === 'EMITIDA'
                                          ? 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300'
                                          : 'bg-sky-100 text-sky-800 dark:bg-sky-950/60 dark:text-sky-300'
                                      }`}
                                    >
                                      {strVal}
                                    </span>
                                  ) : col.key === 'situacao_nf' && (strVal === 'ATIVA' || strVal === 'CANCELADA') ? (
                                    <span
                                      className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-bold ${
                                        strVal === 'ATIVA'
                                          ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300'
                                          : 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300'
                                      }`}
                                    >
                                      {strVal}
                                    </span>
                                  ) : col.key === 'direcao' && (strVal === 'ENTRADA' || strVal === 'SAÍDA') ? (
                                    <span
                                      className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-bold ${
                                        strVal === 'ENTRADA'
                                          ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300'
                                          : 'bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300'
                                      }`}
                                    >
                                      {strVal}
                                    </span>
                                  ) : col.key === 'origem_lancamento' && strVal ? (
                                    <span
                                      className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-bold ${
                                        strVal === 'PROJEÇÃO'
                                          ? 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
                                          : strVal === 'VENDA (NF)'
                                          ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300'
                                          : strVal === 'COMPRA (NF)'
                                          ? 'bg-sky-100 text-sky-800 dark:bg-sky-950/60 dark:text-sky-300'
                                          : 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300'
                                      }`}
                                    >
                                      {strVal}
                                    </span>
                                  ) : (
                                    formatCellValue(rawVal, col.type)
                                  )}
                                </td>
                              );
                            })}
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>

              {/* Rodapé Navegação de Registros */}
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-4 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-[13px]">
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={result.page <= 1 || executing}
                    onClick={() => executeReport(spec, 1, result.page_size)}
                    className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-35 cursor-pointer"
                    title="Primeira página"
                  >
                    <ChevronsLeft className="w-4 h-4" />
                  </button>
                  <button
                    type="button"
                    disabled={result.page <= 1 || executing}
                    onClick={() => executeReport(spec, result.page - 1, result.page_size)}
                    className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-35 cursor-pointer"
                    title="Página anterior"
                  >
                    <ChevronLeft className="w-4 h-4" />
                  </button>

                  <span className="px-2.5 font-mono text-[13px] text-slate-700 dark:text-slate-300">
                    Registro <strong>{formatInt(currentRecordNumber)}</strong> de{' '}
                    <strong>{formatInt(result.total_rows)}</strong> (Pág. {result.page}/{result.total_pages})
                  </span>

                  <button
                    type="button"
                    disabled={result.page >= result.total_pages || executing}
                    onClick={() => executeReport(spec, result.page + 1, result.page_size)}
                    className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-35 cursor-pointer"
                    title="Próxima página"
                  >
                    <ChevronRight className="w-4 h-4" />
                  </button>
                  <button
                    type="button"
                    disabled={result.page >= result.total_pages || executing}
                    onClick={() => executeReport(spec, result.total_pages, result.page_size)}
                    className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-35 cursor-pointer"
                    title="Última página"
                  >
                    <ChevronsRight className="w-4 h-4" />
                  </button>
                </div>

                <span className="text-xs text-slate-500">
                  Teclado: ↑ ↓ navegar • Home/End início/fim{result.spec.dataset_id === 'notas_fiscais' && result.spec.group_by === 'NONE' ? ' • Enter abrir itens' : ''} • F2 atualizar
                </span>
              </div>
            </>
          )}
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* ETAPA 4 — MODELOS SALVOS & PRESETS PRONTOS                          */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {activeTab === 4 && (
        <div className="space-y-6">
          <div className="space-y-3">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white">
              Meus Modelos Salvos ({templates.length})
            </h2>
            {templates.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-300 dark:border-slate-700 p-6 text-center text-[13px] text-slate-500">
                Você ainda não salvou nenhum modelo próprio. Monte seu relatório e clique em <strong>Salvar Modelo</strong> no topo.
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                {templates.map((tpl) => (
                  <div
                    key={tpl.id}
                    className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm flex flex-col justify-between gap-3"
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 text-xs font-semibold">
                            {datasets[tpl.dataset_id]?.short_label || tpl.dataset_id}
                          </span>
                          <h3 className="text-sm font-bold text-slate-900 dark:text-white mt-1.5">
                            {tpl.name}
                          </h3>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleDeleteTemplate(tpl)}
                          className="p-1 text-slate-400 hover:text-rose-600 cursor-pointer"
                          title="Excluir modelo"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                      {tpl.description && (
                        <p className="text-xs text-slate-500 mt-1">{tpl.description}</p>
                      )}
                      <p className="text-xs text-slate-400 mt-2">
                        Atualizado em {tpl.updated_at || tpl.created_at || '—'}
                      </p>
                    </div>
                    <div className="flex items-center gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
                      <button
                        type="button"
                        onClick={() => applyPresetOrTemplate(tpl.name, tpl.spec, tpl.id, false)}
                        className="flex-1 px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer"
                      >
                        Editar
                      </button>
                      <button
                        type="button"
                        onClick={() => applyPresetOrTemplate(tpl.name, tpl.spec, tpl.id, true)}
                        className="flex-1 px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-semibold cursor-pointer"
                      >
                        Abrir Planilha
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="space-y-3">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white">
              Modelos Prontos do Sistema ({systemPresets.length})
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
              {systemPresets.map((preset) => (
                <div
                  key={preset.code}
                  className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm flex flex-col justify-between gap-3"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="px-2 py-0.5 rounded bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 text-xs font-bold">
                        {datasets[preset.spec.dataset_id]?.short_label || 'OFICIAL'}
                      </span>
                    </div>
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white mt-2">
                      {preset.name}
                    </h3>
                    <p className="text-xs text-slate-500 mt-1">{preset.description}</p>
                  </div>
                  <div className="flex items-center gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
                    <button
                      type="button"
                      onClick={() => applyPresetOrTemplate(preset.name, preset.spec, null, false)}
                      className="flex-1 px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer"
                    >
                      Customizar
                    </button>
                    <button
                      type="button"
                      onClick={() => applyPresetOrTemplate(preset.name, preset.spec, null, true)}
                      className="flex-1 px-3 py-1.5 rounded-xl bg-slate-900 dark:bg-indigo-600 hover:bg-slate-800 text-white text-[13px] font-semibold cursor-pointer"
                    >
                      Gerar Agora
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL: SALVAR MODELO ───────────────────────────────────────────── */}
      {showSaveModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-slate-900 dark:text-white">
                Salvar Modelo de Relatório
              </h3>
              <button
                type="button"
                onClick={() => setShowSaveModal(false)}
                className="p-1 text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Nome do Modelo *
                </label>
                <input
                  type="text"
                  value={saveName}
                  onChange={(e) => setSaveName(e.target.value)}
                  placeholder="Ex.: Saldo Devedor de Clientes - Matriz"
                  className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Descrição (opcional)
                </label>
                <textarea
                  rows={2}
                  value={saveDesc}
                  onChange={(e) => setSaveDesc(e.target.value)}
                  placeholder="Observação rápida para a equipe..."
                  className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                />
              </div>

              <label className="flex items-center gap-2 text-[13px] text-slate-700 dark:text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={saveShared}
                  onChange={(e) => setSaveShared(e.target.checked)}
                  className="rounded border-slate-300 text-indigo-600"
                />
                Compartilhar com todos os usuários desta empresa
              </label>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowSaveModal(false)}
                className="px-4 py-2 rounded-xl border border-slate-200 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-300 cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={savingTemplate}
                onClick={handleSaveTemplate}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-semibold disabled:opacity-50 cursor-pointer"
              >
                {savingTemplate && <Loader2 className="w-4 h-4 animate-spin" />}
                Salvar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL: DETALHES DA CONSULTA ────────────────────────────────────── */}
      {showRuleModal && result && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-2xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xl p-5 space-y-4 max-h-[85vh] overflow-y-auto">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <ShieldCheck className="w-5 h-5 text-emerald-600" />
                Detalhes da Consulta Executada
              </h3>
              <button
                type="button"
                onClick={() => setShowRuleModal(false)}
                className="p-1 text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-3 text-[13px]">
              <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60">
                <p className="text-xs font-bold uppercase text-slate-500">Filiais Consideradas</p>
                <ul className="list-disc pl-5 mt-1 space-y-0.5 text-slate-800 dark:text-slate-200">
                  {result.applied_rule.branches_used.map((b) => (
                    <li key={b}>{b}</li>
                  ))}
                </ul>
              </div>

              <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60">
                <p className="text-xs font-bold uppercase text-slate-500">Data e Tempo de Execução (Brasília)</p>
                <p className="font-mono text-xs text-slate-800 dark:text-slate-200 mt-1">
                  {result.applied_rule.executed_at_brt} ({result.applied_rule.duration_ms} ms)
                </p>
              </div>

              {isMaster && result.applied_rule.tables_used.length > 0 && (
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60">
                  <p className="text-xs font-bold uppercase text-slate-500">
                    Tabelas Horus Consultadas (Diagnóstico Master)
                  </p>
                  <p className="font-mono text-xs text-slate-800 dark:text-slate-200 mt-1">
                    {result.applied_rule.tables_used.join(' • ')}
                  </p>
                </div>
              )}

              {isMaster && result.applied_rule.sql_preview && (
                <div className="p-3 rounded-xl bg-slate-950 text-emerald-300 overflow-x-auto">
                  <p className="text-xs font-bold uppercase text-slate-400 mb-1.5">
                    T-SQL Compilado (Master)
                  </p>
                  <pre className="text-xs font-mono whitespace-pre-wrap">
                    {result.applied_rule.sql_preview}
                  </pre>
                </div>
              )}
            </div>

            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setShowRuleModal(false)}
                className="px-4 py-2 rounded-xl bg-slate-900 dark:bg-indigo-600 text-white text-[13px] font-semibold cursor-pointer"
              >
                Fechar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL: DETALHES DA NOTA FISCAL (CABEÇALHO + FINANCEIRO + ITENS) ── */}
      {showInvoiceModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-3 sm:p-4">
          <div className="w-full max-w-5xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-2xl flex flex-col max-h-[90vh]">
            {/* Cabeçalho do Modal */}
            <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <Receipt className="w-5 h-5 text-indigo-600 shrink-0" />
                  <h3 className="text-base font-bold text-slate-900 dark:text-white truncate">
                    {invoiceDetail
                      ? `Nota Fiscal nº ${invoiceDetail.header.nro_nf}${invoiceDetail.header.serie ? ` • Série ${invoiceDetail.header.serie}` : ''}`
                      : 'Detalhes da Nota Fiscal'}
                  </h3>
                  {invoiceDetail && (
                    <span
                      className={`px-2.5 py-0.5 rounded-full text-xs font-bold ${
                        invoiceDetail.header.tipo_nota === 'EMITIDA'
                          ? 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300'
                          : 'bg-sky-100 text-sky-800 dark:bg-sky-950/60 dark:text-sky-300'
                      }`}
                    >
                      {invoiceDetail.header.tipo_nota}
                    </span>
                  )}
                  {invoiceDetail && (
                    <span
                      className={`px-2.5 py-0.5 rounded-full text-xs font-bold ${
                        invoiceDetail.header.situacao_nf === 'ATIVA'
                          ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300'
                          : 'bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300'
                      }`}
                    >
                      {invoiceDetail.header.situacao_nf}
                    </span>
                  )}
                </div>
                {invoiceDetail && (
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                    {invoiceDetail.header.filial_nome} • {invoiceDetail.header.operacao_fiscal} ({invoiceDetail.header.identificador_fiscal})
                    {invoiceDetail.header.parametro_fiscal ? ` — ${invoiceDetail.header.parametro_fiscal}` : ''}
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setShowInvoiceModal(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer shrink-0"
                aria-label="Fechar detalhes da nota"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Corpo Rolável */}
            <div className="p-5 overflow-y-auto space-y-5 flex-1">
              {loadingInvoiceDetail && (
                <div className="py-16 flex flex-col items-center justify-center gap-3 text-slate-500">
                  <Loader2 className="w-8 h-8 animate-spin text-indigo-600" />
                  <p className="text-[13px] font-medium">Carregando cabeçalho, títulos financeiros e itens da nota...</p>
                </div>
              )}

              {invoiceDetailError && !loadingInvoiceDetail && (
                <div className="rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/30 p-4 text-[13px] text-rose-700 dark:text-rose-300 flex items-start gap-2.5">
                  <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
                  <span>{invoiceDetailError}</span>
                </div>
              )}

              {invoiceDetail && !loadingInvoiceDetail && (
                <>
                  {/* Resumo Geral (Parceiro, Datas, Volumes, Valores) */}
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                    <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 space-y-1">
                      <p className="text-xs font-bold uppercase text-slate-500">
                        {invoiceDetail.header.tipo_parceiro}
                      </p>
                      <p className="text-[13px] font-bold text-slate-900 dark:text-white">
                        {invoiceDetail.header.parceiro_nome || '—'}
                      </p>
                      <p className="text-xs font-mono text-slate-600 dark:text-slate-400">
                        Doc.: {invoiceDetail.header.parceiro_documento || '—'} • Cód. {invoiceDetail.header.cod_parceiro}
                      </p>
                    </div>

                    <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 space-y-1">
                      <p className="text-xs font-bold uppercase text-slate-500 flex items-center gap-1.5">
                        <Package className="w-3.5 h-3.5 text-indigo-600" />
                        Logística &amp; Datas
                      </p>
                      <p className="text-[13px] text-slate-800 dark:text-slate-200">
                        Emissão: <strong className="font-mono">{invoiceDetail.header.data_emissao || '—'}</strong>
                        {invoiceDetail.header.data_recepcao && (
                          <> • {invoiceDetail.header.tipo_nota === 'RECEBIDA' ? 'Recepção' : 'Saída'}: <strong className="font-mono">{invoiceDetail.header.data_recepcao}</strong></>
                        )}
                      </p>
                      <p className="text-[13px] text-slate-800 dark:text-slate-200">
                        Volumes: <strong className="font-mono">{formatInt(invoiceDetail.header.volume_nf)}</strong>
                        {invoiceDetail.header.peso_bruto > 0 && (
                          <> • Peso: <strong className="font-mono">{formatDecimal(invoiceDetail.header.peso_bruto)} kg</strong></>
                        )}
                        {invoiceDetail.header.cod_pedido > 0 && (
                          <> • Pedido: <strong className="font-mono">#{invoiceDetail.header.cod_pedido}</strong></>
                        )}
                      </p>
                    </div>

                    <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 space-y-1">
                      <p className="text-xs font-bold uppercase text-slate-500">Totais da Nota</p>
                      <p className="text-base font-bold font-mono text-emerald-700 dark:text-emerald-400">
                        Líquido: {formatMoney(invoiceDetail.header.valor_liquido)}
                      </p>
                      <p className="text-xs font-mono text-slate-600 dark:text-slate-400">
                        Bruto: {formatMoney(invoiceDetail.header.valor_bruto)} • Desc.: {formatMoney(invoiceDetail.header.valor_desconto)} • Frete: {formatMoney(invoiceDetail.header.valor_frete)}
                      </p>
                    </div>
                  </div>

                  {/* Chave NFe */}
                  {invoiceDetail.header.chave_nfe && (
                    <div className="px-3.5 py-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700 flex flex-wrap items-center justify-between gap-2">
                      <div className="min-w-0">
                        <span className="text-xs font-bold uppercase text-slate-500 mr-2">Chave NFe:</span>
                        <span className="text-xs font-mono text-slate-800 dark:text-slate-200 break-all">
                          {invoiceDetail.header.chave_nfe}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          navigator.clipboard?.writeText(invoiceDetail.header.chave_nfe);
                          toast.success('Chave NFe copiada!');
                        }}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-indigo-400 text-xs font-semibold text-slate-700 dark:text-slate-300 cursor-pointer shrink-0"
                      >
                        <Copy className="w-3.5 h-3.5" />
                        Copiar Chave
                      </button>
                    </div>
                  )}

                  {/* Seção Financeiro */}
                  <div className="space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h4 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                        <FileText className="w-4 h-4 text-indigo-600" />
                        Financeiro ({invoiceDetail.financial.tipo_financeiro})
                      </h4>
                      <span
                        className={`px-2.5 py-1 rounded-full text-xs font-bold ${
                          invoiceDetail.financial.gerou_financeiro
                            ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300'
                            : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400'
                        }`}
                      >
                        {invoiceDetail.financial.gerou_financeiro
                          ? `Gerou ${invoiceDetail.financial.qtd_titulos} título(s) • Total ${formatMoney(invoiceDetail.financial.valor_total)} • Aberto ${formatMoney(invoiceDetail.financial.saldo_aberto)}`
                          : 'Não gerou lançamento financeiro'}
                      </span>
                    </div>

                    {invoiceDetail.financial.titles.length > 0 && (
                      <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
                        <table className="min-w-full divide-y divide-slate-200 dark:divide-slate-800">
                          <thead className="bg-slate-50 dark:bg-slate-950">
                            <tr>
                              <th className="px-3 py-2 text-right text-xs font-bold text-slate-600 dark:text-slate-400">Lançamento</th>
                              <th className="px-3 py-2 text-left text-xs font-bold text-slate-600 dark:text-slate-400">Doc. / Pedido</th>
                              <th className="px-3 py-2 text-center text-xs font-bold text-slate-600 dark:text-slate-400">Situação</th>
                              <th className="px-3 py-2 text-center text-xs font-bold text-slate-600 dark:text-slate-400">Vencimento</th>
                              <th className="px-3 py-2 text-center text-xs font-bold text-slate-600 dark:text-slate-400">Pagamento</th>
                              <th className="px-3 py-2 text-right text-xs font-bold text-slate-600 dark:text-slate-400">Valor Líq.</th>
                              <th className="px-3 py-2 text-right text-xs font-bold text-slate-600 dark:text-slate-400">Pago</th>
                              <th className="px-3 py-2 text-right text-xs font-bold text-slate-600 dark:text-slate-400">Saldo Aberto</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                            {invoiceDetail.financial.titles.map((t) => (
                              <tr key={t.nro_lancamento}>
                                <td className="px-3 py-2 text-right font-mono text-slate-800 dark:text-slate-200">{t.nro_lancamento}</td>
                                <td className="px-3 py-2 font-mono text-slate-700 dark:text-slate-300">{t.parcela_doc || '—'}</td>
                                <td className="px-3 py-2 text-center">
                                  <span
                                    className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                                      t.status_titulo === 'PAGO'
                                        ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300'
                                        : t.status_titulo === 'VENCIDO'
                                        ? 'bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300'
                                        : 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
                                    }`}
                                  >
                                    {t.status_titulo}
                                  </span>
                                </td>
                                <td className="px-3 py-2 text-center font-mono text-slate-700 dark:text-slate-300">{t.data_vencimento || '—'}</td>
                                <td className="px-3 py-2 text-center font-mono text-slate-700 dark:text-slate-300">{t.data_pagamento || '—'}</td>
                                <td className="px-3 py-2 text-right font-mono text-slate-800 dark:text-slate-200">{formatMoney(t.valor_liquido)}</td>
                                <td className="px-3 py-2 text-right font-mono text-emerald-700 dark:text-emerald-400">{formatMoney(t.valor_pago)}</td>
                                <td className="px-3 py-2 text-right font-mono font-semibold text-slate-900 dark:text-white">{formatMoney(t.saldo_aberto)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>

                  {/* Seção Itens da Nota */}
                  <div className="space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h4 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                        <FileSpreadsheet className="w-4 h-4 text-indigo-600" />
                        Itens da Nota Fiscal ({formatInt(invoiceDetail.items_summary.qtd_skus)} título(s) • {formatInt(invoiceDetail.items_summary.qtd_exemplares)} exemplar(es))
                      </h4>
                      <span className="text-xs font-mono font-semibold text-slate-600 dark:text-slate-400">
                        Total Itens Líq.: {formatMoney(invoiceDetail.items_summary.total_liquido)}
                      </span>
                    </div>

                    <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
                      <table className="min-w-full divide-y divide-slate-200 dark:divide-slate-800">
                        <thead className="bg-slate-50 dark:bg-slate-950">
                          <tr>
                            <th className="px-3 py-2 text-left text-xs font-bold text-slate-600 dark:text-slate-400">ISBN / EAN</th>
                            <th className="px-3 py-2 text-left text-xs font-bold text-slate-600 dark:text-slate-400">Título</th>
                            <th className="px-3 py-2 text-left text-xs font-bold text-slate-600 dark:text-slate-400">Editora</th>
                            <th className="px-3 py-2 text-center text-xs font-bold text-slate-600 dark:text-slate-400">CFOP</th>
                            <th className="px-3 py-2 text-right text-xs font-bold text-slate-600 dark:text-slate-400">Qtd.</th>
                            <th className="px-3 py-2 text-right text-xs font-bold text-slate-600 dark:text-slate-400">Bruto Unit.</th>
                            <th className="px-3 py-2 text-right text-xs font-bold text-slate-600 dark:text-slate-400">Desc. %</th>
                            <th className="px-3 py-2 text-right text-xs font-bold text-slate-600 dark:text-slate-400">Líq. Unit.</th>
                            <th className="px-3 py-2 text-right text-xs font-bold text-slate-600 dark:text-slate-400">Total Líq.</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                          {invoiceDetail.items.length === 0 ? (
                            <tr>
                              <td colSpan={9} className="px-4 py-6 text-center text-slate-500">
                                Nenhum item detalhado encontrado para esta nota fiscal.
                              </td>
                            </tr>
                          ) : (
                            invoiceDetail.items.map((it, i) => (
                              <tr key={`${it.cod_item}-${i}`} className={i % 2 === 1 ? 'bg-slate-50/40 dark:bg-slate-900/40' : ''}>
                                <td className="px-3 py-2 font-mono text-slate-700 dark:text-slate-300 whitespace-nowrap">{it.isbn || it.cod_item}</td>
                                <td className="px-3 py-2 text-slate-900 dark:text-white max-w-[280px] truncate" title={it.titulo}>{it.titulo || '—'}</td>
                                <td className="px-3 py-2 text-slate-600 dark:text-slate-400 max-w-[160px] truncate" title={it.editora}>{it.editora || '—'}</td>
                                <td className="px-3 py-2 text-center font-mono text-slate-700 dark:text-slate-300">{it.cfop || '—'}</td>
                                <td className="px-3 py-2 text-right font-mono font-semibold text-slate-900 dark:text-white">{formatInt(it.quantidade)}</td>
                                <td className="px-3 py-2 text-right font-mono text-slate-700 dark:text-slate-300">{formatMoney(it.valor_bruto_unit)}</td>
                                <td className="px-3 py-2 text-right font-mono text-slate-600 dark:text-slate-400">{formatPercent(it.desconto_pct)}</td>
                                <td className="px-3 py-2 text-right font-mono text-slate-800 dark:text-slate-200">{formatMoney(it.valor_liquido_unit)}</td>
                                <td className="px-3 py-2 text-right font-mono font-bold text-slate-900 dark:text-white">{formatMoney(it.valor_total_liquido)}</td>
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </>
              )}
            </div>

            {/* Rodapé do Modal */}
            <div className="px-5 py-3 border-t border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2">
              <span className="text-xs text-slate-500">Pressione Esc para fechar</span>
              <button
                type="button"
                onClick={() => setShowInvoiceModal(false)}
                className="px-4 py-2 rounded-xl bg-slate-900 dark:bg-indigo-600 hover:bg-slate-800 text-white text-[13px] font-semibold cursor-pointer"
              >
                Fechar
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
