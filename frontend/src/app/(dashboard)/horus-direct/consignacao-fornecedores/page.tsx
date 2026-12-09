'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  BarChart3,
  Calculator,
  Calendar,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  ChevronUp,
  ClipboardCheck,
  Download,
  FileSpreadsheet,
  History,
  Info,
  Loader2,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  Square,
  Table2,
  X,
  XCircle,
  Zap,
} from 'lucide-react';
import { toast } from 'sonner';
import { getToken, getUser } from '@/lib/auth';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

// ── Tipos ─────────────────────────────────────────────────────────────────────

interface HorusLocalOption {
  cod_local: number;
  nom_local: string;
  sta_armazenagem: string;
  is_vendavel: boolean;
  tipo_label: string;
}

interface BranchOption {
  id: number;
  nome: string;
  cnpj: string;
  cod_empresa: number;
  cod_filial: number;
  configured_locais: number[];
  horus_locals: HorusLocalOption[];
}

interface GlossaryEntry {
  code: string;
  label: string;
  short: string;
  description: string;
  formula: string;
}

interface FilterSupplierOption {
  cod_fornecedor: number;
  nom_fornecedor: string;
  qtd_itens_abertos?: number;
  saldo_scf_total?: number;
  last_settlement_date?: string | null;
  contracts: Array<{
    cod_empresa: number;
    cod_filial: number;
    cod_ctr: number;
    sta_ctr: string;
    dat_ctr: string | null;
    qtd_itens_abertos?: number;
    saldo_scf_total?: number;
  }>;
}

interface MassiveProgressState {
  active: boolean;
  aborted: boolean;
  completed: boolean;
  totalSuppliers: number;
  processedSuppliers: number;
  currentBatch: number;
  totalBatches: number;
  currentNames: string[];
  failedBatches: number;
  includeQv: boolean;
  startedAt: number;
  finishedAt?: number;
}

interface FilterPublisherOption {
  cod_editora: number;
  nom_editora: string;
}

interface SupplierSummaryRow {
  cod_empresa: number;
  cod_filial: number;
  cod_fornecedor: number;
  nom_fornecedor: string;
  cnpj_fornecedor: string;
  contracts: number[];
  last_settlement_date: string | null;
  qv_since: string | null;
  total_items: number;
  items_with_spa: number;
  total_scf: number;
  total_sde: number;
  total_scc: number;
  total_sce: number;
  total_spa: number;
  total_qv: number;
  total_value_spa: number;
  multi_supplier_items: number;
  pending_conference_items: number;
  pending_conference_qty: number;
}

interface SupplierItemRow {
  cod_empresa: number;
  cod_filial: number;
  cod_ctr: number;
  sta_ctr: string;
  dat_ctr: string | null;
  cod_fornecedor: number;
  nom_fornecedor: string;
  cnpj_fornecedor: string;
  cod_item: number;
  isbn: string;
  nom_item: string;
  cod_editora?: number;
  nom_editora: string;
  nom_genero?: string;
  qtd_atendida: number;
  qtd_vendida: number;
  qtd_faturada: number;
  qtd_devolvida: number;
  qtd_grav_venda: number;
  pending_conference_qty: number;
  has_pending_conference: boolean;
  is_multi_supplier: boolean;
  scf: number;
  sgc: number;
  scc_clientes: number;
  sce_eventos: number;
  scc_total: number;
  sde: number;
  sep: number;
  spag_raw: number;
  spag: number;
  spa_teorico: number;
  spa: number;
  qv: number;
  qv_since: string | null;
  vlr_preco: number;
  vlr_desconto: number;
  vlr_liquido: number;
  vlr_total_spa: number;
  alerts: string[];
  sde_by_location?: Array<{
    cod_empresa: number;
    cod_filial: number;
    cod_local: number;
    nom_local: string;
    sta_armazenagem: string;
    saldo: number;
  }>;
}

interface SurveySummary {
  total_suppliers: number;
  suppliers_with_spa: number;
  total_items: number;
  items_with_spa: number;
  total_scf: number;
  total_spa: number;
  total_value_spa: number;
  multi_supplier_items_count: number;
  pending_conference_items_count: number;
}

interface ItemXRayData {
  cod_item: number;
  sde_selected: number;
  sde_all_branches: number;
  stock_locations: Array<{
    cod_empresa: number;
    cod_filial: number;
    branch_name: string;
    cod_local: number;
    nom_local: string;
    sta_armazenagem: string;
    tipo_label: string;
    saldo: number;
    included_in_sde: boolean;
  }>;
  supplier_contracts: Array<{
    cod_empresa: number;
    cod_filial: number;
    branch_name: string;
    cod_ctr: number;
    sta_ctr: string;
    dat_ctr: string | null;
    saldo: number;
    cod_parceiro: number;
    nom_parceiro: string;
    qtd_grav_venda: number;
    is_current_contract: boolean;
  }>;
  client_contracts: Array<{
    cod_empresa: number;
    cod_filial: number;
    branch_name: string;
    cod_ctr: number;
    saldo: number;
    cod_parceiro: number;
    nom_parceiro: string;
  }>;
  event_contracts: Array<{
    cod_empresa: number;
    cod_filial: number;
    branch_name: string;
    cod_ctr: number;
    saldo: number;
    cod_parceiro: number;
    nom_parceiro: string;
  }>;
}

interface SettlementBatchResult {
  batch_id: number;
  write_mode: string;
  execution_mode?: string;
  status: string;
  message: string;
  summary: {
    total_requested: number;
    approved_count: number;
    committed_count?: number;
    adjusted_count: number;
    blocked_count: number;
    total_suppliers: number;
    total_qty_approved: number;
    total_value_approved: number;
  };
  results: Array<{
    cod_empresa: number;
    cod_filial: number;
    cod_ctr: number;
    cod_fornecedor: number;
    nom_fornecedor: string;
    cod_item: number;
    isbn: string;
    nom_item: string;
    qtd_solicitada: number;
    qtd_confirmada: number;
    saldo_real_horus: number;
    vlr_liquido: number;
    status: string;
    committed_to_horus?: boolean;
    mensagem: string;
  }>;
}

interface AuditBatchRow {
  id: number;
  mode: string;
  status: string;
  can_rollback?: boolean;
  user_name: string;
  cod_empresa: number;
  cod_filial: number;
  cod_fornecedor: number | null;
  nom_fornecedor: string | null;
  cod_ctr: number | null;
  total_suppliers: number;
  total_items: number;
  total_qty_spa: number;
  total_value_net: number;
  error_summary: string | null;
  created_at: string | null;
}

interface MonthlyBucketRow {
  month_key: string;
  month_label: string;
  qtd_nfs: number;
  qtd_fornecedores: number;
  total_exemplares: number;
  valor_total: number;
  valor_pago: number;
  valor_a_vencer: number;
  valor_vencido: number;
  valor_aberto: number;
  valor_sem_titulo: number;
  pct_pago: number;
  payment_status: string;
  payment_label: string;
  vs_media_pct: number;
}

interface MonthlySupplierRow {
  cod_empresa: number;
  cod_filial: number;
  cod_fornecedor: number;
  nom_fornecedor: string;
  qtd_nfs: number;
  meses_ativos: number;
  total_exemplares: number;
  valor_total: number;
  media_mensal_periodo: number;
  media_mensal_ativa: number;
  valor_pago: number;
  valor_aberto: number;
  valor_vencido: number;
  valor_a_vencer: number;
  pct_pago: number;
  payment_status: string;
  payment_label: string;
  ultima_nf_data: string | null;
}

interface MonthlySettlementRow {
  cod_empresa: number;
  cod_filial: number;
  cod_nf_entrada: number;
  nro_nf: string;
  data_acerto: string;
  month_key: string;
  month_label: string;
  cod_fornecedor: number;
  nom_fornecedor: string;
  cod_ctr: number;
  cod_pedido: number;
  desc_operacao: string;
  qtd_exemplares: number;
  valor_nf: number;
  qtd_titulos: number;
  qtd_pagos: number;
  qtd_vencidos: number;
  valor_pago: number;
  valor_aberto: number;
  valor_vencido: number;
  valor_a_vencer: number;
  proximo_vencimento: string | null;
  ultima_data_pagto: string | null;
  payment_status: string;
  payment_label: string;
}

interface MonthlyHistoryResponse {
  period: {
    date_from: string;
    date_to: string;
    months_count: number;
    meses_com_acerto: number;
  };
  kpis: {
    total_acertado: number;
    media_mensal_periodo: number;
    media_mensal_com_acerto: number;
    media_por_nf: number;
    total_exemplares: number;
    media_exemplares_mes: number;
    total_nfs: number;
    total_fornecedores: number;
    total_pago: number;
    total_aberto: number;
    total_vencido: number;
    total_a_vencer: number;
    total_sem_titulo: number;
    pct_pago: number;
  };
  monthly: MonthlyBucketRow[];
  by_supplier: MonthlySupplierRow[];
  settlements: MonthlySettlementRow[];
}

// ── Utilitários ───────────────────────────────────────────────────────────────

function fmtCurrency(val: number): string {
  return new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(val || 0);
}

function fmtInt(val: number): string {
  return new Intl.NumberFormat('pt-BR').format(Math.round(val || 0));
}

function fmtDateBR(iso: string | null | undefined): string {
  if (!iso) return '—';
  const clean = iso.slice(0, 10);
  const parts = clean.split('-');
  if (parts.length === 3) return `${parts[2]}/${parts[1]}/${parts[0]}`;
  return iso;
}

function fmtDateTimeBR(iso: string | null | undefined): string {
  if (!iso) return '—';
  try {
    return new Date(iso).toLocaleString('pt-BR', {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return iso;
  }
}

function branchKey(emp: number, fil: number): string {
  return `${emp}-${fil}`;
}

function branchOptionId(b: Pick<BranchOption, 'id' | 'cod_empresa' | 'cod_filial'>): string {
  return b.id > 0 ? String(b.id) : branchKey(b.cod_empresa, b.cod_filial);
}

function localKey(emp: number, fil: number, loc: number): string {
  return `${emp}-${fil}-${loc}`;
}

function supplierKey(emp: number, fil: number, forn: number): string {
  return `${emp}-${fil}-${forn}`;
}

function itemRowKey(it: SupplierItemRow): string {
  return `${it.cod_empresa}-${it.cod_filial}-${it.cod_ctr}-${it.cod_item}`;
}

// ── Componente Combo Multi-Select Compacto (Estilo Access Moderno) ───────────

interface ComboItem {
  value: string;
  label: string;
  sublabel?: string;
  group?: string;
  badge?: string;
}

function MultiSelectCombo({
  items,
  selected,
  onChange,
  placeholder,
  allLabel = '(TODOS)',
  searchable = true,
  disabled = false,
  headerNote,
  headerExtra,
  footerNote,
  panelClassName,
  selectedCountSuffix = 'selecionados',
}: {
  items: ComboItem[];
  selected: string[];
  onChange: (next: string[]) => void;
  placeholder: string;
  allLabel?: string;
  searchable?: boolean;
  disabled?: boolean;
  headerNote?: string;
  headerExtra?: React.ReactNode;
  footerNote?: string;
  panelClassName?: string;
  selectedCountSuffix?: string;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  const filtered = useMemo(() => {
    if (!q.trim()) return items;
    const t = q.trim().toLowerCase();
    return items.filter(
      (i) =>
        i.label.toLowerCase().includes(t) ||
        (i.sublabel || '').toLowerCase().includes(t) ||
        (i.badge || '').toLowerCase().includes(t) ||
        (i.group || '').toLowerCase().includes(t)
    );
  }, [items, q]);

  const grouped = useMemo(() => {
    const map = new Map<string, ComboItem[]>();
    for (const it of filtered) {
      const g = it.group || '';
      if (!map.has(g)) map.set(g, []);
      map.get(g)!.push(it);
    }
    return Array.from(map.entries());
  }, [filtered]);

  const summaryText = useMemo(() => {
    if (selected.length === 0) return allLabel;
    if (selected.length === 1) {
      return items.find((i) => i.value === selected[0])?.label || selected[0];
    }
    if (items.length > 0 && selected.length === items.length) return `${allLabel} (${items.length})`;
    return `${selected.length} ${selectedCountSuffix}`;
  }, [allLabel, items, selected, selectedCountSuffix]);

  const toggle = (val: string) => {
    if (selected.includes(val)) onChange(selected.filter((x) => x !== val));
    else onChange([...selected, val]);
  };

  return (
    <div ref={ref} className="relative w-full">
      <button
        type="button"
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
        className="w-full h-9 px-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-medium text-slate-800 dark:text-slate-100 flex items-center justify-between gap-2 hover:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 disabled:opacity-50 transition text-left"
      >
        <span className="truncate">{summaryText || placeholder}</span>
        <ChevronDown className={`w-4 h-4 text-slate-400 shrink-0 transition ${open ? 'rotate-180' : ''}`} />
      </button>

      {open && (
        <div
          className={`absolute left-0 mt-1 z-40 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl overflow-hidden ${
            panelClassName || 'right-0 min-w-[260px]'
          }`}
        >
          {searchable && (
            <div className="p-2 border-b border-slate-100 dark:border-slate-800">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  placeholder="Filtrar opções..."
                  autoFocus
                  className="w-full h-8 pl-8 pr-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-[13px] focus:outline-none focus:ring-1 focus:ring-indigo-500"
                />
              </div>
            </div>
          )}

          {headerNote && (
            <div className="px-2.5 py-1.5 border-b border-slate-100 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/60 flex items-center justify-between gap-2 text-xs text-slate-600 dark:text-slate-300">
              <span className="truncate font-medium">{headerNote}</span>
              {headerExtra && <div className="shrink-0">{headerExtra}</div>}
            </div>
          )}

          <div className="px-2.5 py-1.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between gap-2 bg-slate-50/70 dark:bg-slate-800/50">
            <button
              type="button"
              onClick={() => onChange([])}
              className="text-xs font-semibold text-indigo-600 hover:underline truncate"
            >
              {selected.length > 0 ? `Limpar seleção (${selected.length})` : allLabel}
            </button>
            {filtered.length > 1 && (
              <button
                type="button"
                onClick={() => {
                  const next = Array.from(new Set([...selected, ...filtered.map((i) => i.value)]));
                  onChange(next);
                }}
                className="text-xs font-semibold text-slate-600 dark:text-slate-300 hover:underline shrink-0"
              >
                {q.trim() ? `Marcar Filtrados (${filtered.length})` : 'Marcar Todos'}
              </button>
            )}
          </div>

          <div className="max-h-64 overflow-y-auto p-1">
            {grouped.length === 0 ? (
              <p className="p-3 text-xs text-slate-500 text-center">Nenhuma opção encontrada.</p>
            ) : (
              grouped.map(([groupName, groupItems]) => (
                <div key={groupName || 'default'}>
                  {groupName && (
                    <div className="px-2.5 py-1 text-xs font-bold uppercase tracking-wide text-slate-500 bg-slate-50 dark:bg-slate-800/60 rounded mt-1 first:mt-0">
                      {groupName}
                    </div>
                  )}
                  {groupItems.map((it) => {
                    const active = selected.includes(it.value);
                    return (
                      <button
                        key={it.value}
                        type="button"
                        onClick={() => toggle(it.value)}
                        className={`w-full px-2.5 py-1.5 rounded-lg flex items-center justify-between gap-2 text-left text-[13px] transition ${
                          active
                            ? 'bg-indigo-50 dark:bg-indigo-950/50 text-indigo-900 dark:text-indigo-200 font-semibold'
                            : 'hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200'
                        }`}
                      >
                        <span className="flex items-center gap-2 min-w-0">
                          <span
                            className={`w-4 h-4 rounded border flex items-center justify-center shrink-0 ${
                              active
                                ? 'bg-indigo-600 border-indigo-600 text-white'
                                : 'border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900'
                            }`}
                          >
                            {active && <Check className="w-3 h-3" />}
                          </span>
                          <span className="truncate">{it.label}</span>
                        </span>
                        <span className="flex items-center gap-1.5 shrink-0">
                          {it.sublabel && (
                            <span className="text-xs font-mono text-slate-500 dark:text-slate-400">
                              {it.sublabel}
                            </span>
                          )}
                          {it.badge && (
                            <span className="text-xs px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                              {it.badge}
                            </span>
                          )}
                        </span>
                      </button>
                    );
                  })}
                </div>
              ))
            )}
          </div>

          {footerNote && (
            <div className="px-2.5 py-1.5 border-t border-slate-100 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/50 text-xs text-slate-500">
              {footerNote}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ── Componente Combo Single-Select Pesquisável ───────────────────────────────

function SearchableCombo({
  items,
  value,
  onChange,
  allLabel = '(TODOS)',
  placeholder = 'Selecionar...',
  disabled = false,
  headerNote,
}: {
  items: ComboItem[];
  value: string;
  onChange: (val: string) => void;
  allLabel?: string;
  placeholder?: string;
  disabled?: boolean;
  headerNote?: string;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  const filtered = useMemo(() => {
    if (!q.trim()) return items;
    const t = q.trim().toLowerCase();
    return items.filter(
      (i) => i.label.toLowerCase().includes(t) || (i.sublabel || '').toLowerCase().includes(t) || i.value.toLowerCase().includes(t)
    );
  }, [items, q]);

  const currentLabel = useMemo(() => {
    if (!value) return allLabel;
    return items.find((i) => i.value === value)?.label || placeholder;
  }, [allLabel, items, placeholder, value]);

  return (
    <div ref={ref} className="relative w-full">
      <button
        type="button"
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
        className="w-full h-9 px-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-medium text-slate-800 dark:text-slate-100 flex items-center justify-between gap-2 hover:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 disabled:opacity-50 transition text-left"
      >
        <span className="truncate">{currentLabel}</span>
        <ChevronDown className={`w-4 h-4 text-slate-400 shrink-0 transition ${open ? 'rotate-180' : ''}`} />
      </button>

      {open && (
        <div className="absolute left-0 right-0 mt-1 z-40 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl overflow-hidden min-w-[260px]">
          <div className="p-2 border-b border-slate-100 dark:border-slate-800">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Pesquisar código ou nome..."
                autoFocus
                className="w-full h-8 pl-8 pr-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-[13px] focus:outline-none focus:ring-1 focus:ring-indigo-500"
              />
            </div>
          </div>

          {headerNote && (
            <div className="px-2.5 py-1.5 border-b border-slate-100 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/60 text-xs font-medium text-slate-600 dark:text-slate-300">
              {headerNote}
            </div>
          )}

          <div className="max-h-60 overflow-y-auto p-1">
            <button
              type="button"
              onClick={() => {
                onChange('');
                setOpen(false);
                setQ('');
              }}
              className={`w-full px-2.5 py-1.5 rounded-lg text-left text-[13px] transition ${
                !value
                  ? 'bg-indigo-50 dark:bg-indigo-950/50 text-indigo-800 dark:text-indigo-200 font-bold'
                  : 'hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200'
              }`}
            >
              {allLabel}
            </button>
            {filtered.map((it) => (
              <button
                key={it.value}
                type="button"
                onClick={() => {
                  onChange(it.value);
                  setOpen(false);
                  setQ('');
                }}
                className={`w-full px-2.5 py-1.5 rounded-lg text-left text-[13px] flex items-center justify-between gap-2 transition ${
                  value === it.value
                    ? 'bg-indigo-50 dark:bg-indigo-950/50 text-indigo-800 dark:text-indigo-200 font-bold'
                    : 'hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200'
                }`}
              >
                <span className="truncate">{it.label}</span>
                {it.sublabel && <span className="text-xs font-mono text-slate-400 shrink-0">{it.sublabel}</span>}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ── Página Principal (Access Moderno + Experiência Excel) ────────────────────

export default function HorusConsignacaoFornecedoresPage() {
  // Abas estilo Access (iguais aos prints do Horus + Acertos Mensais + Lotes Auditados)
  const [activeTab, setActiveTab] = useState<'INFO' | 'MENSAL' | 'LEGENDA' | 'CALCULO_SPA' | 'LOTES'>('INFO');
  // Sub-modo da aba Informações: resumo massivo de fornecedores OU grade analítica de itens
  const [infoViewMode, setInfoViewMode] = useState<'SUPPLIERS' | 'ITEMS'>('SUPPLIERS');
  const [filtersCollapsed, setFiltersCollapsed] = useState(false);

  // Contexto (filiais + locais Horus + glossário)
  const [loadingContext, setLoadingContext] = useState(true);
  const [contextError, setContextError] = useState<string | null>(null);
  const [contextWarning, setContextWarning] = useState<string | null>(null);
  const [branches, setBranches] = useState<BranchOption[]>([]);
  const [glossary, setGlossary] = useState<GlossaryEntry[]>([]);

  // Combos dinâmicos (Fornecedores + Contratos + Editoras)
  const [loadingOptions, setLoadingOptions] = useState(false);
  const [supplierOptions, setSupplierOptions] = useState<FilterSupplierOption[]>([]);
  const [publisherOptions, setPublisherOptions] = useState<FilterPublisherOption[]>([]);

  // ── Estado dos Filtros (Estilo PRelAcertoConsgCompra) ────────────────────
  // Filiais dos Contratos (vazio = todas)
  const [selectedBranchKeys, setSelectedBranchKeys] = useState<string[]>([]);
  // Filiais Extras para somar no SDE (quando o usuário quiser ver saldo de outras filiais no SDE)
  const [extraSdeBranchKeys, setExtraSdeBranchKeys] = useState<string[]>([]);
  // Locais de Estoque selecionados para SDE (formato "emp-fil-loc", vazio = Todos os Locais Vendáveis das filiais)
  const [selectedLocalKeys, setSelectedLocalKeys] = useState<string[]>([]);
  const [includeArmazenagemWhenAll, setIncludeArmazenagemWhenAll] = useState<boolean>(false);

  const [selectedPublisher, setSelectedPublisher] = useState<string>('');
  const [selectedSuppliers, setSelectedSuppliers] = useState<string[]>([]);
  const [supplierSortMode, setSupplierSortMode] = useState<'NAME' | 'OLDEST_SETTLEMENT'>('NAME');
  const [statusFilter, setStatusFilter] = useState<'B' | 'A' | 'AB'>('B');
  const [selectedContract, setSelectedContract] = useState<string>('');

  const [useLastSettlementDate, setUseLastSettlementDate] = useState<boolean>(true);
  const [dateFrom, setDateFrom] = useState<string>(() => {
    const d = new Date();
    d.setDate(d.getDate() - 30);
    return d.toISOString().slice(0, 10);
  });
  const [dateTo, setDateTo] = useState<string>(() => new Date().toISOString().slice(0, 10));

  const [omitCompletedItems, setOmitCompletedItems] = useState<boolean>(true);
  const [onlyWithSpa, setOnlyWithSpa] = useState<boolean>(true);
  const [includeEventsInScc, setIncludeEventsInScc] = useState<boolean>(true);
  const [multiSupplierStrategy, setMultiSupplierStrategy] = useState<'FIFO_OLDEST_CONTRACT' | 'FLAG_MANUAL_REVIEW'>('FIFO_OLDEST_CONTRACT');

  // ── Dados Carregados ─────────────────────────────────────────────────────
  const [loadingSearch, setLoadingSearch] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [surveySummary, setSurveySummary] = useState<SurveySummary | null>(null);
  const [suppliers, setSuppliers] = useState<SupplierSummaryRow[]>([]);
  const [spaItemsBySupplier, setSpaItemsBySupplier] = useState<Record<string, SupplierItemRow[]>>({});
  const [selectedSupplierKeys, setSelectedSupplierKeys] = useState<Set<string>>(new Set());

  // Controle de segurança & barra de progresso do Levantamento Massivo em Lotes
  const [massiveConfirmOpen, setMassiveConfirmOpen] = useState(false);
  const [massiveIncludeQv, setMassiveIncludeQv] = useState(false);
  const [massiveProgress, setMassiveProgress] = useState<MassiveProgressState | null>(null);
  const cancelMassiveRef = useRef<boolean>(false);
  const massiveAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      cancelMassiveRef.current = true;
      massiveAbortRef.current?.abort();
    };
  }, []);

  const [focusedSupplier, setFocusedSupplier] = useState<SupplierSummaryRow | null>(null);
  const [supplierItems, setSupplierItems] = useState<SupplierItemRow[]>([]);
  const [gridFilter, setGridFilter] = useState<string>('');
  const [editedQtyMap, setEditedQtyMap] = useState<Record<string, number>>({});
  const [activeRowIndex, setActiveRowIndex] = useState<number>(0);
  const qtyInputRefs = useRef<Record<string, HTMLInputElement | null>>({});

  // Aba Cálculo SPA (Raio-X do item selecionado)
  const [selectedCalcItem, setSelectedCalcItem] = useState<SupplierItemRow | null>(null);
  const [loadingXray, setLoadingXray] = useState(false);
  const [xrayData, setXrayData] = useState<ItemXRayData | null>(null);

  // Modais de Acerto & Lotes
  const [submittingSettlement, setSubmittingSettlement] = useState(false);
  const [executionMode, setExecutionMode] = useState<'VALIDATE_ONLY' | 'COMMIT_HORUS'>('VALIDATE_ONLY');
  const [autoCapToMax, setAutoCapToMax] = useState<boolean>(true);
  const [exportingExcel, setExportingExcel] = useState(false);
  const [rollingBackBatchId, setRollingBackBatchId] = useState<number | null>(null);
  const [confirmModalPayload, setConfirmModalPayload] = useState<{
    title: string;
    subtitle: string;
    mode: 'SINGLE_SUPPLIER' | 'BULK_SUPPLIERS';
    items: Array<SupplierItemRow & { qtd_acertar: number }>;
  } | null>(null);
  const [batchResultModal, setBatchResultModal] = useState<SettlementBatchResult | null>(null);

  const [loadingBatches, setLoadingBatches] = useState(false);
  const [auditBatches, setAuditBatches] = useState<AuditBatchRow[]>([]);

  // Aba Acertos Mensais (Histórico de Valores, Médias & Status Pago/Aberto/Vencido)
  const [monthlyMonths, setMonthlyMonths] = useState<3 | 6 | 12 | 24 | 0>(6);
  const [monthlyDateFrom, setMonthlyDateFrom] = useState<string>(() => {
    const d = new Date();
    d.setMonth(d.getMonth() - 5);
    d.setDate(1);
    return d.toISOString().slice(0, 10);
  });
  const [monthlyDateTo, setMonthlyDateTo] = useState<string>(() => new Date().toISOString().slice(0, 10));
  const [monthlyPayFilter, setMonthlyPayFilter] = useState<'ALL' | 'PAGO' | 'NAO_PAGO' | 'VENCIDO' | 'ABERTO' | 'PARCIAL'>('ALL');
  const [monthlySubView, setMonthlySubView] = useState<'MONTHS' | 'SUPPLIERS' | 'NFS'>('MONTHS');
  const [monthlyScopeAllBranch, setMonthlyScopeAllBranch] = useState<boolean>(false);
  const [monthlyDrillMonth, setMonthlyDrillMonth] = useState<string | null>(null);
  const [monthlyDrillSupplier, setMonthlyDrillSupplier] = useState<{ cod: number; name: string } | null>(null);
  const [loadingMonthly, setLoadingMonthly] = useState(false);
  const [monthlyError, setMonthlyError] = useState<string | null>(null);
  const [monthlyData, setMonthlyData] = useState<MonthlyHistoryResponse | null>(null);

  // ── Mapas e Derivados ────────────────────────────────────────────────────

  const glossaryMap = useMemo(() => {
    const m: Record<string, GlossaryEntry> = {};
    for (const g of glossary) m[g.code] = g;
    return m;
  }, [glossary]);

  // Detecta se existe mais de uma filial cadastrada com o mesmo par (Empresa, Filial)
  const duplicatePairSet = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const b of branches) {
      const k = branchKey(b.cod_empresa, b.cod_filial);
      counts[k] = (counts[k] || 0) + 1;
    }
    return new Set(Object.entries(counts).filter(([, c]) => c > 1).map(([k]) => k));
  }, [branches]);

  // Filiais selecionadas pelo ID único do cadastro (evita marcar outra filial mesmo se compartilharem E/F)
  const effectiveContractBranches = useMemo(() => {
    if (selectedBranchKeys.length > 0) {
      return branches.filter((b) => selectedBranchKeys.includes(branchOptionId(b)));
    }
    return branches;
  }, [branches, selectedBranchKeys]);

  const effectiveContractBranchKeys = useMemo(() => {
    return Array.from(new Set(effectiveContractBranches.map((b) => branchKey(b.cod_empresa, b.cod_filial))));
  }, [effectiveContractBranches]);

  const effectiveSdeBranches = useMemo(() => {
    const seen = new Set<string>();
    const out: BranchOption[] = [];
    for (const b of effectiveContractBranches) {
      const id = branchOptionId(b);
      if (!seen.has(id)) {
        seen.add(id);
        out.push(b);
      }
    }
    for (const b of branches) {
      const id = branchOptionId(b);
      if (extraSdeBranchKeys.includes(id) && !seen.has(id)) {
        seen.add(id);
        out.push(b);
      }
    }
    return out;
  }, [branches, effectiveContractBranches, extraSdeBranchKeys]);

  const effectiveSdeBranchKeys = useMemo(() => {
    return Array.from(new Set(effectiveSdeBranches.map((b) => branchKey(b.cod_empresa, b.cod_filial))));
  }, [effectiveSdeBranches]);

  const branchNameMap = useMemo(() => {
    const m: Record<string, string> = {};
    // Primeiro preenche todas, depois dá prioridade às filiais selecionadas para desempatar pares E/F iguais
    for (const b of branches) {
      const k = branchKey(b.cod_empresa, b.cod_filial);
      if (!m[k]) m[k] = b.nome;
    }
    for (const b of effectiveContractBranches) {
      m[branchKey(b.cod_empresa, b.cod_filial)] = b.nome;
    }
    return m;
  }, [branches, effectiveContractBranches]);

  const branchComboItems: ComboItem[] = useMemo(
    () =>
      branches.map((b) => {
        const pair = branchKey(b.cod_empresa, b.cod_filial);
        const locHint =
          duplicatePairSet.has(pair) && b.configured_locais?.length > 0
            ? ` • L${b.configured_locais[0]}`
            : '';
        return {
          value: branchOptionId(b),
          label: b.nome,
          badge: `E${b.cod_empresa}/F${b.cod_filial}${locHint}`,
        };
      }),
    [branches, duplicatePairSet]
  );

  const extraBranchComboItems: ComboItem[] = useMemo(() => {
    const selectedIds = new Set(effectiveContractBranches.map((b) => branchOptionId(b)));
    return branches
      .filter((b) => !selectedIds.has(branchOptionId(b)))
      .map((b) => {
        const pair = branchKey(b.cod_empresa, b.cod_filial);
        const locHint =
          duplicatePairSet.has(pair) && b.configured_locais?.length > 0
            ? ` • L${b.configured_locais[0]}`
            : '';
        return {
          value: branchOptionId(b),
          label: b.nome,
          badge: `E${b.cod_empresa}/F${b.cod_filial}${locHint}`,
        };
      });
  }, [branches, duplicatePairSet, effectiveContractBranches]);

  // Locais disponíveis no combo = todos os locais das filiais ativas no SDE (deduplicados por emp-fil-loc)
  const localComboItems: ComboItem[] = useMemo(() => {
    const list: ComboItem[] = [];
    const seenLocs = new Set<string>();
    for (const b of effectiveSdeBranches) {
      for (const loc of b.horus_locals || []) {
        const lk = localKey(b.cod_empresa, b.cod_filial, loc.cod_local);
        if (seenLocs.has(lk)) continue;
        seenLocs.add(lk);
        list.push({
          value: lk,
          label: `${loc.cod_local} — ${loc.nom_local}`,
          group: `${b.nome} (E${b.cod_empresa}/F${b.cod_filial})`,
          badge: loc.is_vendavel ? 'Vend.' : 'Arm.',
        });
      }
    }
    return list;
  }, [effectiveSdeBranches]);

  const supplierComboItems: ComboItem[] = useMemo(() => {
    const ordered = [...supplierOptions].sort((a, b) => {
      if (supplierSortMode === 'OLDEST_SETTLEMENT') {
        // Sem acerto primeiro, depois data mais antiga primeiro
        const da = a.last_settlement_date || '';
        const db = b.last_settlement_date || '';
        if (!da && db) return -1;
        if (da && !db) return 1;
        if (da !== db) return da.localeCompare(db);
      }
      return a.nom_fornecedor.localeCompare(b.nom_fornecedor);
    });
    return ordered.map((s) => ({
      value: String(s.cod_fornecedor),
      label: `${s.cod_fornecedor} — ${s.nom_fornecedor}`,
      sublabel: s.last_settlement_date ? `Últ. ${fmtDateBR(s.last_settlement_date)}` : 'Sem acerto',
      badge:
        s.qtd_itens_abertos && s.qtd_itens_abertos > 0
          ? `${s.contracts.length} ctr • ${fmtInt(s.qtd_itens_abertos)} it.`
          : `${s.contracts.length} ctr`,
    }));
  }, [supplierOptions, supplierSortMode]);

  const publisherComboItems: ComboItem[] = useMemo(
    () =>
      publisherOptions.map((p) => ({
        value: String(p.cod_editora),
        label: p.nom_editora,
        sublabel: `#${p.cod_editora}`,
      })),
    [publisherOptions]
  );

  const singleSelectedSupplier = selectedSuppliers.length === 1 ? selectedSuppliers[0] : '';

  const contractComboItems: ComboItem[] = useMemo(() => {
    if (!singleSelectedSupplier) return [];
    const sup = supplierOptions.find((s) => String(s.cod_fornecedor) === singleSelectedSupplier);
    if (!sup) return [];
    return sup.contracts.map((c) => ({
      value: String(c.cod_ctr),
      label: `Contrato #${c.cod_ctr} (${c.sta_ctr === 'B' ? 'Em Balanço' : c.sta_ctr === 'A' ? 'Aberto' : c.sta_ctr})`,
      sublabel:
        c.qtd_itens_abertos && c.qtd_itens_abertos > 0
          ? `${fmtInt(c.qtd_itens_abertos)} it. • ${fmtDateBR(c.dat_ctr)}`
          : fmtDateBR(c.dat_ctr),
    }));
  }, [singleSelectedSupplier, supplierOptions]);

  const selectedSupplierMeta = useMemo(() => {
    if (!singleSelectedSupplier) return null;
    return supplierOptions.find((s) => String(s.cod_fornecedor) === singleSelectedSupplier) || null;
  }, [singleSelectedSupplier, supplierOptions]);

  const targetMassiveSuppliers = useMemo(() => {
    if (selectedSuppliers.length > 0) {
      const selSet = new Set(selectedSuppliers);
      return supplierOptions.filter((s) => selSet.has(String(s.cod_fornecedor)));
    }
    return supplierOptions;
  }, [selectedSuppliers, supplierOptions]);

  // ── 1. Carregar Contexto Inicial ──────────────────────────────────────────
  const loadContext = useCallback(async () => {
    setLoadingContext(true);
    setContextError(null);
    setContextWarning(null);
    try {
      const token = getToken();
      const user = getUser();
      const cidParam = user?.company_id ? `?company_id=${user.company_id}` : '';
      const res = await fetch(`${API_URL}/horus-supplier-consignment/context${cidParam}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Não foi possível carregar as configurações do módulo.');

      const loadedBranches: BranchOption[] = Array.isArray(data.branches) ? data.branches : [];
      setBranches(loadedBranches);
      setGlossary(Array.isArray(data.glossary) ? data.glossary : []);
      if (data.warning) setContextWarning(data.warning);

      if (loadedBranches.length > 0) {
        const first = loadedBranches[0];
        setSelectedBranchKeys([branchOptionId(first)]);
        // Se a primeira filial tiver locais configurados no cadastro de filiais, pré-seleciona no combo de locais
        if (Array.isArray(first.configured_locais) && first.configured_locais.length > 0) {
          setSelectedLocalKeys(first.configured_locais.map((l) => localKey(first.cod_empresa, first.cod_filial, l)));
        }
      }
    } catch (err: any) {
      setContextError(err?.message || 'Erro ao inicializar o módulo de Consignação com Fornecedores.');
    } finally {
      setLoadingContext(false);
    }
  }, []);

  useEffect(() => {
    loadContext();
  }, [loadContext]);

  // ── 2. Carregar Combos Dinâmicos (Fornecedores, Contratos, Editoras) ──────
  const loadFilterOptions = useCallback(async () => {
    if (branches.length === 0) return;
    setLoadingOptions(true);
    try {
      const token = getToken();
      const user = getUser();
      const pairs: Array<[number, number]> = effectiveContractBranchKeys.map((bk) => {
        const [e, f] = bk.split('-').map(Number);
        return [e, f];
      });
      const res = await fetch(`${API_URL}/horus-supplier-consignment/filter-options`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          company_id: user?.company_id || undefined,
          contract_branches: pairs,
          status_filter: statusFilter,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        const nextSups: FilterSupplierOption[] = Array.isArray(data.suppliers) ? data.suppliers : [];
        setSupplierOptions(nextSups);
        setPublisherOptions(Array.isArray(data.publishers) ? data.publishers : []);
        const validSet = new Set(nextSups.map((s) => String(s.cod_fornecedor)));
        setSelectedSuppliers((curr) => curr.filter((id) => validSet.has(id)));
      }
    } catch {
      // silencioso
    } finally {
      setLoadingOptions(false);
    }
  }, [branches.length, effectiveContractBranchKeys, statusFilter]);

  useEffect(() => {
    loadFilterOptions();
  }, [loadFilterOptions]);

  // Limpa contrato quando troca de fornecedor único
  useEffect(() => {
    setSelectedContract('');
  }, [singleSelectedSupplier]);

  // ── Helper de Payload de Filtros ──────────────────────────────────────────
  const buildFilterPayload = useCallback(() => {
    const contractPairs: Array<[number, number]> = effectiveContractBranchKeys.map((bk) => {
      const [e, f] = bk.split('-').map(Number);
      return [e, f];
    });

    // Agrupar locais selecionados por (emp, fil)
    const localsByBranch: Record<string, number[]> = {};
    for (const lk of selectedLocalKeys) {
      const [e, f, l] = lk.split('-').map(Number);
      if (e > 0 && f > 0 && l > 0) {
        const bk = branchKey(e, f);
        if (effectiveSdeBranchKeys.includes(bk)) {
          if (!localsByBranch[bk]) localsByBranch[bk] = [];
          localsByBranch[bk].push(l);
        }
      }
    }

    const stockScopes = effectiveSdeBranchKeys.map((bk) => {
      const [e, f] = bk.split('-').map(Number);
      return {
        cod_empresa: e,
        cod_filial: f,
        cod_locais: localsByBranch[bk] || [],
      };
    });

    const user = getUser();
    return {
      company_id: user?.company_id || undefined,
      contract_branches: contractPairs,
      stock_scopes: stockScopes,
      only_vendavel_when_all_locals: !includeArmazenagemWhenAll,
      include_events_in_scc: includeEventsInScc,
      sales_period_mode: useLastSettlementDate ? 'LAST_SETTLEMENT' : 'CUSTOM',
      days: 30,
      date_from: useLastSettlementDate ? undefined : dateFrom,
      date_to: useLastSettlementDate ? undefined : dateTo,
      cod_fornecedor: singleSelectedSupplier ? Number(singleSelectedSupplier) : undefined,
      cod_editora: selectedPublisher ? Number(selectedPublisher) : undefined,
      cod_ctr: singleSelectedSupplier && selectedContract ? Number(selectedContract) : undefined,
      status_filter: statusFilter,
      omit_completed_items: omitCompletedItems,
      only_with_spa: onlyWithSpa,
      multi_supplier_strategy: multiSupplierStrategy,
    };
  }, [
    dateFrom,
    dateTo,
    effectiveContractBranchKeys,
    effectiveSdeBranchKeys,
    includeArmazenagemWhenAll,
    includeEventsInScc,
    multiSupplierStrategy,
    omitCompletedItems,
    onlyWithSpa,
    selectedContract,
    selectedLocalKeys,
    selectedPublisher,
    singleSelectedSupplier,
    statusFilter,
    useLastSettlementDate,
  ]);

  // ── 3. Ação Principal: Fornecedor Único (Rápido) ou Massivo Seguro em Lotes ─
  const handleStopMassiveSurvey = useCallback(() => {
    cancelMassiveRef.current = true;
    massiveAbortRef.current?.abort();
  }, []);

  const runSingleSupplierSearch = useCallback(async () => {
    setLoadingSearch(true);
    setSearchError(null);
    setMassiveProgress(null);
    setSelectedSupplierKeys(new Set());
    setActiveRowIndex(0);
    setActiveTab('INFO');
    try {
      const token = getToken();
      const body = { ...buildFilterPayload(), include_qv: true };
      const res = await fetch(`${API_URL}/horus-supplier-consignment/massive-survey`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Não foi possível buscar as informações no Horus.');

      setSurveySummary(data.summary || null);
      const sups: SupplierSummaryRow[] = Array.isArray(data.suppliers) ? data.suppliers : [];
      setSuppliers(sups);
      setSpaItemsBySupplier(data.spa_items_by_supplier || {});

      const loadedItems: SupplierItemRow[] = Array.isArray(data.items) ? data.items : [];
      setSupplierItems(loadedItems);
      setFocusedSupplier(sups[0] || null);
      const initQty: Record<string, number> = {};
      for (const it of loadedItems) initQty[itemRowKey(it)] = it.spa;
      setEditedQtyMap(initQty);
      setSelectedCalcItem(loadedItems[0] || null);
      setInfoViewMode('ITEMS');
      toast.success(
        `${loadedItems.length} item(ns) carregados para ${sups[0]?.nom_fornecedor || 'o fornecedor selecionado'}.`
      );
    } catch (err: any) {
      const msg = err?.message || 'Erro ao buscar informações de consignação.';
      setSearchError(msg);
      toast.error(msg);
    } finally {
      setLoadingSearch(false);
    }
  }, [buildFilterPayload]);

  const runChunkedMassiveSurvey = useCallback(
    async (includeQvInMassive: boolean, explicitTargets?: FilterSupplierOption[]) => {
      const targets = explicitTargets && explicitTargets.length > 0 ? explicitTargets : targetMassiveSuppliers;
      if (targets.length === 0) {
        toast.info('Nenhum fornecedor com contrato Em Balanço e saldo em aberto na(s) filial(is) selecionada(s).');
        return;
      }

      const BATCH_SIZE = 4;
      const chunks: FilterSupplierOption[][] = [];
      for (let i = 0; i < targets.length; i += BATCH_SIZE) {
        chunks.push(targets.slice(i, i + BATCH_SIZE));
      }

      cancelMassiveRef.current = false;
      setMassiveConfirmOpen(false);
      setLoadingSearch(true);
      setSearchError(null);
      setSelectedSupplierKeys(new Set());
      setFocusedSupplier(null);
      setSupplierItems([]);
      setInfoViewMode('SUPPLIERS');
      setActiveTab('INFO');
      setActiveRowIndex(0);
      setSuppliers([]);
      setSpaItemsBySupplier({});

      const startedAt = Date.now();
      const emptySummary: SurveySummary = {
        total_suppliers: 0,
        suppliers_with_spa: 0,
        total_items: 0,
        items_with_spa: 0,
        total_scf: 0,
        total_spa: 0,
        total_value_spa: 0,
        multi_supplier_items_count: 0,
        pending_conference_items_count: 0,
      };
      setSurveySummary(emptySummary);
      setMassiveProgress({
        active: true,
        aborted: false,
        completed: false,
        totalSuppliers: targets.length,
        processedSuppliers: 0,
        currentBatch: 1,
        totalBatches: chunks.length,
        currentNames: chunks[0].map((s) => s.nom_fornecedor),
        failedBatches: 0,
        includeQv: includeQvInMassive,
        startedAt,
      });

      const token = getToken();
      const basePayload = buildFilterPayload();

      const accSuppliersMap = new Map<string, SupplierSummaryRow>();
      const accSpaItems: Record<string, SupplierItemRow[]> = {};
      const accSummary: SurveySummary = { ...emptySummary };
      let processedCount = 0;
      let failedBatches = 0;
      let wasAborted = false;

      try {
        for (let idx = 0; idx < chunks.length; idx++) {
          if (cancelMassiveRef.current) {
            wasAborted = true;
            break;
          }
          const chunk = chunks[idx];
          const chunkIds = chunk.map((s) => s.cod_fornecedor);

          setMassiveProgress((prev) =>
            prev
              ? {
                  ...prev,
                  currentBatch: idx + 1,
                  currentNames: chunk.map((s) => s.nom_fornecedor),
                }
              : prev
          );

          const controller = new AbortController();
          massiveAbortRef.current = controller;

          try {
            const res = await fetch(`${API_URL}/horus-supplier-consignment/massive-survey`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
              body: JSON.stringify({
                ...basePayload,
                cod_fornecedor: undefined,
                cod_fornecedores: chunkIds,
                include_qv: includeQvInMassive,
              }),
              signal: controller.signal,
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
              throw new Error(data.detail || `Erro no lote ${idx + 1}.`);
            }

            const batchSups: SupplierSummaryRow[] = Array.isArray(data.suppliers) ? data.suppliers : [];
            for (const s of batchSups) {
              accSuppliersMap.set(supplierKey(s.cod_empresa, s.cod_filial, s.cod_fornecedor), s);
            }
            const batchSpaMap: Record<string, SupplierItemRow[]> = data.spa_items_by_supplier || {};
            for (const [k, list] of Object.entries(batchSpaMap)) {
              accSpaItems[k] = list;
            }
            if (data.summary) {
              accSummary.total_suppliers += Number(data.summary.total_suppliers || 0);
              accSummary.suppliers_with_spa += Number(data.summary.suppliers_with_spa || 0);
              accSummary.total_items += Number(data.summary.total_items || 0);
              accSummary.items_with_spa += Number(data.summary.items_with_spa || 0);
              accSummary.total_scf += Number(data.summary.total_scf || 0);
              accSummary.total_spa += Number(data.summary.total_spa || 0);
              accSummary.total_value_spa = Number(
                (accSummary.total_value_spa + Number(data.summary.total_value_spa || 0)).toFixed(2)
              );
              accSummary.multi_supplier_items_count += Number(data.summary.multi_supplier_items_count || 0);
              accSummary.pending_conference_items_count += Number(data.summary.pending_conference_items_count || 0);
            }

            const sortedSups = Array.from(accSuppliersMap.values()).sort(
              (a, b) =>
                b.total_value_spa - a.total_value_spa ||
                b.total_spa - a.total_spa ||
                a.nom_fornecedor.localeCompare(b.nom_fornecedor)
            );
            setSuppliers(sortedSups);
            setSpaItemsBySupplier({ ...accSpaItems });
            setSurveySummary({ ...accSummary });
          } catch (batchErr: any) {
            if (batchErr?.name === 'AbortError' || cancelMassiveRef.current) {
              wasAborted = true;
              break;
            }
            failedBatches += 1;
            toast.warning(`Lote ${idx + 1} falhou e foi pulado: ${batchErr?.message || 'tempo excedido'}`);
          } finally {
            massiveAbortRef.current = null;
          }

          processedCount += chunk.length;
          setMassiveProgress((prev) =>
            prev
              ? {
                  ...prev,
                  processedSuppliers: processedCount,
                  failedBatches,
                }
              : prev
          );
        }

        const finishedAt = Date.now();
        setMassiveProgress((prev) =>
          prev
            ? {
                ...prev,
                active: false,
                aborted: wasAborted,
                completed: !wasAborted,
                processedSuppliers: processedCount,
                failedBatches,
                finishedAt,
              }
            : prev
        );

        if (wasAborted) {
          toast.info(
            `Levantamento interrompido com segurança (${processedCount} de ${targets.length} fornecedores analisados). Os resultados já carregados foram mantidos.`
          );
        } else {
          toast.success(
            `Levantamento massivo concluído: ${accSummary.suppliers_with_spa} fornecedor(es) com sugestão de acerto.`
          );
        }
      } finally {
        setLoadingSearch(false);
      }
    },
    [buildFilterPayload, targetMassiveSuppliers]
  );

  const handleSearch = useCallback(() => {
    if (selectedSuppliers.length === 1) {
      runSingleSupplierSearch();
      return;
    }
    if (targetMassiveSuppliers.length === 0) {
      toast.info('Nenhum fornecedor com contrato Em Balanço encontrado para a(s) filial(is) selecionada(s).');
      return;
    }
    // Se o usuário marcou de 2 até 8 fornecedores específicos, executa direto em lotes rápidos (com QV)!
    if (selectedSuppliers.length > 1 && selectedSuppliers.length <= 8) {
      runChunkedMassiveSurvey(true, targetMassiveSuppliers);
      return;
    }
    // Para mais de 8 fornecedores marcados ou TODOS (massivo), abre confirmação de segurança
    setMassiveConfirmOpen(true);
  }, [runChunkedMassiveSurvey, runSingleSupplierSearch, selectedSuppliers.length, targetMassiveSuppliers]);

  // ── 4. Abrir Itens de 1 Fornecedor a partir do Resumo Massivo ─────────────
  const openSupplierItems = useCallback(
    async (sup: SupplierSummaryRow) => {
      setFocusedSupplier(sup);
      setInfoViewMode('ITEMS');
      setActiveTab('INFO');
      setLoadingSearch(true);
      setSearchError(null);
      setGridFilter('');
      setActiveRowIndex(0);
      try {
        const token = getToken();
        const fp = buildFilterPayload();
        const res = await fetch(`${API_URL}/horus-supplier-consignment/supplier-items`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify({
            ...fp,
            cod_empresa: sup.cod_empresa,
            cod_filial: sup.cod_filial,
            cod_fornecedor: sup.cod_fornecedor,
            only_with_spa: onlyWithSpa,
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || 'Não foi possível carregar os itens deste fornecedor.');
        const loaded: SupplierItemRow[] = Array.isArray(data.items) ? data.items : [];
        setSupplierItems(loaded);
        const initQty: Record<string, number> = {};
        for (const it of loaded) initQty[itemRowKey(it)] = it.spa;
        setEditedQtyMap(initQty);
        setSelectedCalcItem(loaded[0] || null);
      } catch (err: any) {
        toast.error(err?.message || 'Erro ao carregar itens do fornecedor.');
      } finally {
        setLoadingSearch(false);
      }
    },
    [buildFilterPayload, onlyWithSpa]
  );

  // ── 5. Carregar Raio-X para a Aba "Cálculo SPA" ──────────────────────────
  const loadItemXRay = useCallback(
    async (it: SupplierItemRow) => {
      setSelectedCalcItem(it);
      setXrayData(null);
      setLoadingXray(true);
      try {
        const token = getToken();
        const fp = buildFilterPayload();
        const res = await fetch(`${API_URL}/horus-supplier-consignment/item-xray`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify({
            company_id: fp.company_id,
            cod_empresa: it.cod_empresa,
            cod_filial: it.cod_filial,
            cod_item: it.cod_item,
            cod_ctr: it.cod_ctr,
            stock_scopes: fp.stock_scopes,
            only_vendavel_when_all_locals: fp.only_vendavel_when_all_locals,
            include_events_in_scc: includeEventsInScc,
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok) setXrayData(data);
      } catch {
        // silencioso
      } finally {
        setLoadingXray(false);
      }
    },
    [buildFilterPayload, includeEventsInScc]
  );

  useEffect(() => {
    if (activeTab === 'CALCULO_SPA' && selectedCalcItem) {
      loadItemXRay(selectedCalcItem);
    }
  }, [activeTab, selectedCalcItem, loadItemXRay]);

  // ── 6. Histórico de Lotes ─────────────────────────────────────────────────
  const loadAuditBatches = useCallback(async () => {
    setLoadingBatches(true);
    try {
      const token = getToken();
      const user = getUser();
      const cidParam = user?.company_id ? `?company_id=${user.company_id}` : '';
      const res = await fetch(`${API_URL}/horus-supplier-consignment/batches${cidParam}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) setAuditBatches(Array.isArray(data.batches) ? data.batches : []);
    } catch {
      // silencioso
    } finally {
      setLoadingBatches(false);
    }
  }, []);

  useEffect(() => {
    if (activeTab === 'LOTES') loadAuditBatches();
  }, [activeTab, loadAuditBatches]);

  // ── 6B. Histórico de Acertos Mensais, Médias & Status Pago/Aberto ─────────
  const effectiveMonthlyFornecedores = useMemo(() => {
    if (monthlyScopeAllBranch) return undefined;
    if (selectedSuppliers.length > 0) {
      return selectedSuppliers.map(Number).filter((n) => n > 0);
    }
    if (focusedSupplier) {
      return [focusedSupplier.cod_fornecedor];
    }
    return undefined;
  }, [focusedSupplier, monthlyScopeAllBranch, selectedSuppliers]);

  const buildMonthlyPayload = useCallback(() => {
    const user = getUser();
    const contractPairs: Array<[number, number]> = effectiveContractBranchKeys.map((bk) => {
      const [e, f] = bk.split('-').map(Number);
      return [e, f];
    });
    return {
      company_id: user?.company_id || undefined,
      contract_branches: contractPairs,
      cod_fornecedores: effectiveMonthlyFornecedores,
      cod_ctr:
        !monthlyScopeAllBranch && singleSelectedSupplier && selectedContract
          ? Number(selectedContract)
          : undefined,
      months: monthlyMonths > 0 ? monthlyMonths : 6,
      date_from: monthlyMonths === 0 ? monthlyDateFrom : undefined,
      date_to: monthlyMonths === 0 ? monthlyDateTo : undefined,
      payment_status_filter: monthlyPayFilter,
    };
  }, [
    effectiveContractBranchKeys,
    effectiveMonthlyFornecedores,
    monthlyDateFrom,
    monthlyDateTo,
    monthlyMonths,
    monthlyPayFilter,
    monthlyScopeAllBranch,
    selectedContract,
    singleSelectedSupplier,
  ]);

  const loadMonthlyHistory = useCallback(async () => {
    if (branches.length === 0) return;
    setLoadingMonthly(true);
    setMonthlyError(null);
    try {
      const token = getToken();
      const body = buildMonthlyPayload();
      const res = await fetch(`${API_URL}/horus-supplier-consignment/monthly-history`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Não foi possível carregar o histórico mensal de acertos.');
      setMonthlyData(data);
    } catch (err: any) {
      setMonthlyError(err?.message || 'Erro ao carregar histórico mensal de acertos.');
    } finally {
      setLoadingMonthly(false);
    }
  }, [branches.length, buildMonthlyPayload]);

  useEffect(() => {
    if (activeTab === 'MENSAL') {
      loadMonthlyHistory();
    }
  }, [activeTab, loadMonthlyHistory]);

  // Limpa drill-downs ao trocar filtros principais do mensal
  useEffect(() => {
    setMonthlyDrillMonth(null);
    setMonthlyDrillSupplier(null);
  }, [monthlyMonths, monthlyPayFilter, monthlyScopeAllBranch, effectiveContractBranchKeys]);

  const visibleMonthlySettlements = useMemo(() => {
    const list = monthlyData?.settlements || [];
    return list.filter((it) => {
      if (monthlyDrillMonth && it.month_key !== monthlyDrillMonth) return false;
      if (monthlyDrillSupplier && it.cod_fornecedor !== monthlyDrillSupplier.cod) return false;
      return true;
    });
  }, [monthlyData?.settlements, monthlyDrillMonth, monthlyDrillSupplier]);

  // ── 7. Filtragem Local na Grade + Navegação Access ────────────────────────
  const visibleSuppliers = useMemo(() => {
    if (!gridFilter.trim()) return suppliers;
    const t = gridFilter.trim().toLowerCase();
    return suppliers.filter(
      (s) =>
        s.nom_fornecedor.toLowerCase().includes(t) ||
        String(s.cod_fornecedor).includes(t) ||
        (s.cnpj_fornecedor || '').includes(t) ||
        s.contracts.some((c) => String(c).includes(t))
    );
  }, [gridFilter, suppliers]);

  const visibleItems = useMemo(() => {
    if (!gridFilter.trim()) return supplierItems;
    const t = gridFilter.trim().toLowerCase();
    return supplierItems.filter(
      (it) =>
        it.nom_item.toLowerCase().includes(t) ||
        it.isbn.toLowerCase().includes(t) ||
        it.nom_editora.toLowerCase().includes(t) ||
        (it.nom_genero || '').toLowerCase().includes(t) ||
        String(it.cod_item).includes(t) ||
        String(it.cod_ctr).includes(t)
    );
  }, [gridFilter, supplierItems]);

  const totalVisibleRows = infoViewMode === 'ITEMS' ? visibleItems.length : visibleSuppliers.length;

  const clampedRowIndex = useMemo(() => {
    if (totalVisibleRows === 0) return 0;
    return Math.min(Math.max(0, activeRowIndex), totalVisibleRows - 1);
  }, [activeRowIndex, totalVisibleRows]);

  const detailTotals = useMemo(() => {
    let totalScf = 0;
    let totalSpa = 0;
    let totalQty = 0;
    let totalNet = 0;
    let itemsCount = 0;
    for (const it of supplierItems) {
      totalScf += it.scf;
      totalSpa += it.spa;
      const q = editedQtyMap[itemRowKey(it)] ?? 0;
      if (q > 0) {
        itemsCount += 1;
        totalQty += q;
        totalNet += q * it.vlr_liquido;
      }
    }
    return { totalScf, totalSpa, totalQty, totalNet, itemsCount };
  }, [editedQtyMap, supplierItems]);

  const handleQtyChange = (it: SupplierItemRow, rawVal: string) => {
    const key = itemRowKey(it);
    const cleaned = rawVal.replace(/\D/g, '');
    let num = cleaned ? parseInt(cleaned, 10) : 0;
    if (num > it.scf) {
      num = it.scf;
      toast.warning(`Limitado ao saldo máximo do contrato (${it.scf} un.) para não negativar.`);
    }
    setEditedQtyMap((prev) => ({ ...prev, [key]: num }));
  };

  const handleQtyKeyDown = (e: React.KeyboardEvent<HTMLInputElement>, idx: number) => {
    if (e.key === 'Enter' || e.key === 'ArrowDown') {
      e.preventDefault();
      const next = visibleItems[idx + 1];
      if (next) {
        setActiveRowIndex(idx + 1);
        setSelectedCalcItem(next);
        const el = qtyInputRefs.current[itemRowKey(next)];
        el?.focus();
        el?.select();
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      const prev = visibleItems[idx - 1];
      if (prev) {
        setActiveRowIndex(idx - 1);
        setSelectedCalcItem(prev);
        const el = qtyInputRefs.current[itemRowKey(prev)];
        el?.focus();
        el?.select();
      }
    }
  };

  // ── 8. Ações de Rodapé: Exportar & Gerar Acerto ──────────────────────────
  const handleExportExcel = async () => {
    setExportingExcel(true);
    try {
      const token = getToken();
      if (activeTab === 'MENSAL') {
        const res = await fetch(`${API_URL}/horus-supplier-consignment/export-monthly-excel`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify(buildMonthlyPayload()),
        });
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.detail || 'Não foi possível exportar o histórico mensal.');
        }
        const blob = await res.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `acertos_mensais_consignacao_${monthlyMonths > 0 ? `${monthlyMonths}m` : 'periodo'}.xlsx`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        window.URL.revokeObjectURL(url);
        toast.success('Planilha de Acertos Mensais exportada com sucesso!');
        return;
      }

      const fp = buildFilterPayload();
      const isDetail = infoViewMode === 'ITEMS' && focusedSupplier;
      const body: any = {
        ...fp,
        export_scope: isDetail ? 'SUPPLIER_DETAIL' : 'MASSIVE',
      };
      if (isDetail && focusedSupplier) {
        body.cod_empresa = focusedSupplier.cod_empresa;
        body.cod_filial = focusedSupplier.cod_filial;
        body.cod_fornecedor = focusedSupplier.cod_fornecedor;
        body.include_qv = true;
      } else if (suppliers.length > 0) {
        body.cod_fornecedores = Array.from(new Set(suppliers.map((s) => s.cod_fornecedor)));
        body.include_qv = massiveProgress ? massiveProgress.includeQv : false;
      }
      const res = await fetch(`${API_URL}/horus-supplier-consignment/export-survey-excel`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.detail || 'Não foi possível exportar a planilha.');
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = isDetail && focusedSupplier
        ? `acerto_fornecedor_${focusedSupplier.cod_fornecedor}.xlsx`
        : 'levantamento_consignacao_fornecedores.xlsx';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      toast.success('Planilha Excel exportada com sucesso!');
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao exportar Excel.');
    } finally {
      setExportingExcel(false);
    }
  };

  const handleOpenGenerateModal = () => {
    if (infoViewMode === 'ITEMS') {
      const chosen: Array<SupplierItemRow & { qtd_acertar: number }> = [];
      for (const it of supplierItems) {
        const q = editedQtyMap[itemRowKey(it)] ?? 0;
        if (q > 0) chosen.push({ ...it, qtd_acertar: Math.min(q, it.scf) });
      }
      if (chosen.length === 0) {
        toast.warning('Nenhum item com quantidade maior que zero na coluna "Acertar".');
        return;
      }
      setConfirmModalPayload({
        title: `Gerar Acerto — ${focusedSupplier?.nom_fornecedor || 'Fornecedor'}`,
        subtitle: `${chosen.length} item(ns) conferidos com proteção anti-negativação`,
        mode: 'SINGLE_SUPPLIER',
        items: chosen,
      });
      return;
    }

    // Modo Massivo (Fornecedores)
    const targetKeys =
      selectedSupplierKeys.size > 0
        ? Array.from(selectedSupplierKeys)
        : visibleSuppliers
            .filter((s) => s.total_spa > 0)
            .map((s) => supplierKey(s.cod_empresa, s.cod_filial, s.cod_fornecedor));

    const allItems: Array<SupplierItemRow & { qtd_acertar: number }> = [];
    for (const skey of targetKeys) {
      for (const it of spaItemsBySupplier[skey] || []) {
        if (it.spa > 0) allItems.push({ ...it, qtd_acertar: Math.min(it.spa, it.scf) });
      }
    }
    if (allItems.length === 0) {
      toast.warning('Nenhum fornecedor selecionado possui itens com sugestão de acerto (SPA > 0).');
      return;
    }
    setConfirmModalPayload({
      title:
        targetKeys.length === 1
          ? `Gerar Acerto — ${allItems[0].nom_fornecedor}`
          : `Gerar Acerto Geral (${targetKeys.length} fornecedores)`,
      subtitle: `${allItems.length} item(ns) com revalidação transacional no Horus`,
      mode: targetKeys.length === 1 ? 'SINGLE_SUPPLIER' : 'BULK_SUPPLIERS',
      items: allItems,
    });
  };

  const executeSettlement = async () => {
    if (!confirmModalPayload) return;
    setSubmittingSettlement(true);
    try {
      const token = getToken();
      const fp = buildFilterPayload();
      const res = await fetch(`${API_URL}/horus-supplier-consignment/generate-settlement`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          company_id: fp.company_id,
          mode: confirmModalPayload.mode,
          execution_mode: executionMode,
          filters_snapshot: fp,
          auto_cap_to_max_balance: autoCapToMax,
          items: confirmModalPayload.items.map((it) => ({
            cod_empresa: it.cod_empresa,
            cod_filial: it.cod_filial,
            cod_ctr: it.cod_ctr,
            cod_fornecedor: it.cod_fornecedor,
            nom_fornecedor: it.nom_fornecedor,
            cod_item: it.cod_item,
            isbn: it.isbn,
            nom_item: it.nom_item,
            qtd_acertar: it.qtd_acertar,
            vlr_liquido: it.vlr_liquido,
            scf: it.scf,
            sgc: it.sgc,
            scc_clientes: it.scc_clientes,
            sce_eventos: it.sce_eventos,
            sde: it.sde,
            sep: it.sep,
            spag: it.spag,
            spa: it.spa,
            qv: it.qv,
          })),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Não foi possível processar o acerto no Horus.');

      setConfirmModalPayload(null);
      setBatchResultModal(data);
      if (executionMode === 'COMMIT_HORUS' && (data.summary?.committed_count ?? 0) > 0) {
        toast.success(`Conferência gravada no Horus (Lote #${data.batch_id})!`);
        if (infoViewMode === 'ITEMS' && focusedSupplier) openSupplierItems(focusedSupplier);
        else if (selectedSuppliers.length === 1) runSingleSupplierSearch();
      } else {
        toast.success(`Lote #${data.batch_id} validado e salvo no histórico!`);
      }
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao processar acerto.');
    } finally {
      setSubmittingSettlement(false);
    }
  };

  const downloadBatchExcel = async (batchId: number) => {
    try {
      const token = getToken();
      const user = getUser();
      const cidParam = user?.company_id ? `?company_id=${user.company_id}` : '';
      const res = await fetch(`${API_URL}/horus-supplier-consignment/batches/${batchId}/export-excel${cidParam}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error('Falha ao baixar planilha do lote.');
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `acerto_consignacao_lote_${batchId}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao baixar Excel.');
    }
  };

  const rollbackBatch = async (batch: AuditBatchRow) => {
    if (
      !window.confirm(
        `Estornar a conferência do Lote #${batch.id} (${batch.nom_fornecedor || 'Geral'}) no Horus?\n\nSomente itens ainda não faturados serão revertidos.`
      )
    ) {
      return;
    }
    setRollingBackBatchId(batch.id);
    try {
      const token = getToken();
      const user = getUser();
      const cidParam = user?.company_id ? `?company_id=${user.company_id}` : '';
      const res = await fetch(`${API_URL}/horus-supplier-consignment/batches/${batch.id}/rollback-horus${cidParam}`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Não foi possível estornar o lote.');
      toast.success(data.message || 'Estorno concluído.');
      loadAuditBatches();
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao estornar.');
    } finally {
      setRollingBackBatchId(null);
    }
  };

  // ── Estados de Carregamento / Erro Inicial ────────────────────────────────

  if (loadingContext) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[60vh] gap-2.5 text-slate-600 dark:text-slate-300">
        <Loader2 className="w-7 h-7 animate-spin text-indigo-600" />
        <p className="text-sm font-medium">Conectando ao Horus e carregando filiais e locais...</p>
      </div>
    );
  }

  if (contextError) {
    return (
      <div className="max-w-xl mx-auto mt-10 p-5 rounded-xl bg-white dark:bg-slate-900 border border-rose-200 dark:border-rose-900 shadow-sm">
        <div className="flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
          <div>
            <h2 className="text-sm font-bold text-slate-900 dark:text-white">
              Não foi possível abrir o Acerto de Consignação
            </h2>
            <p className="text-[13px] text-slate-600 dark:text-slate-300 mt-1">{contextError}</p>
            <button
              onClick={loadContext}
              className="mt-3 inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-semibold"
            >
              <RefreshCw className="w-4 h-4" />
              Tentar Novamente
            </button>
          </div>
        </div>
      </div>
    );
  }

  // ── Render Principal (Access Moderno) ─────────────────────────────────────

  return (
    <div className="flex flex-col gap-2.5 h-[calc(100vh-74px)] min-h-[640px]">
      {/* ── 1. Painel de Filtros Compacto (Access Moderno — 2 Colunas) ────── */}
      <div className="bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 shadow-xs shrink-0">
        {/* Barra de Título Fina */}
        <div className="px-3.5 py-2 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <ClipboardCheck className="w-4 h-4 text-indigo-600 shrink-0" />
            <h1 className="text-sm font-bold text-slate-900 dark:text-white truncate">
              Acerto de Consignação — COMPRA (Fornecedores)
            </h1>
            <span className="hidden sm:inline-flex px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-xs font-semibold text-slate-600 dark:text-slate-300">
              SDE sem descontar reservado
            </span>
          </div>
          <button
            type="button"
            onClick={() => setFiltersCollapsed((v) => !v)}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-xs font-semibold text-slate-600 dark:text-slate-300 transition"
          >
            {filtersCollapsed ? 'Mostrar Filtros' : 'Recolher Filtros'}
            {filtersCollapsed ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
          </button>
        </div>

        {contextWarning && (
          <div className="mx-3.5 mt-2 px-3 py-1.5 rounded-lg bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 text-xs text-amber-800 dark:text-amber-300 flex items-center gap-2">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
            <span>{contextWarning}</span>
          </div>
        )}

        {!filtersCollapsed && (
          <div className="p-3 grid grid-cols-1 lg:grid-cols-12 gap-3.5">
            {/* COLUNA ESQUERDA: Combos principais (Filial, Editora, Fornecedor, Status, Contrato, Período) */}
            <div className="lg:col-span-7 grid grid-cols-1 sm:grid-cols-12 gap-x-3 gap-y-2 items-center">
              {/* Filial(is) */}
              <label className="sm:col-span-2 text-xs font-bold text-slate-600 dark:text-slate-300 sm:text-right">
                Filial(is):
              </label>
              <div className="sm:col-span-10">
                <MultiSelectCombo
                  items={branchComboItems}
                  selected={selectedBranchKeys}
                  onChange={setSelectedBranchKeys}
                  allLabel="(TODAS AS FILIAIS)"
                  placeholder="Selecionar filial(is)..."
                />
              </div>

              {/* Editora */}
              <label className="sm:col-span-2 text-xs font-bold text-slate-600 dark:text-slate-300 sm:text-right">
                Editora:
              </label>
              <div className="sm:col-span-4">
                <SearchableCombo
                  items={publisherComboItems}
                  value={selectedPublisher}
                  onChange={setSelectedPublisher}
                  allLabel="(TODAS)"
                  disabled={loadingOptions}
                />
              </div>

              {/* Status */}
              <label className="sm:col-span-2 text-xs font-bold text-slate-600 dark:text-slate-300 sm:text-right">
                Status:
              </label>
              <div className="sm:col-span-4">
                <select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value as any)}
                  className="w-full h-9 px-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-medium text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
                >
                  <option value="B">EM BALANÇO</option>
                  <option value="AB">ATIVOS (ABERTO + BALANÇO)</option>
                  <option value="A">ABERTO</option>
                </select>
              </div>

              {/* Fornecedor(es) — Multi-seleção com data do último acerto */}
              <label className="sm:col-span-2 text-xs font-bold text-slate-600 dark:text-slate-300 sm:text-right">
                Fornecedor(es):
              </label>
              <div className="sm:col-span-6">
                <MultiSelectCombo
                  items={supplierComboItems}
                  selected={selectedSuppliers}
                  onChange={setSelectedSuppliers}
                  placeholder="Selecionar fornecedor(es)..."
                  selectedCountSuffix="fornecedores"
                  allLabel={
                    loadingOptions
                      ? 'Carregando fornecedores Em Balanço...'
                      : `(TODOS — MASSIVO: ${supplierOptions.length} EM BALANÇO)`
                  }
                  headerNote={`Contratos ${
                    statusFilter === 'B' ? 'EM BALANÇO' : statusFilter === 'A' ? 'ABERTOS' : 'ATIVOS'
                  } c/ saldo (${supplierOptions.length})`}
                  headerExtra={
                    <button
                      type="button"
                      onClick={() =>
                        setSupplierSortMode((m) => (m === 'NAME' ? 'OLDEST_SETTLEMENT' : 'NAME'))
                      }
                      className="px-2 py-0.5 rounded bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-xs font-semibold text-indigo-700 dark:text-indigo-300 hover:bg-indigo-50 transition"
                      title="Alternar ordenação da lista de fornecedores"
                    >
                      {supplierSortMode === 'NAME' ? 'Ordenar: Últ. acerto' : 'Ordenar: A–Z'}
                    </button>
                  }
                  panelClassName="left-0 w-full sm:w-[480px] min-w-[320px]"
                  footerNote="Marque 1 fornecedor (conferência detalhada), vários fornecedores específicos ou deixe vazio para todos."
                  disabled={loadingOptions || Boolean(massiveProgress?.active)}
                />
              </div>

              {/* Contrato */}
              <label className="sm:col-span-1 text-xs font-bold text-slate-600 dark:text-slate-300 sm:text-right">
                Ctr:
              </label>
              <div className="sm:col-span-3">
                <SearchableCombo
                  items={contractComboItems}
                  value={selectedContract}
                  onChange={setSelectedContract}
                  allLabel="(TODOS)"
                  disabled={!singleSelectedSupplier || contractComboItems.length === 0 || Boolean(massiveProgress?.active)}
                />
              </div>

              {/* Período De / Até */}
              <label className="sm:col-span-2 text-xs font-bold text-slate-600 dark:text-slate-300 sm:text-right">
                Período:
              </label>
              <div className="sm:col-span-10 flex flex-wrap items-center gap-2">
                <input
                  type="date"
                  value={dateFrom}
                  onChange={(e) => setDateFrom(e.target.value)}
                  disabled={useLastSettlementDate}
                  className="h-9 px-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] disabled:opacity-45"
                />
                <span className="text-xs font-bold text-slate-500">Até</span>
                <input
                  type="date"
                  value={dateTo}
                  onChange={(e) => setDateTo(e.target.value)}
                  disabled={useLastSettlementDate}
                  className="h-9 px-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] disabled:opacity-45"
                />
                {useLastSettlementDate && (
                  <span className="text-xs text-emerald-700 dark:text-emerald-400 font-medium">
                    Usando último acerto (ou criação do contrato)
                  </span>
                )}
              </div>
            </div>

            {/* COLUNA DIREITA: Combos de Locais/Outras Filiais (SDE) + Opções + Botão Buscar */}
            <div className="lg:col-span-5 lg:border-l lg:border-slate-200 dark:lg:border-slate-800 lg:pl-3.5 flex flex-col justify-between gap-2">
              <div className="space-y-2">
                {/* Combo Multi-Select de Locais de Estoque (SDE) */}
                <div className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-center">
                  <label className="sm:col-span-4 text-xs font-bold text-slate-600 dark:text-slate-300 sm:text-right">
                    Local(is) SDE:
                  </label>
                  <div className="sm:col-span-8">
                    <MultiSelectCombo
                      items={localComboItems}
                      selected={selectedLocalKeys}
                      onChange={setSelectedLocalKeys}
                      allLabel={includeArmazenagemWhenAll ? '(TODOS OS LOCAIS)' : '(TODOS VENDÁVEIS)'}
                      placeholder="Selecionar local(is)..."
                      footerNote="SDE = Saldo Disponível direto dos locais marcados."
                    />
                  </div>
                </div>

                {/* Combo Multi-Select de Outras Filiais no SDE */}
                {branches.length > 1 && (
                  <div className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-center">
                    <label className="sm:col-span-4 text-xs font-bold text-slate-600 dark:text-slate-300 sm:text-right">
                      Outras Filiais SDE:
                    </label>
                    <div className="sm:col-span-8">
                      <MultiSelectCombo
                        items={extraBranchComboItems}
                        selected={extraSdeBranchKeys}
                        onChange={setExtraSdeBranchKeys}
                        allLabel="(NENHUMA FILIAL EXTRA)"
                        placeholder="Somar saldo de outras filiais..."
                      />
                    </div>
                  </div>
                )}

                {/* Checkboxes Compactos (Opções do Relatório) */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-3 gap-y-1.5 pt-1 text-xs text-slate-700 dark:text-slate-200">
                  <label className="flex items-center gap-1.5 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={omitCompletedItems}
                      onChange={(e) => setOmitCompletedItems(e.target.checked)}
                      className="w-3.5 h-3.5 rounded text-indigo-600"
                    />
                    <span>Omitir acertos concluídos</span>
                  </label>
                  <label className="flex items-center gap-1.5 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={onlyWithSpa}
                      onChange={(e) => setOnlyWithSpa(e.target.checked)}
                      className="w-3.5 h-3.5 rounded text-indigo-600"
                    />
                    <span className="font-semibold">Mostrar somente acertos</span>
                  </label>
                  <label className="flex items-center gap-1.5 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={useLastSettlementDate}
                      onChange={(e) => setUseLastSettlementDate(e.target.checked)}
                      className="w-3.5 h-3.5 rounded text-emerald-600"
                    />
                    <span>Vendas desde último acerto</span>
                  </label>
                  <label className="flex items-center gap-1.5 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={includeEventsInScc}
                      onChange={(e) => setIncludeEventsInScc(e.target.checked)}
                      className="w-3.5 h-3.5 rounded text-indigo-600"
                    />
                    <span>Proteger Eventos (SCE)</span>
                  </label>
                  {selectedLocalKeys.length === 0 && (
                    <label className="flex items-center gap-1.5 cursor-pointer select-none sm:col-span-2">
                      <input
                        type="checkbox"
                        checked={includeArmazenagemWhenAll}
                        onChange={(e) => setIncludeArmazenagemWhenAll(e.target.checked)}
                        className="w-3.5 h-3.5 rounded text-indigo-600"
                      />
                      <span>Incluir locais de armazenagem/avaria quando todos selecionados</span>
                    </label>
                  )}
                </div>
              </div>

              {/* Modo de Levantamento Ativo + Estratégia Multi-fornecedor + Botão Buscar */}
              <div className="space-y-1.5 pt-1.5 border-t border-slate-100 dark:border-slate-800">
                <div
                  className={`px-2.5 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 ${
                    selectedSuppliers.length === 1
                      ? 'bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-300 border border-emerald-200/80 dark:border-emerald-800/60'
                      : selectedSuppliers.length > 1
                      ? 'bg-indigo-50 dark:bg-indigo-950/30 text-indigo-800 dark:text-indigo-300 border border-indigo-200/80 dark:border-indigo-800/60'
                      : 'bg-amber-50 dark:bg-amber-950/30 text-amber-800 dark:text-amber-300 border border-amber-200/80 dark:border-amber-800/60'
                  }`}
                >
                  {selectedSuppliers.length === 1 ? (
                    <>
                      <Zap className="w-3.5 h-3.5 shrink-0 text-emerald-600" />
                      <span className="truncate">
                        <strong>Modo Rápido (1 Fornecedor):</strong>{' '}
                        {selectedSupplierMeta?.nom_fornecedor || `#${singleSelectedSupplier}`}
                        {selectedContract ? ` • Ctr #${selectedContract}` : ''} (com QV completo)
                      </span>
                    </>
                  ) : selectedSuppliers.length > 1 ? (
                    <>
                      <Zap className="w-3.5 h-3.5 shrink-0 text-indigo-600" />
                      <span className="truncate">
                        <strong>Modo Selecionados ({selectedSuppliers.length} fornecedores):</strong> levantamento focado em lotes de 4
                      </span>
                    </>
                  ) : (
                    <>
                      <ShieldCheck className="w-3.5 h-3.5 shrink-0 text-amber-600" />
                      <span className="truncate">
                        <strong>Modo Massivo Seguro:</strong> {supplierOptions.length} fornecedor(es) Em Balanço em lotes de 4
                      </span>
                    </>
                  )}
                </div>

                <div className="flex items-center justify-between gap-2">
                  <select
                    value={multiSupplierStrategy}
                    onChange={(e) => setMultiSupplierStrategy(e.target.value as any)}
                    title="Regra quando o mesmo ISBN existe em 2 ou mais fornecedores (SGC > SCF)"
                    className="h-9 px-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-medium text-slate-700 dark:text-slate-200 max-w-[200px]"
                  >
                    <option value="FIFO_OLDEST_CONTRACT">Multi-Forn: FIFO (Mais antigo)</option>
                    <option value="FLAG_MANUAL_REVIEW">Multi-Forn: Revisão manual</option>
                  </select>

                  <button
                    type="button"
                    onClick={handleSearch}
                    disabled={loadingSearch || loadingOptions || Boolean(massiveProgress?.active)}
                    className="h-9 px-4 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white text-[13px] font-bold inline-flex items-center gap-2 shadow-xs transition shrink-0"
                  >
                    {loadingSearch || massiveProgress?.active ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <RefreshCw className="w-4 h-4" />
                    )}
                    {massiveProgress?.active
                      ? 'Processando Lotes...'
                      : loadingSearch
                      ? 'Buscando...'
                      : selectedSuppliers.length === 1 && selectedContract
                      ? 'Buscar Contrato'
                      : selectedSuppliers.length === 1
                      ? 'Buscar Fornecedor'
                      : selectedSuppliers.length > 1
                      ? `Buscar (${selectedSuppliers.length} Fornec.)`
                      : 'Levantamento Massivo'}
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* ── 2. Área Principal com Abas Estilo Access Moderno ─────────────── */}
      <div className="flex-1 min-h-0 flex flex-col bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 shadow-xs overflow-hidden">
        {/* Barra de Abas (Informações | Legenda | Cálculo SPA | Lotes Auditados) */}
        <div className="px-3 pt-2 border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900 flex items-center justify-between gap-2 flex-wrap shrink-0">
          <div className="flex items-center gap-1">
            {[
              { id: 'INFO', label: 'Informações', icon: Table2 },
              { id: 'MENSAL', label: 'Acertos Mensais', icon: BarChart3 },
              { id: 'LEGENDA', label: 'Legenda', icon: Info },
              { id: 'CALCULO_SPA', label: 'Cálculo SPA', icon: Calculator },
              { id: 'LOTES', label: 'Lotes Auditados', icon: History },
            ].map((tab) => {
              const Icon = tab.icon;
              const active = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id as any)}
                  className={`px-3.5 py-2 text-[13px] font-semibold rounded-t-lg border-t border-x inline-flex items-center gap-1.5 -mb-px transition ${
                    active
                      ? 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-indigo-700 dark:text-indigo-300'
                      : 'bg-transparent border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  {tab.label}
                </button>
              );
            })}
          </div>

          {/* Busca rápida na grade (quando na aba Informações) */}
          {activeTab === 'INFO' && (suppliers.length > 0 || supplierItems.length > 0) && (
            <div className="flex items-center gap-2 pb-1.5">
              {infoViewMode === 'ITEMS' && selectedSuppliers.length !== 1 && (
                <button
                  type="button"
                  onClick={() => {
                    setInfoViewMode('SUPPLIERS');
                    setGridFilter('');
                    setActiveRowIndex(0);
                  }}
                  className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-50 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1"
                >
                  <ArrowLeft className="w-3.5 h-3.5" />
                  Fornecedores
                </button>
              )}
              {infoViewMode === 'ITEMS' && (
                <>
                  <button
                    type="button"
                    onClick={() => {
                      const next: Record<string, number> = {};
                      for (const it of supplierItems) next[itemRowKey(it)] = it.spa;
                      setEditedQtyMap(next);
                      toast.info('Quantidades preenchidas com a sugestão SPA.');
                    }}
                    className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-50 text-xs font-semibold text-slate-700 dark:text-slate-200"
                  >
                    Aplicar SPA
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const next: Record<string, number> = {};
                      for (const it of supplierItems) next[itemRowKey(it)] = 0;
                      setEditedQtyMap(next);
                    }}
                    className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-50 text-xs font-semibold text-slate-700 dark:text-slate-200"
                  >
                    Zerar
                  </button>
                </>
              )}
              <div className="relative w-56">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={gridFilter}
                  onChange={(e) => {
                    setGridFilter(e.target.value);
                    setActiveRowIndex(0);
                  }}
                  placeholder={infoViewMode === 'ITEMS' ? 'Filtrar ISBN, título, editora...' : 'Filtrar fornecedor...'}
                  className="w-full h-8 pl-8 pr-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px]"
                />
              </div>
            </div>
          )}
        </div>

        {/* ── CONTEÚDO DA ABA 1: INFORMAÇÕES (PLANILHA EXCEL) ─────────────── */}
        {activeTab === 'INFO' && (
          <div className="flex-1 min-h-0 flex flex-col">
            {searchError && (
              <div className="m-3 p-3 rounded-lg bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-800 text-[13px] text-rose-800 dark:text-rose-200 flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0 text-rose-600" />
                <span>{searchError}</span>
              </div>
            )}

            {/* ── BARRA DE PROGRESSO EM TEMPO REAL DO LEVANTAMENTO MASSIVO ─── */}
            {massiveProgress && (
              <div
                className={`px-3.5 py-2.5 border-b flex flex-col gap-1.5 shrink-0 ${
                  massiveProgress.active
                    ? 'bg-indigo-50/80 dark:bg-indigo-950/35 border-indigo-200 dark:border-indigo-900'
                    : massiveProgress.aborted
                    ? 'bg-amber-50/80 dark:bg-amber-950/30 border-amber-200 dark:border-amber-900'
                    : 'bg-emerald-50/75 dark:bg-emerald-950/25 border-emerald-200 dark:border-emerald-900'
                }`}
              >
                {(() => {
                  const pct =
                    massiveProgress.totalSuppliers > 0
                      ? Math.min(100, Math.round((massiveProgress.processedSuppliers / massiveProgress.totalSuppliers) * 100))
                      : 0;
                  const elapsedSec = Math.max(
                    1,
                    Math.round(((massiveProgress.finishedAt || Date.now()) - massiveProgress.startedAt) / 1000)
                  );
                  return (
                    <>
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <div className="flex items-center gap-2 min-w-0">
                          {massiveProgress.active ? (
                            <Loader2 className="w-4 h-4 animate-spin text-indigo-600 shrink-0" />
                          ) : massiveProgress.aborted ? (
                            <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
                          ) : (
                            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                          )}
                          <span className="font-bold text-slate-900 dark:text-white">
                            {massiveProgress.active
                              ? `Levantamento Massivo em andamento — Lote ${massiveProgress.currentBatch} de ${massiveProgress.totalBatches} (${pct}%)`
                              : massiveProgress.aborted
                              ? `Levantamento interrompido em ${massiveProgress.processedSuppliers} de ${massiveProgress.totalSuppliers} fornecedores (${pct}%)`
                              : `Levantamento Massivo concluído: ${massiveProgress.processedSuppliers} fornecedores analisados em ${elapsedSec}s`}
                          </span>
                          <span className="font-mono text-slate-600 dark:text-slate-300">
                            • {massiveProgress.processedSuppliers}/{massiveProgress.totalSuppliers} fornec.
                            {massiveProgress.failedBatches > 0 ? ` • ${massiveProgress.failedBatches} lote(s) pulado(s)` : ''}
                            {!massiveProgress.includeQv ? ' • Modo Rápido (QV ao abrir fornecedor)' : ''}
                          </span>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          {massiveProgress.active ? (
                            <button
                              type="button"
                              onClick={handleStopMassiveSurvey}
                              className="px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold inline-flex items-center gap-1 shadow-xs transition"
                            >
                              <Square className="w-3 h-3 fill-current" />
                              Parar Levantamento
                            </button>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setMassiveProgress(null)}
                              className="p-1 rounded hover:bg-slate-200/70 dark:hover:bg-slate-800 text-slate-500"
                              title="Fechar aviso"
                            >
                              <X className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </div>
                      </div>

                      <div className="w-full h-2 rounded-full bg-slate-200/90 dark:bg-slate-800 overflow-hidden">
                        <div
                          className={`h-full rounded-full transition-all duration-300 ${
                            massiveProgress.active
                              ? 'bg-indigo-600'
                              : massiveProgress.aborted
                              ? 'bg-amber-500'
                              : 'bg-emerald-600'
                          }`}
                          style={{ width: `${massiveProgress.active ? Math.max(4, pct) : pct}%` }}
                        />
                      </div>

                      {massiveProgress.active && massiveProgress.currentNames.length > 0 && (
                        <p className="text-xs text-slate-600 dark:text-slate-300 truncate">
                          Analisando agora: <strong>{massiveProgress.currentNames.join(', ')}</strong>
                        </p>
                      )}
                    </>
                  );
                })()}
              </div>
            )}

            {infoViewMode === 'ITEMS' && focusedSupplier && (
              <div className="px-3.5 py-1.5 bg-indigo-50/60 dark:bg-indigo-950/30 border-b border-indigo-100 dark:border-indigo-900/60 flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-bold text-indigo-900 dark:text-indigo-200">
                  Fornecedor: {focusedSupplier.cod_fornecedor} — {focusedSupplier.nom_fornecedor}
                </span>
                <span className="text-slate-600 dark:text-slate-300 font-mono">
                  Contratos: {focusedSupplier.contracts.map((c) => `#${c}`).join(', ')} • Último Acerto:{' '}
                  {fmtDateBR(focusedSupplier.last_settlement_date)} • QV desde: {fmtDateBR(focusedSupplier.qv_since)}
                </span>
              </div>
            )}

            <div className="flex-1 overflow-auto">
              {loadingSearch && !massiveProgress?.active ? (
                <div className="h-full flex flex-col items-center justify-center gap-2.5 text-slate-500 p-8">
                  <Loader2 className="w-7 h-7 animate-spin text-indigo-600" />
                  <p className="text-sm font-semibold text-slate-800 dark:text-slate-100">
                    {selectedSupplierMeta
                      ? `Consultando ${selectedSupplierMeta.nom_fornecedor}${selectedContract ? ` (Contrato #${selectedContract})` : ''}...`
                      : 'Consultando contratos, estoques por local e vendas no Horus...'}
                  </p>
                  <p className="text-xs text-slate-500">
                    Calculando SCF, SGC, SCC, SCE, SDE (locais selecionados), SPA e QV em tempo real.
                  </p>
                </div>
              ) : !surveySummary ? (
                <div className="h-full flex flex-col items-center justify-center text-center p-8 text-slate-500">
                  <Table2 className="w-10 h-10 text-slate-300 dark:text-slate-700 mb-3" />
                  <p className="text-sm font-bold text-slate-800 dark:text-slate-100">
                    Pronto para o Levantamento de Consignação com Fornecedores
                  </p>
                  <div className="mt-3 max-w-2xl grid grid-cols-1 sm:grid-cols-2 gap-3 text-left">
                    <div className="p-3 rounded-xl border border-emerald-200/80 dark:border-emerald-900/60 bg-emerald-50/40 dark:bg-emerald-950/15">
                      <p className="text-xs font-bold text-emerald-800 dark:text-emerald-300 flex items-center gap-1.5">
                        <Zap className="w-3.5 h-3.5" />
                        1. Conferência Rápida (1 Contrato / Fornecedor)
                      </p>
                      <p className="text-[13px] text-slate-600 dark:text-slate-300 mt-1 leading-snug">
                        Selecione um <strong>Fornecedor</strong> (somente contratos <em>Em Balanço</em>) e, se desejar, o <strong>Contrato</strong> acima, depois clique em <strong>Buscar Fornecedor</strong> (~1–2s com QV completo).
                      </p>
                    </div>
                    <div className="p-3 rounded-xl border border-indigo-200/80 dark:border-indigo-900/60 bg-indigo-50/40 dark:bg-indigo-950/15">
                      <p className="text-xs font-bold text-indigo-800 dark:text-indigo-300 flex items-center gap-1.5">
                        <ShieldCheck className="w-3.5 h-3.5" />
                        2. Levantamento Massivo Seguro (Todos)
                      </p>
                      <p className="text-[13px] text-slate-600 dark:text-slate-300 mt-1 leading-snug">
                        Deixe Fornecedor em <strong>(TODOS)</strong> e clique em <strong>Levantamento Massivo</strong>. Processa em lotes de 4 fornecedores com barra de progresso ao vivo e botão <strong>Parar</strong> sem travar o Horus.
                      </p>
                    </div>
                  </div>
                </div>
              ) : infoViewMode === 'SUPPLIERS' ? (
                visibleSuppliers.length === 0 ? (
                  <div className="h-full flex flex-col items-center justify-center p-8 text-slate-500">
                    {massiveProgress?.active ? (
                      <>
                        <Loader2 className="w-7 h-7 animate-spin text-indigo-600 mb-2" />
                        <p className="text-sm font-semibold text-slate-700 dark:text-slate-200">
                          Aguardando os primeiros fornecedores com sugestão SPA...
                        </p>
                        <p className="text-xs text-slate-500 mt-1">
                          Os resultados aparecem automaticamente aqui conforme cada lote é concluído.
                        </p>
                      </>
                    ) : (
                      <>
                        <CheckCircle2 className="w-8 h-8 text-emerald-500 mb-2" />
                        <p className="text-sm font-semibold text-slate-700 dark:text-slate-200">
                          Nenhum fornecedor encontrado com os filtros informados.
                        </p>
                      </>
                    )}
                  </div>
                ) : (
                  <table className="w-full text-left border-collapse">
                    <thead className="sticky top-0 z-10 bg-slate-100 dark:bg-slate-800 border-b border-slate-300 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200">
                      <tr>
                        <th className="py-2 px-2.5 w-9 text-center border-r border-slate-200 dark:border-slate-700">
                          <input
                            type="checkbox"
                            checked={
                              visibleSuppliers.filter((s) => s.total_spa > 0).length > 0 &&
                              selectedSupplierKeys.size === visibleSuppliers.filter((s) => s.total_spa > 0).length
                            }
                            onChange={(e) => {
                              if (e.target.checked) {
                                setSelectedSupplierKeys(
                                  new Set(
                                    visibleSuppliers
                                      .filter((s) => s.total_spa > 0)
                                      .map((s) => supplierKey(s.cod_empresa, s.cod_filial, s.cod_fornecedor))
                                  )
                                );
                              } else {
                                setSelectedSupplierKeys(new Set());
                              }
                            }}
                            className="w-3.5 h-3.5 rounded text-indigo-600"
                          />
                        </th>
                        <th className="py-2 px-2 w-8 text-center border-r border-slate-200 dark:border-slate-700" title="Sinalizado com sugestão">
                          ●
                        </th>
                        <th className="py-2 px-2.5 border-r border-slate-200 dark:border-slate-700">Cód.</th>
                        <th className="py-2 px-2.5 min-w-[240px] border-r border-slate-200 dark:border-slate-700">Fornecedor</th>
                        <th className="py-2 px-2.5 border-r border-slate-200 dark:border-slate-700">Filial</th>
                        <th className="py-2 px-2.5 border-r border-slate-200 dark:border-slate-700">Contratos</th>
                        <th className="py-2 px-2.5 border-r border-slate-200 dark:border-slate-700">Últ. Acerto</th>
                        <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700">Itens</th>
                        <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700" title={glossaryMap.SCF?.description}>
                          SCF
                        </th>
                        <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700" title={glossaryMap.SCC?.description}>
                          SCC
                        </th>
                        <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700" title={glossaryMap.SCE?.description}>
                          SCE
                        </th>
                        <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700" title={glossaryMap.SDE?.description}>
                          SDE
                        </th>
                        <th
                          className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700 bg-indigo-100/80 dark:bg-indigo-950/60 text-indigo-900 dark:text-indigo-200"
                          title={glossaryMap.SPA?.description}
                        >
                          SPA
                        </th>
                        <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700" title={glossaryMap.QV?.description}>
                          QV
                        </th>
                        <th className="py-2 px-2.5 text-right border-r border-slate-200 dark:border-slate-700">Vlr. Estimado</th>
                        <th className="py-2 px-2.5 text-center">Alertas</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200/80 dark:divide-slate-800 text-[13px]">
                      {visibleSuppliers.map((sup, idx) => {
                        const skey = supplierKey(sup.cod_empresa, sup.cod_filial, sup.cod_fornecedor);
                        const isSelectedRow = idx === clampedRowIndex;
                        const isChecked = selectedSupplierKeys.has(skey);
                        const hasSpa = sup.total_spa > 0;
                        return (
                          <tr
                            key={skey}
                            onClick={() => setActiveRowIndex(idx)}
                            onDoubleClick={() => openSupplierItems(sup)}
                            className={`cursor-pointer transition ${
                              isSelectedRow
                                ? 'bg-indigo-50/90 dark:bg-indigo-950/40'
                                : idx % 2 === 1
                                ? 'bg-slate-50/50 dark:bg-slate-900/50 hover:bg-indigo-50/40'
                                : 'bg-white dark:bg-slate-900 hover:bg-indigo-50/40'
                            }`}
                          >
                            <td
                              className="py-1.5 px-2.5 text-center border-r border-slate-100 dark:border-slate-800"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <input
                                type="checkbox"
                                disabled={!hasSpa}
                                checked={isChecked}
                                onChange={(e) => {
                                  const next = new Set(selectedSupplierKeys);
                                  if (e.target.checked) next.add(skey);
                                  else next.delete(skey);
                                  setSelectedSupplierKeys(next);
                                }}
                                className="w-3.5 h-3.5 rounded text-indigo-600 disabled:opacity-30"
                              />
                            </td>
                            <td className="py-1.5 px-2 text-center border-r border-slate-100 dark:border-slate-800">
                              <span
                                className={`inline-block w-2.5 h-2.5 rounded-full ${
                                  hasSpa ? 'bg-emerald-500' : 'bg-slate-300 dark:bg-slate-700'
                                }`}
                              />
                            </td>
                            <td className="py-1.5 px-2.5 font-mono text-slate-600 dark:text-slate-400 border-r border-slate-100 dark:border-slate-800">
                              {sup.cod_fornecedor}
                            </td>
                            <td className="py-1.5 px-2.5 border-r border-slate-100 dark:border-slate-800">
                              <button
                                type="button"
                                onClick={() => openSupplierItems(sup)}
                                className="font-semibold text-slate-900 dark:text-white hover:text-indigo-600 text-left"
                              >
                                {sup.nom_fornecedor}
                              </button>
                            </td>
                            <td className="py-1.5 px-2.5 text-xs text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                              {branchNameMap[branchKey(sup.cod_empresa, sup.cod_filial)] || `E${sup.cod_empresa}/F${sup.cod_filial}`}
                            </td>
                            <td className="py-1.5 px-2.5 font-mono text-xs text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800">
                              {sup.contracts.map((c) => `#${c}`).join(', ')}
                            </td>
                            <td className="py-1.5 px-2.5 font-mono text-xs text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                              {sup.last_settlement_date ? (
                                fmtDateBR(sup.last_settlement_date)
                              ) : (
                                <span className="text-slate-400 font-sans">Sem acerto</span>
                              )}
                            </td>
                            <td className="py-1.5 px-2 text-right font-mono text-xs text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800">
                              {sup.items_with_spa}/{sup.total_items}
                            </td>
                            <td className="py-1.5 px-2 text-right font-mono font-semibold border-r border-slate-100 dark:border-slate-800">
                              {fmtInt(sup.total_scf)}
                            </td>
                            <td className="py-1.5 px-2 text-right font-mono text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800">
                              {fmtInt(sup.total_scc)}
                            </td>
                            <td className="py-1.5 px-2 text-right font-mono text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800">
                              {fmtInt(sup.total_sce)}
                            </td>
                            <td className="py-1.5 px-2 text-right font-mono text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800">
                              {fmtInt(sup.total_sde)}
                            </td>
                            <td className="py-1.5 px-2 text-right font-mono font-bold text-indigo-800 dark:text-indigo-200 bg-indigo-50/70 dark:bg-indigo-950/30 border-r border-slate-100 dark:border-slate-800">
                              {fmtInt(sup.total_spa)}
                            </td>
                            <td
                              className="py-1.5 px-2 text-right font-mono text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800"
                              title={
                                massiveProgress && !massiveProgress.includeQv && sup.total_qv === 0
                                  ? 'QV desativado no modo massivo rápido. Clique no fornecedor para ver o QV completo.'
                                  : undefined
                              }
                            >
                              {massiveProgress && !massiveProgress.includeQv && sup.total_qv === 0 ? '—' : fmtInt(sup.total_qv)}
                            </td>
                            <td className="py-1.5 px-2.5 text-right font-mono font-bold text-slate-900 dark:text-white border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                              {fmtCurrency(sup.total_value_spa)}
                            </td>
                            <td className="py-1.5 px-2.5 text-center whitespace-nowrap">
                              {sup.pending_conference_items > 0 ? (
                                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-xs font-semibold">
                                  <ShieldAlert className="w-3 h-3" /> {sup.pending_conference_items} pend.
                                </span>
                              ) : sup.multi_supplier_items > 0 ? (
                                <span className="px-1.5 py-0.5 rounded bg-indigo-100 text-indigo-800 text-xs font-semibold">
                                  {sup.multi_supplier_items} multi
                                </span>
                              ) : (
                                <span className="text-xs text-slate-400">—</span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                )
              ) : visibleItems.length === 0 ? (
                <div className="h-full flex flex-col items-center justify-center p-8 text-slate-500">
                  <p className="text-sm font-semibold">Nenhum item encontrado neste filtro.</p>
                </div>
              ) : (
                /* GRADE ANALÍTICA ESTILO EXCEL (COLUNAS IGUAIS AO HORUS + ACERTAR INLINE) */
                <table className="w-full text-left border-collapse">
                  <thead className="sticky top-0 z-10 bg-slate-100 dark:bg-slate-800 border-b border-slate-300 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200">
                    <tr>
                      <th className="py-2 px-2 w-7 text-center border-r border-slate-200 dark:border-slate-700">●</th>
                      <th className="py-2 px-2 border-r border-slate-200 dark:border-slate-700">Código</th>
                      <th className="py-2 px-2 border-r border-slate-200 dark:border-slate-700">ISBN</th>
                      <th className="py-2 px-2.5 border-r border-slate-200 dark:border-slate-700">Editora</th>
                      <th className="py-2 px-2.5 min-w-[230px] border-r border-slate-200 dark:border-slate-700">Descrição Item</th>
                      <th className="py-2 px-2 border-r border-slate-200 dark:border-slate-700">Gênero</th>
                      <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700" title={glossaryMap.SCF?.description}>
                        SCF
                      </th>
                      <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700" title={glossaryMap.SCC?.description}>
                        SCC
                      </th>
                      <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700" title={glossaryMap.SCE?.description}>
                        SCE
                      </th>
                      <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700" title={glossaryMap.SDE?.description}>
                        SDE
                      </th>
                      <th
                        className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700 bg-indigo-100/80 dark:bg-indigo-950/60 text-indigo-900 dark:text-indigo-200"
                        title={glossaryMap.SPA?.description}
                      >
                        SPA
                      </th>
                      <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700" title={glossaryMap.QV?.description}>
                        QV
                      </th>
                      <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700" title={glossaryMap.SGC?.description}>
                        SGC
                      </th>
                      <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700" title={glossaryMap.SEP?.description}>
                        SEP
                      </th>
                      <th className="py-2 px-2 text-center border-r border-slate-200 dark:border-slate-700 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-900 dark:text-emerald-200">
                        Acertar
                      </th>
                      <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700">Vlr. Líq.</th>
                      <th className="py-2 px-2.5 text-right">Total</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200/80 dark:divide-slate-800 text-[13px]">
                    {visibleItems.map((it, idx) => {
                      const rk = itemRowKey(it);
                      const isSel = idx === clampedRowIndex;
                      const qtyVal = editedQtyMap[rk] ?? 0;
                      return (
                        <tr
                          key={rk}
                          onClick={() => {
                            setActiveRowIndex(idx);
                            setSelectedCalcItem(it);
                          }}
                          onDoubleClick={() => {
                            setActiveRowIndex(idx);
                            setSelectedCalcItem(it);
                            setActiveTab('CALCULO_SPA');
                          }}
                          className={`transition ${
                            isSel
                              ? 'bg-indigo-50/90 dark:bg-indigo-950/40'
                              : idx % 2 === 1
                              ? 'bg-slate-50/40 dark:bg-slate-900/50 hover:bg-indigo-50/30'
                              : 'bg-white dark:bg-slate-900 hover:bg-indigo-50/30'
                          }`}
                        >
                          <td className="py-1.5 px-2 text-center border-r border-slate-100 dark:border-slate-800">
                            <span
                              className={`inline-block w-2.5 h-2.5 rounded-full ${
                                it.spa > 0 ? 'bg-emerald-500' : 'bg-slate-300 dark:bg-slate-700'
                              }`}
                            />
                          </td>
                          <td className="py-1.5 px-2 font-mono text-xs text-slate-600 dark:text-slate-400 border-r border-slate-100 dark:border-slate-800">
                            {it.cod_item}
                          </td>
                          <td className="py-1.5 px-2 font-mono text-xs text-slate-700 dark:text-slate-200 border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                            {it.isbn || '—'}
                          </td>
                          <td className="py-1.5 px-2.5 text-xs text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800 max-w-[140px] truncate">
                            {it.nom_editora || '—'}
                          </td>
                          <td className="py-1.5 px-2.5 border-r border-slate-100 dark:border-slate-800">
                            <p className="font-medium text-slate-900 dark:text-white truncate max-w-[300px]" title={it.nom_item}>
                              {it.nom_item}
                            </p>
                            {(it.has_pending_conference || it.is_multi_supplier) && (
                              <div className="flex items-center gap-1 mt-0.5">
                                {it.has_pending_conference && (
                                  <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-xs font-semibold">
                                    {it.pending_conference_qty} pend. faturar
                                  </span>
                                )}
                                {it.is_multi_supplier && (
                                  <span className="px-1.5 py-0.5 rounded bg-indigo-100 text-indigo-800 text-xs font-semibold">
                                    Multi-fornec.
                                  </span>
                                )}
                              </div>
                            )}
                          </td>
                          <td className="py-1.5 px-2 text-xs text-slate-500 border-r border-slate-100 dark:border-slate-800 max-w-[120px] truncate">
                            {it.nom_genero || '—'}
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono font-bold border-r border-slate-100 dark:border-slate-800">
                            {fmtInt(it.scf)}
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800">
                            {fmtInt(it.scc_clientes)}
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800">
                            {fmtInt(it.sce_eventos)}
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono border-r border-slate-100 dark:border-slate-800">
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                setSelectedCalcItem(it);
                                setActiveTab('CALCULO_SPA');
                              }}
                              className="font-semibold text-indigo-600 dark:text-indigo-400 hover:underline"
                              title="Ver Cálculo SPA e saldo por filiais/locais"
                            >
                              {fmtInt(it.sde)}
                            </button>
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono font-bold text-indigo-800 dark:text-indigo-200 bg-indigo-50/70 dark:bg-indigo-950/30 border-r border-slate-100 dark:border-slate-800">
                            {fmtInt(it.spa)}
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800">
                            {fmtInt(it.qv)}
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono text-slate-500 border-r border-slate-100 dark:border-slate-800">
                            {fmtInt(it.sgc)}
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono text-slate-500 border-r border-slate-100 dark:border-slate-800">
                            {fmtInt(it.sep)}
                          </td>
                          <td className="py-1 px-2 text-center bg-emerald-50/40 dark:bg-emerald-950/20 border-r border-slate-100 dark:border-slate-800">
                            <input
                              ref={(el) => {
                                qtyInputRefs.current[rk] = el;
                              }}
                              type="text"
                              inputMode="numeric"
                              value={String(qtyVal)}
                              onChange={(e) => handleQtyChange(it, e.target.value)}
                              onKeyDown={(e) => handleQtyKeyDown(e, idx)}
                              onFocus={(e) => {
                                setActiveRowIndex(idx);
                                setSelectedCalcItem(it);
                                e.target.select();
                              }}
                              disabled={it.has_pending_conference || it.scf <= 0}
                              className="w-14 h-7 text-center font-mono font-bold rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 text-[13px] focus:outline-none focus:ring-2 focus:ring-emerald-500 disabled:opacity-40"
                            />
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono text-slate-700 dark:text-slate-200 border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                            {fmtCurrency(it.vlr_liquido)}
                          </td>
                          <td className="py-1.5 px-2.5 text-right font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">
                            {fmtCurrency(qtyVal * it.vlr_liquido)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        )}

        {/* ── CONTEÚDO DA ABA 2: ACERTOS MENSAIS, MÉDIAS & STATUS PAGO ───── */}
        {activeTab === 'MENSAL' && (
          <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
            {/* Barra de Filtros da Visão Mensal (Período 3m / 6m / 1a / 2a / Personalizado + Status Pagamento) */}
            <div className="px-3.5 py-2.5 border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/60 flex flex-wrap items-center justify-between gap-2.5 shrink-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-bold text-slate-600 dark:text-slate-300 inline-flex items-center gap-1">
                  <Calendar className="w-3.5 h-3.5 text-indigo-600" />
                  Período:
                </span>
                <div className="inline-flex items-center rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 p-0.5">
                  {[
                    { m: 3 as const, label: '3 meses' },
                    { m: 6 as const, label: '6 meses' },
                    { m: 12 as const, label: '1 ano' },
                    { m: 24 as const, label: '2 anos' },
                    { m: 0 as const, label: 'Personalizado' },
                  ].map((opt) => (
                    <button
                      key={opt.m}
                      type="button"
                      onClick={() => setMonthlyMonths(opt.m)}
                      className={`px-2.5 py-1 rounded-md text-xs font-semibold transition ${
                        monthlyMonths === opt.m
                          ? 'bg-indigo-600 text-white shadow-xs'
                          : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>

                {monthlyMonths === 0 && (
                  <div className="flex items-center gap-1.5">
                    <input
                      type="date"
                      value={monthlyDateFrom}
                      onChange={(e) => setMonthlyDateFrom(e.target.value)}
                      className="h-8 px-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px]"
                    />
                    <span className="text-xs font-semibold text-slate-500">até</span>
                    <input
                      type="date"
                      value={monthlyDateTo}
                      onChange={(e) => setMonthlyDateTo(e.target.value)}
                      className="h-8 px-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px]"
                    />
                  </div>
                )}

                <select
                  value={monthlyPayFilter}
                  onChange={(e) => setMonthlyPayFilter(e.target.value as any)}
                  className="h-8 px-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-medium text-slate-700 dark:text-slate-200"
                >
                  <option value="ALL">Status: Todos</option>
                  <option value="PAGO">Somente Pagos</option>
                  <option value="NAO_PAGO">Não Pagos (Aberto + Vencido + Parcial)</option>
                  <option value="VENCIDO">Somente Vencidos</option>
                  <option value="ABERTO">Somente A Vencer</option>
                  <option value="PARCIAL">Somente Parciais</option>
                </select>

                {(selectedSuppliers.length > 0 || focusedSupplier) && (
                  <button
                    type="button"
                    onClick={() => setMonthlyScopeAllBranch((v) => !v)}
                    className={`h-8 px-2.5 rounded-lg border text-xs font-semibold transition ${
                      monthlyScopeAllBranch
                        ? 'bg-amber-50 dark:bg-amber-950/30 border-amber-300 text-amber-800 dark:text-amber-300'
                        : 'bg-indigo-50 dark:bg-indigo-950/30 border-indigo-200 text-indigo-800 dark:text-indigo-200'
                    }`}
                    title="Alternar entre o(s) fornecedor(es) selecionado(s) e todos os fornecedores da filial"
                  >
                    {monthlyScopeAllBranch
                      ? 'Escopo: Toda a Filial (ver selecionados)'
                      : selectedSuppliers.length > 0
                      ? `Escopo: ${selectedSuppliers.length} fornec. (ver toda filial)`
                      : `Escopo: ${focusedSupplier?.nom_fornecedor} (ver toda filial)`}
                  </button>
                )}
              </div>

              <div className="flex items-center gap-2">
                <div className="inline-flex items-center rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 p-0.5">
                  {[
                    { id: 'MONTHS' as const, label: 'Por Mês' },
                    { id: 'SUPPLIERS' as const, label: 'Por Fornecedor' },
                    { id: 'NFS' as const, label: 'Notas Fiscais' },
                  ].map((sv) => (
                    <button
                      key={sv.id}
                      type="button"
                      onClick={() => setMonthlySubView(sv.id)}
                      className={`px-2.5 py-1 rounded-md text-xs font-semibold transition ${
                        monthlySubView === sv.id
                          ? 'bg-slate-800 dark:bg-slate-200 text-white dark:text-slate-900'
                          : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                      }`}
                    >
                      {sv.label}
                    </button>
                  ))}
                </div>

                <button
                  type="button"
                  onClick={loadMonthlyHistory}
                  disabled={loadingMonthly}
                  className="h-8 px-3 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white text-xs font-bold inline-flex items-center gap-1.5 transition"
                >
                  {loadingMonthly ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
                  Atualizar
                </button>
              </div>
            </div>

            <div className="flex-1 overflow-auto p-3.5 space-y-3.5">
              {monthlyError && (
                <div className="p-3 rounded-lg bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-800 text-[13px] text-rose-800 dark:text-rose-200 flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 shrink-0 text-rose-600" />
                  <span>{monthlyError}</span>
                </div>
              )}

              {loadingMonthly ? (
                <div className="h-64 flex flex-col items-center justify-center gap-2.5 text-slate-500">
                  <Loader2 className="w-7 h-7 animate-spin text-indigo-600" />
                  <p className="text-sm font-medium">Consultando notas de acerto e Contas a Pagar no Horus...</p>
                </div>
              ) : !monthlyData ? (
                <div className="h-64 flex flex-col items-center justify-center text-slate-500">
                  <BarChart3 className="w-9 h-9 text-slate-300 mb-2" />
                  <p className="text-sm font-semibold">Clique em &ldquo;Atualizar&rdquo; para carregar os acertos mensais.</p>
                </div>
              ) : (
                <>
                  {/* 4 KPIs de Média & Quitação */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                    <div className="p-3.5 rounded-xl border border-indigo-200/90 dark:border-indigo-900/60 bg-indigo-50/50 dark:bg-indigo-950/25">
                      <p className="text-xs font-bold text-indigo-700 dark:text-indigo-300">
                        Média Mensal ({monthlyData.period.months_count} meses)
                      </p>
                      <p className="text-xl font-mono font-bold text-slate-900 dark:text-white mt-1">
                        {fmtCurrency(monthlyData.kpis.media_mensal_periodo)}
                      </p>
                      <p className="text-xs text-slate-600 dark:text-slate-300 mt-1">
                        Meses c/ acerto ({monthlyData.period.meses_com_acerto}/{monthlyData.period.months_count}):{' '}
                        <strong className="font-mono">{fmtCurrency(monthlyData.kpis.media_mensal_com_acerto)}</strong>
                      </p>
                    </div>

                    <div className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
                      <p className="text-xs font-bold text-slate-500">
                        Total Acertado ({fmtDateBR(monthlyData.period.date_from)} a {fmtDateBR(monthlyData.period.date_to)})
                      </p>
                      <p className="text-xl font-mono font-bold text-slate-900 dark:text-white mt-1">
                        {fmtCurrency(monthlyData.kpis.total_acertado)}
                      </p>
                      <p className="text-xs text-slate-600 dark:text-slate-300 mt-1 font-mono">
                        {fmtInt(monthlyData.kpis.total_nfs)} NFs • {fmtInt(monthlyData.kpis.total_exemplares)} ex. •{' '}
                        {fmtInt(monthlyData.kpis.total_fornecedores)} forn.
                      </p>
                    </div>

                    <div className="p-3.5 rounded-xl border border-emerald-200/90 dark:border-emerald-900/60 bg-emerald-50/45 dark:bg-emerald-950/20">
                      <div className="flex items-center justify-between gap-2">
                        <p className="text-xs font-bold text-emerald-700 dark:text-emerald-300">Total Pago (Quitado)</p>
                        <span className="px-2 py-0.5 rounded-full bg-emerald-100 dark:bg-emerald-900/60 text-emerald-800 dark:text-emerald-200 text-xs font-mono font-bold">
                          {monthlyData.kpis.pct_pago.toFixed(1)}%
                        </span>
                      </div>
                      <p className="text-xl font-mono font-bold text-emerald-700 dark:text-emerald-300 mt-1">
                        {fmtCurrency(monthlyData.kpis.total_pago)}
                      </p>
                      <div className="w-full h-1.5 rounded-full bg-emerald-200/70 dark:bg-emerald-950 mt-2 overflow-hidden">
                        <div
                          className="h-full rounded-full bg-emerald-600"
                          style={{ width: `${Math.min(100, Math.max(0, monthlyData.kpis.pct_pago))}%` }}
                        />
                      </div>
                    </div>

                    <div className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
                      <p className="text-xs font-bold text-slate-500">Em Aberto no Contas a Pagar</p>
                      <p className="text-xl font-mono font-bold text-slate-900 dark:text-white mt-1">
                        {fmtCurrency(monthlyData.kpis.total_aberto)}
                      </p>
                      <div className="flex flex-wrap items-center gap-2 mt-1 text-xs font-mono">
                        <span className="text-rose-600 dark:text-rose-400 font-semibold">
                          Vencido: {fmtCurrency(monthlyData.kpis.total_vencido)}
                        </span>
                        <span className="text-amber-600 dark:text-amber-400 font-semibold">
                          A vencer: {fmtCurrency(monthlyData.kpis.total_a_vencer)}
                        </span>
                      </div>
                    </div>
                  </div>

                  {/* Gráfico de Barras Empilhadas por Mês com Linha Tracejada da Média */}
                  {monthlyData.monthly.length > 0 && (() => {
                    const maxVal = Math.max(
                      1,
                      monthlyData.kpis.media_mensal_periodo,
                      ...monthlyData.monthly.map((m) => m.valor_total)
                    );
                    const avgLinePct = Math.min(96, Math.max(4, (monthlyData.kpis.media_mensal_periodo / maxVal) * 100));
                    return (
                      <div className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
                        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                          <div>
                            <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                              Evolução Mensal de Acertos vs. Média do Período
                            </h3>
                            <p className="text-xs text-slate-500">
                              Clique em qualquer mês para filtrar as Notas Fiscais daquele período.
                            </p>
                          </div>
                          <div className="flex flex-wrap items-center gap-3 text-xs font-semibold text-slate-600 dark:text-slate-300">
                            <span className="inline-flex items-center gap-1.5">
                              <span className="w-2.5 h-2.5 rounded-xs bg-emerald-500" /> Pago
                            </span>
                            <span className="inline-flex items-center gap-1.5">
                              <span className="w-2.5 h-2.5 rounded-xs bg-amber-400" /> A Vencer
                            </span>
                            <span className="inline-flex items-center gap-1.5">
                              <span className="w-2.5 h-2.5 rounded-xs bg-rose-500" /> Vencido
                            </span>
                            <span className="inline-flex items-center gap-1.5 text-indigo-700 dark:text-indigo-300">
                              <span className="w-4 border-t-2 border-dashed border-indigo-600" /> Média:{' '}
                              {fmtCurrency(monthlyData.kpis.media_mensal_periodo)}
                            </span>
                          </div>
                        </div>

                        <div className="overflow-x-auto pb-1">
                          <div className="relative min-w-[540px] h-44 pt-5 px-2 flex items-end gap-2 border-b border-slate-200 dark:border-slate-800">
                            {/* Linha tracejada da Média Mensal */}
                            {monthlyData.kpis.media_mensal_periodo > 0 && (
                              <div
                                className="pointer-events-none absolute left-0 right-0 border-t-2 border-dashed border-indigo-500/80 z-10 flex justify-end"
                                style={{ bottom: `${avgLinePct}%` }}
                              >
                                <span className="-mt-5 px-1.5 py-0.5 rounded bg-indigo-600 text-white text-xs font-mono font-bold shadow-xs">
                                  Média {fmtCurrency(monthlyData.kpis.media_mensal_periodo)}
                                </span>
                              </div>
                            )}

                            {monthlyData.monthly.map((m) => {
                              const totalPct = m.valor_total > 0 ? Math.max(4, (m.valor_total / maxVal) * 100) : 0;
                              const finBase = Math.max(0.01, m.valor_pago + m.valor_a_vencer + m.valor_vencido + m.valor_sem_titulo);
                              const pagoShare = (m.valor_pago / finBase) * 100;
                              const aVencerShare = (m.valor_a_vencer / finBase) * 100;
                              const vencidoShare = (m.valor_vencido / finBase) * 100;
                              const semTitShare = Math.max(0, 100 - pagoShare - aVencerShare - vencidoShare);
                              const isSelectedMonth = monthlyDrillMonth === m.month_key;
                              return (
                                <button
                                  key={m.month_key}
                                  type="button"
                                  onClick={() => {
                                    setMonthlyDrillMonth((cur) => (cur === m.month_key ? null : m.month_key));
                                    setMonthlySubView('NFS');
                                  }}
                                  title={`${m.month_label}\nTotal: ${fmtCurrency(m.valor_total)} (${m.qtd_nfs} NFs)\nPago: ${fmtCurrency(m.valor_pago)}\nA Vencer: ${fmtCurrency(m.valor_a_vencer)}\nVencido: ${fmtCurrency(m.valor_vencido)}`}
                                  className={`flex-1 min-w-[44px] h-full flex flex-col justify-end items-center group rounded-t-lg transition px-0.5 ${
                                    isSelectedMonth ? 'bg-indigo-50 dark:bg-indigo-950/40 ring-1 ring-indigo-400' : 'hover:bg-slate-50 dark:hover:bg-slate-800/40'
                                  }`}
                                >
                                  <span className="text-xs font-mono font-semibold text-slate-600 dark:text-slate-300 mb-1 truncate max-w-full">
                                    {m.valor_total > 0
                                      ? m.valor_total >= 1000
                                        ? `${(m.valor_total / 1000).toFixed(1)}k`
                                        : fmtInt(m.valor_total)
                                      : '—'}
                                  </span>
                                  <div
                                    className="w-full max-w-[42px] rounded-t-md overflow-hidden flex flex-col-reverse bg-slate-100 dark:bg-slate-800 transition-all"
                                    style={{ height: `${totalPct}%` }}
                                  >
                                    {pagoShare > 0 && (
                                      <div className="w-full bg-emerald-500" style={{ height: `${pagoShare}%` }} />
                                    )}
                                    {aVencerShare > 0 && (
                                      <div className="w-full bg-amber-400" style={{ height: `${aVencerShare}%` }} />
                                    )}
                                    {vencidoShare > 0 && (
                                      <div className="w-full bg-rose-500" style={{ height: `${vencidoShare}%` }} />
                                    )}
                                    {semTitShare > 0 && m.valor_sem_titulo > 0 && (
                                      <div className="w-full bg-slate-400" style={{ height: `${semTitShare}%` }} />
                                    )}
                                  </div>
                                </button>
                              );
                            })}
                          </div>
                          <div className="min-w-[540px] px-2 pt-1.5 flex items-center gap-2">
                            {monthlyData.monthly.map((m) => (
                              <div
                                key={m.month_key}
                                className={`flex-1 min-w-[44px] text-center text-xs font-semibold truncate ${
                                  monthlyDrillMonth === m.month_key
                                    ? 'text-indigo-700 dark:text-indigo-300 font-bold'
                                    : 'text-slate-600 dark:text-slate-400'
                                }`}
                              >
                                {m.month_label}
                              </div>
                            ))}
                          </div>
                        </div>
                      </div>
                    );
                  })()}

                  {/* Chips de Drill-down ativos */}
                  {(monthlyDrillMonth || monthlyDrillSupplier) && (
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="font-bold text-slate-500">Filtros ativos nas NFs:</span>
                      {monthlyDrillMonth && (
                        <button
                          type="button"
                          onClick={() => setMonthlyDrillMonth(null)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-indigo-100 dark:bg-indigo-950/60 text-indigo-800 dark:text-indigo-200 font-semibold"
                        >
                          Mês: {monthlyData.monthly.find((m) => m.month_key === monthlyDrillMonth)?.month_label || monthlyDrillMonth}
                          <X className="w-3 h-3" />
                        </button>
                      )}
                      {monthlyDrillSupplier && (
                        <button
                          type="button"
                          onClick={() => setMonthlyDrillSupplier(null)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-indigo-100 dark:bg-indigo-950/60 text-indigo-800 dark:text-indigo-200 font-semibold"
                        >
                          Fornecedor: {monthlyDrillSupplier.name}
                          <X className="w-3 h-3" />
                        </button>
                      )}
                    </div>
                  )}

                  {/* SUB-VISÃO 1: RESUMO POR MÊS */}
                  {monthlySubView === 'MONTHS' && (
                    <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
                      <table className="w-full text-left border-collapse text-[13px]">
                        <thead className="bg-slate-100 dark:bg-slate-800 border-b border-slate-300 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200">
                          <tr>
                            <th className="py-2 px-3 border-r border-slate-200 dark:border-slate-700">Mês</th>
                            <th className="py-2 px-2.5 text-right border-r border-slate-200 dark:border-slate-700">NFs</th>
                            <th className="py-2 px-2.5 text-right border-r border-slate-200 dark:border-slate-700">Fornec.</th>
                            <th className="py-2 px-2.5 text-right border-r border-slate-200 dark:border-slate-700">Exemplares</th>
                            <th className="py-2 px-3 text-right border-r border-slate-200 dark:border-slate-700 bg-indigo-50/70 dark:bg-indigo-950/40 text-indigo-900 dark:text-indigo-200">
                              Valor Acertado
                            </th>
                            <th className="py-2 px-2.5 text-right border-r border-slate-200 dark:border-slate-700">vs. Média</th>
                            <th className="py-2 px-3 text-right border-r border-slate-200 dark:border-slate-700">Pago</th>
                            <th className="py-2 px-3 text-right border-r border-slate-200 dark:border-slate-700">A Vencer</th>
                            <th className="py-2 px-3 text-right border-r border-slate-200 dark:border-slate-700">Vencido</th>
                            <th className="py-2 px-2.5 text-right border-r border-slate-200 dark:border-slate-700">% Pago</th>
                            <th className="py-2 px-3 text-center">Situação</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-200/80 dark:divide-slate-800">
                          {[...monthlyData.monthly].reverse().map((m) => (
                            <tr
                              key={m.month_key}
                              onClick={() => {
                                setMonthlyDrillMonth(m.month_key);
                                setMonthlySubView('NFS');
                              }}
                              className="cursor-pointer hover:bg-indigo-50/40 dark:hover:bg-indigo-950/20 transition"
                            >
                              <td className="py-2 px-3 font-semibold text-slate-900 dark:text-white border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                {m.month_label}
                              </td>
                              <td className="py-2 px-2.5 text-right font-mono border-r border-slate-100 dark:border-slate-800">
                                {fmtInt(m.qtd_nfs)}
                              </td>
                              <td className="py-2 px-2.5 text-right font-mono border-r border-slate-100 dark:border-slate-800">
                                {fmtInt(m.qtd_fornecedores)}
                              </td>
                              <td className="py-2 px-2.5 text-right font-mono border-r border-slate-100 dark:border-slate-800">
                                {fmtInt(m.total_exemplares)}
                              </td>
                              <td className="py-2 px-3 text-right font-mono font-bold text-slate-900 dark:text-white bg-indigo-50/40 dark:bg-indigo-950/20 border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                {fmtCurrency(m.valor_total)}
                              </td>
                              <td className="py-2 px-2.5 text-right font-mono text-xs border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                {m.valor_total > 0 ? (
                                  <span
                                    className={
                                      m.vs_media_pct >= 0
                                        ? 'text-indigo-700 dark:text-indigo-300 font-semibold'
                                        : 'text-slate-500'
                                    }
                                  >
                                    {m.vs_media_pct >= 0 ? `+${m.vs_media_pct.toFixed(1)}%` : `${m.vs_media_pct.toFixed(1)}%`}
                                  </span>
                                ) : (
                                  <span className="text-slate-400">—</span>
                                )}
                              </td>
                              <td className="py-2 px-3 text-right font-mono text-emerald-700 dark:text-emerald-400 font-semibold border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                {fmtCurrency(m.valor_pago)}
                              </td>
                              <td className="py-2 px-3 text-right font-mono text-amber-700 dark:text-amber-400 border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                {fmtCurrency(m.valor_a_vencer)}
                              </td>
                              <td className="py-2 px-3 text-right font-mono text-rose-700 dark:text-rose-400 font-semibold border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                {fmtCurrency(m.valor_vencido)}
                              </td>
                              <td className="py-2 px-2.5 text-right font-mono text-xs border-r border-slate-100 dark:border-slate-800">
                                {m.qtd_nfs > 0 ? `${m.pct_pago.toFixed(0)}%` : '—'}
                              </td>
                              <td className="py-2 px-3 text-center whitespace-nowrap">
                                <span
                                  className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                                    m.payment_status === 'PAGO'
                                      ? 'bg-emerald-100 text-emerald-800'
                                      : m.payment_status === 'PARCIAL'
                                      ? 'bg-indigo-100 text-indigo-800'
                                      : m.payment_status === 'VENCIDO'
                                      ? 'bg-rose-100 text-rose-800'
                                      : m.payment_status === 'ABERTO'
                                      ? 'bg-amber-100 text-amber-800'
                                      : 'bg-slate-100 text-slate-500'
                                  }`}
                                >
                                  {m.payment_label}
                                </span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                        <tfoot className="bg-slate-50 dark:bg-slate-800/70 border-t-2 border-slate-300 dark:border-slate-700 font-mono text-xs font-bold">
                          <tr>
                            <td className="py-2 px-3 font-sans text-indigo-800 dark:text-indigo-200">
                              MÉDIA MENSAL ({monthlyData.period.months_count}m)
                            </td>
                            <td className="py-2 px-2.5 text-right">
                              {(monthlyData.kpis.total_nfs / Math.max(1, monthlyData.period.months_count)).toFixed(1)}
                            </td>
                            <td className="py-2 px-2.5 text-right">—</td>
                            <td className="py-2 px-2.5 text-right">{fmtInt(monthlyData.kpis.media_exemplares_mes)}</td>
                            <td className="py-2 px-3 text-right text-indigo-800 dark:text-indigo-200 whitespace-nowrap">
                              {fmtCurrency(monthlyData.kpis.media_mensal_periodo)}
                            </td>
                            <td className="py-2 px-2.5 text-right">—</td>
                            <td className="py-2 px-3 text-right text-emerald-700 dark:text-emerald-400 whitespace-nowrap">
                              {fmtCurrency(monthlyData.kpis.total_pago / Math.max(1, monthlyData.period.months_count))}
                            </td>
                            <td className="py-2 px-3 text-right text-amber-700 dark:text-amber-400 whitespace-nowrap">
                              {fmtCurrency(monthlyData.kpis.total_a_vencer / Math.max(1, monthlyData.period.months_count))}
                            </td>
                            <td className="py-2 px-3 text-right text-rose-700 dark:text-rose-400 whitespace-nowrap">
                              {fmtCurrency(monthlyData.kpis.total_vencido / Math.max(1, monthlyData.period.months_count))}
                            </td>
                            <td className="py-2 px-2.5 text-right">{monthlyData.kpis.pct_pago.toFixed(0)}%</td>
                            <td className="py-2 px-3 text-center font-sans text-slate-500">Média/mês</td>
                          </tr>
                        </tfoot>
                      </table>
                    </div>
                  )}

                  {/* SUB-VISÃO 2: RESUMO POR FORNECEDOR */}
                  {monthlySubView === 'SUPPLIERS' && (
                    <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
                      {monthlyData.by_supplier.length === 0 ? (
                        <div className="p-8 text-center text-sm text-slate-500">
                          Nenhum acerto encontrado para os filtros informados.
                        </div>
                      ) : (
                        <table className="w-full text-left border-collapse text-[13px]">
                          <thead className="bg-slate-100 dark:bg-slate-800 border-b border-slate-300 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200">
                            <tr>
                              <th className="py-2 px-2.5 border-r border-slate-200 dark:border-slate-700">Cód.</th>
                              <th className="py-2 px-3 min-w-[220px] border-r border-slate-200 dark:border-slate-700">Fornecedor</th>
                              <th className="py-2 px-2.5 text-right border-r border-slate-200 dark:border-slate-700">NFs</th>
                              <th className="py-2 px-2.5 text-right border-r border-slate-200 dark:border-slate-700">Meses</th>
                              <th className="py-2 px-2.5 text-right border-r border-slate-200 dark:border-slate-700">Ex.</th>
                              <th className="py-2 px-3 text-right border-r border-slate-200 dark:border-slate-700">Total Período</th>
                              <th className="py-2 px-3 text-right border-r border-slate-200 dark:border-slate-700 bg-indigo-50/70 dark:bg-indigo-950/40 text-indigo-900 dark:text-indigo-200">
                                Média/Mês
                              </th>
                              <th className="py-2 px-3 text-right border-r border-slate-200 dark:border-slate-700">Pago</th>
                              <th className="py-2 px-3 text-right border-r border-slate-200 dark:border-slate-700">Aberto</th>
                              <th className="py-2 px-3 text-right border-r border-slate-200 dark:border-slate-700">Vencido</th>
                              <th className="py-2 px-2.5 border-r border-slate-200 dark:border-slate-700">Últ. NF</th>
                              <th className="py-2 px-3 text-center">Situação</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-200/80 dark:divide-slate-800">
                            {monthlyData.by_supplier.map((s) => (
                              <tr
                                key={`${s.cod_empresa}-${s.cod_filial}-${s.cod_fornecedor}`}
                                onClick={() => {
                                  setMonthlyDrillSupplier({ cod: s.cod_fornecedor, name: s.nom_fornecedor });
                                  setMonthlySubView('NFS');
                                }}
                                className="cursor-pointer hover:bg-indigo-50/40 dark:hover:bg-indigo-950/20 transition"
                              >
                                <td className="py-2 px-2.5 font-mono text-slate-600 border-r border-slate-100 dark:border-slate-800">
                                  {s.cod_fornecedor}
                                </td>
                                <td className="py-2 px-3 font-semibold text-slate-900 dark:text-white border-r border-slate-100 dark:border-slate-800">
                                  {s.nom_fornecedor}
                                </td>
                                <td className="py-2 px-2.5 text-right font-mono border-r border-slate-100 dark:border-slate-800">
                                  {fmtInt(s.qtd_nfs)}
                                </td>
                                <td className="py-2 px-2.5 text-right font-mono border-r border-slate-100 dark:border-slate-800">
                                  {s.meses_ativos}/{monthlyData.period.months_count}
                                </td>
                                <td className="py-2 px-2.5 text-right font-mono border-r border-slate-100 dark:border-slate-800">
                                  {fmtInt(s.total_exemplares)}
                                </td>
                                <td className="py-2 px-3 text-right font-mono font-bold border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {fmtCurrency(s.valor_total)}
                                </td>
                                <td className="py-2 px-3 text-right font-mono font-bold text-indigo-800 dark:text-indigo-200 bg-indigo-50/40 dark:bg-indigo-950/20 border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {fmtCurrency(s.media_mensal_periodo)}
                                </td>
                                <td className="py-2 px-3 text-right font-mono text-emerald-700 dark:text-emerald-400 border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {fmtCurrency(s.valor_pago)}
                                </td>
                                <td className="py-2 px-3 text-right font-mono text-amber-700 dark:text-amber-400 border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {fmtCurrency(s.valor_aberto)}
                                </td>
                                <td className="py-2 px-3 text-right font-mono text-rose-700 dark:text-rose-400 font-semibold border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {fmtCurrency(s.valor_vencido)}
                                </td>
                                <td className="py-2 px-2.5 font-mono text-xs border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {fmtDateBR(s.ultima_nf_data)}
                                </td>
                                <td className="py-2 px-3 text-center whitespace-nowrap">
                                  <span
                                    className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                                      s.payment_status === 'PAGO'
                                        ? 'bg-emerald-100 text-emerald-800'
                                        : s.payment_status === 'PARCIAL'
                                        ? 'bg-indigo-100 text-indigo-800'
                                        : s.payment_status === 'VENCIDO'
                                        ? 'bg-rose-100 text-rose-800'
                                        : s.payment_status === 'ABERTO'
                                        ? 'bg-amber-100 text-amber-800'
                                        : 'bg-slate-100 text-slate-500'
                                    }`}
                                  >
                                    {s.payment_label}
                                  </span>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      )}
                    </div>
                  )}

                  {/* SUB-VISÃO 3: NOTAS FISCAIS DE ACERTO (DETALHE + PARCELAS) */}
                  {monthlySubView === 'NFS' && (
                    <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
                      {visibleMonthlySettlements.length === 0 ? (
                        <div className="p-8 text-center text-sm text-slate-500">
                          Nenhuma nota fiscal de acerto encontrada neste filtro.
                        </div>
                      ) : (
                        <table className="w-full text-left border-collapse text-[13px]">
                          <thead className="bg-slate-100 dark:bg-slate-800 border-b border-slate-300 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200">
                            <tr>
                              <th className="py-2 px-2.5 border-r border-slate-200 dark:border-slate-700">Data</th>
                              <th className="py-2 px-2.5 border-r border-slate-200 dark:border-slate-700">Nº NF</th>
                              <th className="py-2 px-3 min-w-[200px] border-r border-slate-200 dark:border-slate-700">Fornecedor</th>
                              <th className="py-2 px-2 border-r border-slate-200 dark:border-slate-700">Ctr</th>
                              <th className="py-2 px-2 text-right border-r border-slate-200 dark:border-slate-700">Ex.</th>
                              <th className="py-2 px-3 text-right border-r border-slate-200 dark:border-slate-700">Valor NF</th>
                              <th className="py-2 px-2 text-center border-r border-slate-200 dark:border-slate-700">Parcelas</th>
                              <th className="py-2 px-3 text-right border-r border-slate-200 dark:border-slate-700">Pago</th>
                              <th className="py-2 px-3 text-right border-r border-slate-200 dark:border-slate-700">Em Aberto</th>
                              <th className="py-2 px-2.5 border-r border-slate-200 dark:border-slate-700">Venc. / Pagto</th>
                              <th className="py-2 px-3 text-center">Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-200/80 dark:divide-slate-800">
                            {visibleMonthlySettlements.map((nf) => (
                              <tr
                                key={`${nf.cod_empresa}-${nf.cod_filial}-${nf.cod_nf_entrada}`}
                                className="hover:bg-slate-50 dark:hover:bg-slate-800/40"
                              >
                                <td className="py-2 px-2.5 font-mono text-xs border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {fmtDateBR(nf.data_acerto)}
                                </td>
                                <td className="py-2 px-2.5 font-mono font-bold text-slate-800 dark:text-slate-100 border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {nf.nro_nf}
                                </td>
                                <td className="py-2 px-3 border-r border-slate-100 dark:border-slate-800">
                                  <span className="font-semibold text-slate-900 dark:text-white">
                                    {nf.cod_fornecedor} — {nf.nom_fornecedor}
                                  </span>
                                </td>
                                <td className="py-2 px-2 font-mono text-xs text-slate-600 border-r border-slate-100 dark:border-slate-800">
                                  {nf.cod_ctr > 0 ? `#${nf.cod_ctr}` : '—'}
                                </td>
                                <td className="py-2 px-2 text-right font-mono border-r border-slate-100 dark:border-slate-800">
                                  {fmtInt(nf.qtd_exemplares)}
                                </td>
                                <td className="py-2 px-3 text-right font-mono font-bold border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {fmtCurrency(nf.valor_nf)}
                                </td>
                                <td className="py-2 px-2 text-center font-mono text-xs border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {nf.qtd_titulos > 0 ? `${nf.qtd_pagos}/${nf.qtd_titulos}` : '—'}
                                </td>
                                <td className="py-2 px-3 text-right font-mono text-emerald-700 dark:text-emerald-400 border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {fmtCurrency(nf.valor_pago)}
                                </td>
                                <td className="py-2 px-3 text-right font-mono text-rose-700 dark:text-rose-400 font-semibold border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {fmtCurrency(nf.valor_aberto)}
                                </td>
                                <td className="py-2 px-2.5 font-mono text-xs text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800 whitespace-nowrap">
                                  {nf.payment_status === 'PAGO'
                                    ? `Pg ${fmtDateBR(nf.ultima_data_pagto)}`
                                    : nf.proximo_vencimento
                                    ? `Venc ${fmtDateBR(nf.proximo_vencimento)}`
                                    : '—'}
                                </td>
                                <td className="py-2 px-3 text-center whitespace-nowrap">
                                  <span
                                    className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                                      nf.payment_status === 'PAGO'
                                        ? 'bg-emerald-100 text-emerald-800'
                                        : nf.payment_status === 'PARCIAL'
                                        ? 'bg-indigo-100 text-indigo-800'
                                        : nf.payment_status === 'VENCIDO'
                                        ? 'bg-rose-100 text-rose-800'
                                        : nf.payment_status === 'ABERTO'
                                        ? 'bg-amber-100 text-amber-800'
                                        : 'bg-slate-100 text-slate-500'
                                    }`}
                                  >
                                    {nf.payment_label}
                                  </span>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      )}
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}

        {/* ── CONTEÚDO DA ABA 3: LEGENDA (FIEL AO PRINT DO HORUS, MODERNA) ── */}
        {activeTab === 'LEGENDA' && (
          <div className="flex-1 overflow-auto p-5">
            <div className="max-w-5xl grid grid-cols-1 md:grid-cols-2 gap-4">
              {glossary.map((g) => (
                <div
                  key={g.code}
                  className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/40"
                >
                  <div className="flex items-center gap-2.5">
                    <span className="px-2.5 py-0.5 rounded-md bg-indigo-600 text-white font-mono text-xs font-bold">
                      {g.code}
                    </span>
                    <span className="text-sm font-bold text-slate-900 dark:text-white">{g.label}</span>
                  </div>
                  <p className="text-[13px] text-slate-600 dark:text-slate-300 mt-1.5 leading-relaxed">
                    {g.description}
                  </p>
                  <p className="text-xs font-mono text-indigo-700 dark:text-indigo-300 mt-2 bg-white dark:bg-slate-900 px-2.5 py-1 rounded border border-slate-200 dark:border-slate-700">
                    {g.formula}
                  </p>
                </div>
              ))}
              <div className="p-3.5 rounded-xl border border-emerald-200 dark:border-emerald-800 bg-emerald-50/50 dark:bg-emerald-950/20 flex items-start gap-3">
                <span className="w-4 h-4 rounded-full bg-emerald-500 shrink-0 mt-1" />
                <div>
                  <p className="text-sm font-bold text-slate-900 dark:text-white">
                    Linha sinalizada com sugestão de acerto
                  </p>
                  <p className="text-[13px] text-slate-600 dark:text-slate-300 mt-1">
                    O círculo verde indica fornecedores ou itens que possuem <strong>SPA &gt; 0</strong>. O <strong>SDE</strong> considera o Saldo Disponível direto dos locais filtrados (sem descontar saldo reservado).
                  </p>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* ── CONTEÚDO DA ABA 3: CÁLCULO SPA (RAIO-X DO ITEM SELECIONADO) ─── */}
        {activeTab === 'CALCULO_SPA' && (
          <div className="flex-1 overflow-auto p-4 space-y-4">
            {!selectedCalcItem ? (
              <div className="h-full flex flex-col items-center justify-center text-slate-500 text-center p-8">
                <Calculator className="w-9 h-9 text-slate-300 mb-2" />
                <p className="text-sm font-semibold text-slate-700 dark:text-slate-200">
                  Selecione um item na aba &ldquo;Informações&rdquo; para ver o Cálculo SPA detalhado
                </p>
                <p className="text-[13px] mt-1">
                  Abra um fornecedor na aba Informações e clique em qualquer linha (ou no saldo SDE) para abrir o Raio-X aqui.
                </p>
              </div>
            ) : (
              <>
                {/* Tabela Conceito de Cálculo (igual ao topo do print 1 do Horus) */}
                <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-700">
                  <table className="w-full text-left border-collapse text-[13px]">
                    <thead>
                      <tr className="bg-slate-100 dark:bg-slate-800 text-xs font-bold text-slate-700 dark:text-slate-200 border-b border-slate-200 dark:border-slate-700">
                        <th className="py-2 px-3">Código</th>
                        <th className="py-2 px-3">Descrição Item</th>
                        <th className="py-2 px-3 text-right">SGC</th>
                        <th className="py-2 px-3 text-right">SCC</th>
                        <th className="py-2 px-3 text-right">SCE</th>
                        <th className="py-2 px-3 text-right">SDE</th>
                        <th className="py-2 px-3 text-right">SPAG</th>
                        <th className="py-2 px-3 text-right">SCF</th>
                        <th className="py-2 px-3 text-right bg-indigo-100/80 dark:bg-indigo-950/60 text-indigo-900 dark:text-indigo-200">
                          SPA
                        </th>
                        <th className="py-2 px-3 text-right">SEP</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr className="bg-indigo-50/50 dark:bg-indigo-950/20 font-semibold">
                        <td className="py-2.5 px-3 font-mono">{selectedCalcItem.cod_item}</td>
                        <td className="py-2.5 px-3">
                          {selectedCalcItem.nom_item}{' '}
                          {selectedCalcItem.nom_editora ? `— ${selectedCalcItem.nom_editora}` : ''}
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono">{fmtInt(selectedCalcItem.sgc)}</td>
                        <td className="py-2.5 px-3 text-right font-mono">{fmtInt(selectedCalcItem.scc_clientes)}</td>
                        <td className="py-2.5 px-3 text-right font-mono">{fmtInt(selectedCalcItem.sce_eventos)}</td>
                        <td className="py-2.5 px-3 text-right font-mono text-indigo-700 dark:text-indigo-300">
                          {fmtInt(selectedCalcItem.sde)}
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono">{fmtInt(selectedCalcItem.spag)}</td>
                        <td className="py-2.5 px-3 text-right font-mono">{fmtInt(selectedCalcItem.scf)}</td>
                        <td className="py-2.5 px-3 text-right font-mono font-bold text-indigo-900 dark:text-indigo-200 bg-indigo-100/60 dark:bg-indigo-950/40">
                          {fmtInt(selectedCalcItem.spa)}
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono">{fmtInt(selectedCalcItem.sep)}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                {/* Memória de Cálculo Passo a Passo + Estoque Multi-Filial */}
                <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
                  <div className="lg:col-span-5 p-4 rounded-xl bg-amber-50/50 dark:bg-slate-800/60 border border-amber-200/80 dark:border-slate-700 space-y-2.5 font-mono text-[13px]">
                    <p className="font-sans text-sm font-bold text-slate-900 dark:text-white">
                      Cálculo dos Campos (Memória)
                    </p>
                    <div className="border-t border-amber-200/70 dark:border-slate-700 pt-2">
                      <p className="font-bold">SGC = {fmtInt(selectedCalcItem.sgc)}</p>
                      <p className="text-xs text-slate-600 dark:text-slate-300 font-sans">
                        Somatório Geral de Consignação de Compra (independente de fornecedor/contrato)
                      </p>
                    </div>
                    <div className="border-t border-amber-200/70 dark:border-slate-700 pt-2">
                      <p className="font-bold">
                        SCC + SCE = {fmtInt(selectedCalcItem.scc_clientes)} + {fmtInt(selectedCalcItem.sce_eventos)} ={' '}
                        {fmtInt(selectedCalcItem.scc_total)}
                      </p>
                      <p className="text-xs text-slate-600 dark:text-slate-300 font-sans">
                        Consignação com Clientes + Eventos/Exposição
                      </p>
                    </div>
                    <div className="border-t border-amber-200/70 dark:border-slate-700 pt-2">
                      <p className="font-bold">SDE = {fmtInt(selectedCalcItem.sde)}</p>
                      <p className="text-xs text-slate-600 dark:text-slate-300 font-sans">
                        Saldo Disponível nos locais/filiais filtrados (sem descontar reservado)
                      </p>
                    </div>
                    <div className="border-t border-amber-200/70 dark:border-slate-700 pt-2">
                      <p className="font-bold">
                        SPAG = ({selectedCalcItem.sgc} − {selectedCalcItem.scc_total} − {selectedCalcItem.sde}) ={' '}
                        {selectedCalcItem.spag_raw} {selectedCalcItem.spag_raw < 0 ? '→ 0' : ''}
                      </p>
                    </div>
                    <div className="border-t border-amber-200/70 dark:border-slate-700 pt-2">
                      <p className="font-bold text-emerald-700 dark:text-emerald-400">
                        SPA = MIN(SPAG={selectedCalcItem.spag}, SCF={selectedCalcItem.scf}) = {selectedCalcItem.spa} un.
                      </p>
                      <p className="text-xs text-slate-600 dark:text-slate-300 font-sans">
                        Nunca negativo e nunca acima do saldo do contrato ({selectedCalcItem.scf} un.).
                      </p>
                    </div>
                  </div>

                  <div className="lg:col-span-7 space-y-3">
                    {loadingXray ? (
                      <div className="p-8 flex justify-center">
                        <Loader2 className="w-6 h-6 animate-spin text-indigo-600" />
                      </div>
                    ) : xrayData ? (
                      <>
                        <div className="rounded-xl border border-slate-200 dark:border-slate-700 overflow-hidden">
                          <div className="px-3 py-2 bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 flex items-center justify-between text-xs font-bold">
                            <span>Saldo por Filial e Local de Estoque</span>
                            <span className="font-mono text-slate-500">
                              SDE Filtrado: {fmtInt(xrayData.sde_selected)} • Total Geral: {fmtInt(xrayData.sde_all_branches)}
                            </span>
                          </div>
                          <table className="w-full text-left border-collapse text-[13px]">
                            <thead>
                              <tr className="bg-slate-50/70 dark:bg-slate-800/50 text-xs text-slate-500 border-b border-slate-200 dark:border-slate-700">
                                <th className="py-1.5 px-3">Filial</th>
                                <th className="py-1.5 px-3">Local</th>
                                <th className="py-1.5 px-3 text-right">Saldo</th>
                                <th className="py-1.5 px-3 text-center">No SDE?</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                              {xrayData.stock_locations.map((loc, i) => (
                                <tr key={i} className={loc.included_in_sde ? 'bg-emerald-50/30 dark:bg-emerald-950/15' : ''}>
                                  <td className="py-1.5 px-3 font-medium">{loc.branch_name}</td>
                                  <td className="py-1.5 px-3">
                                    {loc.cod_local} — {loc.nom_local} ({loc.tipo_label})
                                  </td>
                                  <td className="py-1.5 px-3 text-right font-mono font-bold">{fmtInt(loc.saldo)}</td>
                                  <td className="py-1.5 px-3 text-center">
                                    <span
                                      className={`px-2 py-0.5 rounded-full text-xs font-semibold ${
                                        loc.included_in_sde ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-100 text-slate-500'
                                      }`}
                                    >
                                      {loc.included_in_sde ? 'Sim' : 'Fora'}
                                    </span>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>

                        {xrayData.supplier_contracts.length > 0 && (
                          <div className="rounded-xl border border-slate-200 dark:border-slate-700 overflow-hidden">
                            <div className="px-3 py-2 bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-xs font-bold">
                              Contratos de Fornecedores Ativos ({xrayData.supplier_contracts.length})
                            </div>
                            <div className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                              {xrayData.supplier_contracts.map((c, i) => (
                                <div key={i} className="px-3 py-2 flex items-center justify-between">
                                  <span>
                                    <strong>#{c.cod_ctr}</strong> — {c.nom_parceiro} ({c.branch_name})
                                  </span>
                                  <span className="font-mono font-bold">SCF: {fmtInt(c.saldo)}</span>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </>
                    ) : null}
                  </div>
                </div>
              </>
            )}
          </div>
        )}

        {/* ── CONTEÚDO DA ABA 4: LOTES AUDITADOS ─────────────────────────── */}
        {activeTab === 'LOTES' && (
          <div className="flex-1 overflow-auto">
            {loadingBatches ? (
              <div className="p-10 flex justify-center">
                <Loader2 className="w-6 h-6 animate-spin text-indigo-600" />
              </div>
            ) : auditBatches.length === 0 ? (
              <div className="p-10 text-center text-sm text-slate-500">Nenhum lote de acerto gerado ainda.</div>
            ) : (
              <table className="w-full text-left border-collapse text-[13px]">
                <thead className="sticky top-0 bg-slate-100 dark:bg-slate-800 border-b border-slate-300 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200">
                  <tr>
                    <th className="py-2.5 px-3">Lote</th>
                    <th className="py-2.5 px-3">Data / Usuário</th>
                    <th className="py-2.5 px-3">Fornecedor / Escopo</th>
                    <th className="py-2.5 px-3 text-right">Itens</th>
                    <th className="py-2.5 px-3 text-right">Qtd.</th>
                    <th className="py-2.5 px-3 text-right">Valor</th>
                    <th className="py-2.5 px-3">Status</th>
                    <th className="py-2.5 px-3 text-right">Ações</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {auditBatches.map((b) => (
                    <tr key={b.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                      <td className="py-2.5 px-3 font-mono font-bold">#{b.id}</td>
                      <td className="py-2.5 px-3">
                        <p className="font-medium">{fmtDateTimeBR(b.created_at)}</p>
                        <p className="text-xs text-slate-500">{b.user_name || '—'}</p>
                      </td>
                      <td className="py-2.5 px-3">
                        <p className="font-semibold">{b.nom_fornecedor || '—'}</p>
                        {b.error_summary && <p className="text-xs text-amber-700">{b.error_summary}</p>}
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono">{fmtInt(b.total_items)}</td>
                      <td className="py-2.5 px-3 text-right font-mono font-bold text-emerald-700">{fmtInt(b.total_qty_spa)}</td>
                      <td className="py-2.5 px-3 text-right font-mono font-bold">{fmtCurrency(b.total_value_net)}</td>
                      <td className="py-2.5 px-3">
                        <span
                          className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                            b.status === 'ROLLED_BACK'
                              ? 'bg-slate-200 text-slate-700'
                              : b.status === 'COMPLETED'
                              ? 'bg-emerald-100 text-emerald-800'
                              : b.status === 'PARTIAL' || b.status === 'PARTIAL_ROLLBACK'
                              ? 'bg-amber-100 text-amber-800'
                              : 'bg-rose-100 text-rose-800'
                          }`}
                        >
                          {b.status === 'ROLLED_BACK'
                            ? 'Estornado'
                            : b.status === 'COMPLETED'
                            ? b.mode?.startsWith('HORUS_COMMIT_')
                              ? 'Gravado no Horus'
                              : 'Validado'
                            : b.status === 'PARTIAL'
                            ? 'Parcial'
                            : 'Bloqueado'}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          {b.can_rollback && (
                            <button
                              onClick={() => rollbackBatch(b)}
                              disabled={rollingBackBatchId === b.id}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 text-xs font-bold"
                            >
                              {rollingBackBatchId === b.id ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              ) : (
                                <RotateCcw className="w-3.5 h-3.5" />
                              )}
                              Estornar
                            </button>
                          )}
                          <button
                            onClick={() => downloadBatchExcel(b.id)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-indigo-50 hover:bg-indigo-100 text-indigo-700 text-xs font-bold"
                          >
                            <Download className="w-3.5 h-3.5" />
                            Excel
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {/* ── 3. BARRA INFERIOR FIXA ESTILO ACCESS MODERNO ────────────────── */}
        <div className="px-3.5 py-2 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/95 flex flex-col sm:flex-row sm:items-center justify-between gap-2 shrink-0">
          {/* Navegador de Registros + Resumo Compacto */}
          <div className="flex flex-wrap items-center gap-3">
            <div className="inline-flex items-center gap-1 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg px-1.5 py-1">
              <button
                type="button"
                disabled={totalVisibleRows === 0 || clampedRowIndex <= 0}
                onClick={() => setActiveRowIndex(0)}
                className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-30"
                title="Primeiro registro"
              >
                <ChevronsLeft className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                disabled={totalVisibleRows === 0 || clampedRowIndex <= 0}
                onClick={() => setActiveRowIndex(Math.max(0, clampedRowIndex - 1))}
                className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-30"
                title="Registro anterior"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
              </button>
              <span className="px-2 text-xs font-mono font-semibold text-slate-700 dark:text-slate-200">
                Registro {totalVisibleRows > 0 ? clampedRowIndex + 1 : 0} de {totalVisibleRows}
              </span>
              <button
                type="button"
                disabled={totalVisibleRows === 0 || clampedRowIndex >= totalVisibleRows - 1}
                onClick={() => setActiveRowIndex(Math.min(totalVisibleRows - 1, clampedRowIndex + 1))}
                className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-30"
                title="Próximo registro"
              >
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                disabled={totalVisibleRows === 0 || clampedRowIndex >= totalVisibleRows - 1}
                onClick={() => setActiveRowIndex(Math.max(0, totalVisibleRows - 1))}
                className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-30"
                title="Último registro"
              >
                <ChevronsRight className="w-3.5 h-3.5" />
              </button>
            </div>

            {surveySummary && (
              <div className="flex flex-wrap items-center gap-3 text-xs font-mono text-slate-600 dark:text-slate-300">
                {infoViewMode === 'ITEMS' ? (
                  <>
                    <span>
                      SCF: <strong>{fmtInt(detailTotals.totalScf)}</strong>
                    </span>
                    <span>
                      SPA: <strong className="text-indigo-700 dark:text-indigo-300">{fmtInt(detailTotals.totalSpa)}</strong>
                    </span>
                    <span>
                      Acertar: <strong className="text-emerald-700 dark:text-emerald-400">{fmtInt(detailTotals.totalQty)} un.</strong>
                    </span>
                    <span>
                      Total: <strong className="text-slate-900 dark:text-white">{fmtCurrency(detailTotals.totalNet)}</strong>
                    </span>
                  </>
                ) : (
                  <>
                    <span>
                      Fornec. c/ SPA: <strong>{fmtInt(surveySummary.suppliers_with_spa)}</strong>
                    </span>
                    <span>
                      SPA Geral: <strong className="text-indigo-700 dark:text-indigo-300">{fmtInt(surveySummary.total_spa)}</strong>
                    </span>
                    <span>
                      Estimado: <strong className="text-slate-900 dark:text-white">{fmtCurrency(surveySummary.total_value_spa)}</strong>
                    </span>
                  </>
                )}
              </div>
            )}
          </div>

          {/* Botões de Ação do Rodapé (Exportar | Gerar Acerto) */}
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleExportExcel}
              disabled={
                exportingExcel ||
                Boolean(massiveProgress?.active) ||
                (activeTab === 'MENSAL' ? !monthlyData : !surveySummary)
              }
              className="h-9 px-3.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-45 text-[13px] font-semibold text-slate-700 dark:text-slate-100 inline-flex items-center gap-1.5 transition"
            >
              {exportingExcel ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
              Exportar
            </button>

            <button
              type="button"
              onClick={handleOpenGenerateModal}
              disabled={!surveySummary || totalVisibleRows === 0 || Boolean(massiveProgress?.active)}
              className="h-9 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-45 text-white text-[13px] font-bold inline-flex items-center gap-1.5 shadow-xs transition"
            >
              <ShieldCheck className="w-4 h-4" />
              {infoViewMode === 'ITEMS'
                ? 'Gerar Acerto'
                : selectedSupplierKeys.size > 0
                ? `Gerar Acerto (${selectedSupplierKeys.size})`
                : 'Gerar Acerto Geral'}
            </button>
          </div>
        </div>
      </div>

      {/* ── MODAL DE SEGURANÇA ANTES DO LEVANTAMENTO MASSIVO ─────────────── */}
      {massiveConfirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/50 backdrop-blur-[1px]">
          <div className="w-full max-w-lg bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-2xl overflow-hidden">
            <div className="p-4 border-b border-slate-200 dark:border-slate-800 flex items-start justify-between gap-3">
              <div>
                <h3 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                  <ShieldCheck className="w-5 h-5 text-indigo-600" />
                  Confirmar Levantamento Massivo Seguro
                </h3>
                <p className="text-[13px] text-slate-500 mt-0.5">
                  Processamento progressivo em lotes pequenos para não travar o Horus ERP.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setMassiveConfirmOpen(false)}
                className="p-1 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-500"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-4 space-y-3 text-[13px]">
              <div className="grid grid-cols-2 gap-3">
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800">
                  <p className="text-xs font-bold text-slate-500">
                    {selectedSuppliers.length > 0 ? 'Fornecedores Selecionados' : 'Fornecedores Em Balanço'}
                  </p>
                  <p className="text-lg font-mono font-bold text-indigo-700 dark:text-indigo-300">
                    {fmtInt(targetMassiveSuppliers.length)}
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800">
                  <p className="text-xs font-bold text-slate-500">Lotes Seguros (4 por vez)</p>
                  <p className="text-lg font-mono font-bold text-slate-900 dark:text-white">
                    {Math.max(1, Math.ceil(targetMassiveSuppliers.length / 4))} lote(s)
                  </p>
                </div>
              </div>

              <div className="p-3 rounded-xl bg-indigo-50/70 dark:bg-indigo-950/30 border border-indigo-200/80 dark:border-indigo-900/60 text-xs text-slate-700 dark:text-slate-200 space-y-1">
                <p>
                  • Usa <strong>conexão isolada somente leitura</strong> (não interfere em pedidos nem outras telas).
                </p>
                <p>
                  • Os fornecedores aparecem <strong>ao vivo na planilha</strong> conforme cada lote termina.
                </p>
                <p>
                  • Você pode clicar em <strong>Parar Levantamento</strong> a qualquer momento preservando o que já carregou.
                </p>
              </div>

              <label className="flex items-start gap-2.5 p-3 rounded-xl border border-slate-200 dark:border-slate-700 cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/40 transition">
                <input
                  type="checkbox"
                  checked={massiveIncludeQv}
                  onChange={(e) => setMassiveIncludeQv(e.target.checked)}
                  className="w-4 h-4 rounded text-indigo-600 mt-0.5"
                />
                <div className="text-xs">
                  <p className="font-bold text-slate-800 dark:text-slate-100">
                    Calcular QV (vendas no período) durante o levantamento massivo
                  </p>
                  <p className="text-slate-500 mt-0.5">
                    Desmarcado = <strong>Modo Turbo (até 5× mais rápido)</strong>. O cálculo do <strong>SPA</strong> continua 100% exato, e ao abrir qualquer fornecedor o <strong>QV</strong> é calculado automaticamente.
                  </p>
                </div>
              </label>
            </div>

            <div className="p-3.5 bg-slate-50 dark:bg-slate-800/60 border-t border-slate-200 dark:border-slate-800 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setMassiveConfirmOpen(false)}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700 text-[13px] font-semibold"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={() => runChunkedMassiveSurvey(massiveIncludeQv)}
                className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold inline-flex items-center gap-2 shadow-xs transition"
              >
                <RefreshCw className="w-4 h-4" />
                Iniciar Levantamento Massivo
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL DE CONFIRMAÇÃO (VALIDAR PLANILHA OU GRAVAR NO HORUS) ────── */}
      {confirmModalPayload && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/50 backdrop-blur-[1px]">
          <div className="w-full max-w-lg bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-2xl overflow-hidden">
            <div className="p-4 border-b border-slate-200 dark:border-slate-800">
              <h3 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <ShieldCheck className="w-5 h-5 text-emerald-600" />
                {confirmModalPayload.title}
              </h3>
              <p className="text-[13px] text-slate-500 mt-0.5">{confirmModalPayload.subtitle}</p>
            </div>
            <div className="p-4 space-y-3 text-[13px]">
              <div className="grid grid-cols-2 gap-3">
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800">
                  <p className="text-xs font-bold text-slate-500">Total Exemplares</p>
                  <p className="text-lg font-mono font-bold text-emerald-600">
                    {fmtInt(confirmModalPayload.items.reduce((acc, it) => acc + it.qtd_acertar, 0))} un.
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800">
                  <p className="text-xs font-bold text-slate-500">Valor Líquido Estimado</p>
                  <p className="text-lg font-mono font-bold text-slate-900 dark:text-white">
                    {fmtCurrency(confirmModalPayload.items.reduce((acc, it) => acc + it.qtd_acertar * it.vlr_liquido, 0))}
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setExecutionMode('VALIDATE_ONLY')}
                  className={`p-3 rounded-xl border text-left transition ${
                    executionMode === 'VALIDATE_ONLY'
                      ? 'bg-indigo-50 dark:bg-indigo-950/40 border-indigo-500 ring-1 ring-indigo-500'
                      : 'border-slate-200 dark:border-slate-700'
                  }`}
                >
                  <p className="text-[13px] font-bold flex items-center gap-1.5">
                    <FileSpreadsheet className="w-4 h-4 text-indigo-600" />
                    Validar & Planilha
                  </p>
                  <p className="text-xs text-slate-500 mt-1">Revalida ao vivo e gera Excel sem gravar no ERP.</p>
                </button>
                <button
                  type="button"
                  onClick={() => setExecutionMode('COMMIT_HORUS')}
                  className={`p-3 rounded-xl border text-left transition ${
                    executionMode === 'COMMIT_HORUS'
                      ? 'bg-emerald-50 dark:bg-emerald-950/40 border-emerald-600 ring-1 ring-emerald-600'
                      : 'border-slate-200 dark:border-slate-700'
                  }`}
                >
                  <p className="text-[13px] font-bold flex items-center gap-1.5">
                    <Send className="w-4 h-4 text-emerald-600" />
                    Gravar no Horus
                  </p>
                  <p className="text-xs text-slate-500 mt-1">Grava conferência com UPDLOCK e estorno reversível.</p>
                </button>
              </div>

              <label className="flex items-start gap-2 cursor-pointer text-xs text-slate-700 dark:text-slate-300">
                <input
                  type="checkbox"
                  checked={autoCapToMax}
                  onChange={(e) => setAutoCapToMax(e.target.checked)}
                  className="w-4 h-4 rounded text-emerald-600 mt-0.5"
                />
                <span>
                  <strong>Proteção Anti-Negativação:</strong> ajustar automaticamente ao teto disponível no contrato caso o saldo tenha mudado.
                </span>
              </label>
            </div>
            <div className="p-3.5 bg-slate-50 dark:bg-slate-800/60 border-t border-slate-200 dark:border-slate-800 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmModalPayload(null)}
                disabled={submittingSettlement}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700 text-[13px] font-semibold"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={executeSettlement}
                disabled={submittingSettlement}
                className={`px-4 py-2 rounded-lg text-white text-[13px] font-bold inline-flex items-center gap-2 disabled:opacity-60 ${
                  executionMode === 'COMMIT_HORUS' ? 'bg-emerald-600 hover:bg-emerald-700' : 'bg-indigo-600 hover:bg-indigo-700'
                }`}
              >
                {submittingSettlement ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
                {submittingSettlement
                  ? 'Processando...'
                  : executionMode === 'COMMIT_HORUS'
                  ? 'Confirmar e Gravar no Horus'
                  : 'Confirmar e Validar Lote'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL DE RESULTADO DO LOTE ────────────────────────────────────── */}
      {batchResultModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/50 backdrop-blur-[1px]">
          <div className="w-full max-w-4xl max-h-[86vh] bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-2xl flex flex-col overflow-hidden">
            <div className="p-4 border-b border-slate-200 dark:border-slate-800 flex items-start justify-between gap-3">
              <div>
                <h3 className="text-base font-bold text-slate-900 dark:text-white">
                  Resultado do Lote #{batchResultModal.batch_id}
                </h3>
                <p className="text-[13px] text-slate-600 dark:text-slate-300 mt-0.5">{batchResultModal.message}</p>
              </div>
              <button
                onClick={() => setBatchResultModal(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-500"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-3.5 grid grid-cols-2 sm:grid-cols-4 gap-2.5 border-b border-slate-100 dark:border-slate-800">
              <div className="p-2.5 rounded-xl bg-emerald-50 dark:bg-emerald-950/30">
                <p className="text-xs font-bold text-emerald-700">Aprovados</p>
                <p className="text-lg font-mono font-bold text-emerald-800 dark:text-emerald-300">
                  {fmtInt(batchResultModal.summary.approved_count)}
                </p>
              </div>
              <div className="p-2.5 rounded-xl bg-amber-50 dark:bg-amber-950/30">
                <p className="text-xs font-bold text-amber-700">Ajustados</p>
                <p className="text-lg font-mono font-bold text-amber-800 dark:text-amber-300">
                  {fmtInt(batchResultModal.summary.adjusted_count)}
                </p>
              </div>
              <div className="p-2.5 rounded-xl bg-rose-50 dark:bg-rose-950/30">
                <p className="text-xs font-bold text-rose-700">Bloqueados</p>
                <p className="text-lg font-mono font-bold text-rose-800 dark:text-rose-300">
                  {fmtInt(batchResultModal.summary.blocked_count)}
                </p>
              </div>
              <div className="p-2.5 rounded-xl bg-slate-100 dark:bg-slate-800">
                <p className="text-xs font-bold text-slate-600 dark:text-slate-300">Valor Confirmado</p>
                <p className="text-base font-mono font-bold text-slate-900 dark:text-white">
                  {fmtCurrency(batchResultModal.summary.total_value_approved)}
                </p>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-3.5">
              <table className="w-full text-left border-collapse text-[13px] border border-slate-200 dark:border-slate-700">
                <thead className="bg-slate-50 dark:bg-slate-800 text-xs font-bold text-slate-600">
                  <tr>
                    <th className="py-2 px-2.5">Status</th>
                    <th className="py-2 px-2.5">Fornecedor / Ctr</th>
                    <th className="py-2 px-2.5">Item</th>
                    <th className="py-2 px-2.5 text-right">Qtd.</th>
                    <th className="py-2 px-2.5">Retorno</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {batchResultModal.results.map((r, i) => (
                    <tr key={i}>
                      <td className="py-2 px-2.5 whitespace-nowrap">
                        {r.status === 'VALIDATED' ? (
                          <span className="inline-flex items-center gap-1 text-xs font-bold text-emerald-700">
                            <CheckCircle2 className="w-3.5 h-3.5" /> OK
                          </span>
                        ) : r.status === 'ADJUSTED_TO_MAX' ? (
                          <span className="inline-flex items-center gap-1 text-xs font-bold text-amber-700">
                            <AlertTriangle className="w-3.5 h-3.5" /> Ajustado
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-xs font-bold text-rose-700">
                            <XCircle className="w-3.5 h-3.5" /> Bloqueado
                          </span>
                        )}
                      </td>
                      <td className="py-2 px-2.5">
                        <p className="font-semibold">{r.nom_fornecedor}</p>
                        <p className="text-xs font-mono text-slate-500">Ctr #{r.cod_ctr}</p>
                      </td>
                      <td className="py-2 px-2.5">
                        <p className="font-medium">{r.nom_item}</p>
                        <p className="text-xs font-mono text-slate-500">{r.isbn || `Cód. ${r.cod_item}`}</p>
                      </td>
                      <td className="py-2 px-2.5 text-right font-mono font-bold">
                        {fmtInt(r.qtd_confirmada)} / {fmtInt(r.qtd_solicitada)}
                      </td>
                      <td className="py-2 px-2.5 text-xs text-slate-600 dark:text-slate-300">{r.mensagem}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="p-3.5 bg-slate-50 dark:bg-slate-800/60 border-t border-slate-200 dark:border-slate-800 flex items-center justify-between">
              <button
                onClick={() => downloadBatchExcel(batchResultModal.batch_id)}
                className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold inline-flex items-center gap-2"
              >
                <Download className="w-4 h-4" />
                Baixar Planilha (.xlsx)
              </button>
              <button
                onClick={() => setBatchResultModal(null)}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700 text-[13px] font-semibold"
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
