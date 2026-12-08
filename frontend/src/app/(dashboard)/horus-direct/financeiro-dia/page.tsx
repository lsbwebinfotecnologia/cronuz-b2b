'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownCircle,
  ArrowUpCircle,
  Building2,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Columns2,
  Copy,
  FileSpreadsheet,
  History,
  Landmark,
  Layers,
  List,
  Loader2,
  Pencil,
  PieChart,
  RefreshCw,
  Scale,
  Search,
  ShieldCheck,
  Sparkles,
  Wallet,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import { getToken } from '@/lib/auth';
import { CurrencyInput } from '@/components/CurrencyInput';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

// ── Tipos ─────────────────────────────────────────────────────────────────────

interface BranchOption {
  id: number;
  nome: string;
  cnpj: string;
  cod_empresa: number;
  cod_filial: number;
  label: string;
  technical_label: string;
}

interface UserPermissions {
  can_view: boolean;
  can_settle: boolean;
  can_edit: boolean;
}

interface ContextResponse {
  company_id: number;
  today: string;
  is_master: boolean;
  sql_configured: boolean;
  horus_legacy_pagination: boolean;
  branches: BranchOption[];
  permissions?: UserPermissions;
  operator_name?: string;
}

interface BankAccountOption {
  cod_empresa: number;
  cod_filial: number;
  cod_banco: number;
  nome_banco: string;
  cod_agencia: number;
  nome_agencia: string;
  cod_contac: number;
  num_cc: string;
  nome_contac: string;
  nro_carteira: string;
}

interface PaymentFormOption {
  cod_forma: number;
  nom_forma: string;
  tipo_forma: string;
}

interface ExpenseGroupOption {
  cod_grup_desp: number;
  nom_grup_desp: string;
}

interface ExpenseOption {
  cod_despesa: number;
  cod_grup_desp: number;
  nom_despesa: string;
}

interface DepartmentOption {
  cod_departamento: number;
  nom_departamento: string;
}

interface CostCenterOption {
  cod_departamento: number;
  cod_centro_custo: number;
  nom_centro_custo: string;
}

interface OptionsResponse {
  bank_accounts: BankAccountOption[];
  payment_forms: PaymentFormOption[];
  expense_groups: ExpenseGroupOption[];
  expenses: ExpenseOption[];
  departments?: DepartmentOption[];
  cost_centers?: CostCenterOption[];
  warnings?: string[];
}

interface AuditChangeItem {
  field: string;
  label: string;
  from: any;
  to: any;
}

interface AuditEntry {
  id: number;
  action: 'EDIT' | 'SETTLE';
  tipo: 'PAGAR' | 'RECEBER';
  cod_empresa: number;
  cod_filial: number;
  nro_lancamento: number;
  cod_parcela: number;
  parceiro_nome: string;
  nro_documento: string;
  user_id: number | null;
  user_name: string;
  user_email: string;
  reason: string | null;
  changes: AuditChangeItem[];
  created_at: string | null;
  created_at_br: string;
}

interface ReceivableRow {
  id: string;
  tipo: 'RECEBER';
  branch_id: number;
  filial_nome: string;
  cod_empresa: number;
  cod_filial: number;
  nro_lancamento: number;
  cod_parcela: number;
  cod_pedido: number;
  cod_bordero: number;
  nro_documento: string;
  origem: string;
  forma_pagto: string;
  cod_forma: number;
  cod_banco: number;
  cod_agencia: number;
  cod_contac: number;
  nro_carteira: string;
  banco_nome: string;
  cod_parceiro: number;
  parceiro_nome: string;
  parceiro_documento: string;
  observacao: string;
  status: string;
  data_emissao: string | null;
  data_vencimento: string | null;
  data_pagamento: string | null;
  dias_atraso: number;
  is_overdue_carryover: boolean;
  valor_original: number;
  valor_liquido: number;
  valor_pago: number;
  saldo_aberto: number;
}

interface PayableRow {
  id: string;
  tipo: 'PAGAR';
  branch_id: number;
  filial_nome: string;
  cod_empresa: number;
  cod_filial: number;
  nro_lancamento: number;
  nro_documento: string;
  origem: string;
  is_projection: boolean;
  cod_parceiro: number;
  parceiro_nome: string;
  parceiro_documento: string;
  departamento: string;
  cod_departamento?: number;
  centro_custo: string;
  cod_centro_custo?: number;
  grupo_despesa: string;
  cod_grup_desp: number;
  despesa: string;
  cod_despesa: number;
  forma_pagto: string;
  cod_forma: number;
  cod_banco: number;
  cod_agencia: number;
  cod_contac: number;
  vlr_desp_cartorio: number;
  banco_nome: string;
  observacao: string;
  linha_digitavel: string;
  status: string;
  data_emissao: string | null;
  data_vencimento: string | null;
  data_pagamento: string | null;
  dias_atraso: number;
  is_overdue_carryover: boolean;
  valor_original: number;
  valor_liquido: number;
  valor_pago: number;
  saldo_aberto: number;
}

type FinancialRow = ReceivableRow | PayableRow;

/** Edição individual por lançamento diretamente no grid */
interface RowSettlementDraft {
  cod_banco: number;
  cod_agencia: number;
  cod_contac: number;
  cod_empresa_pagto: number;
  cod_filial_pagto: number;
  nro_carteira: string;
  cod_forma: number;
  data_pagamento: string;
  valor_pago: number;
  desp_cartorio: number;
  obs_append: string;
}

interface PaymentMethodBreakdown {
  forma_pagto: string;
  receber_total: number;
  receber_aberto: number;
  receber_pago: number;
  receber_qtd: number;
  pagar_total: number;
  pagar_aberto: number;
  pagar_pago: number;
  pagar_qtd: number;
  saldo_liquido: number;
}

interface BranchBreakdown {
  filial_nome: string;
  receber_total: number;
  receber_aberto: number;
  receber_pago: number;
  receber_qtd: number;
  pagar_total: number;
  pagar_aberto: number;
  pagar_pago: number;
  pagar_qtd: number;
  saldo_liquido: number;
  saldo_pendente: number;
}

interface ExpenseGroupBreakdown {
  grupo_despesa: string;
  total: number;
  aberto: number;
  pago: number;
  qtd: number;
}

interface OverviewResponse {
  date_from: string;
  date_to: string;
  today: string;
  date_basis: 'VENCIMENTO' | 'CAIXA' | 'PAGAMENTO';
  status: 'TODOS' | 'ABERTO' | 'PAGO';
  include_projections: boolean;
  include_overdue: boolean;
  receivables: ReceivableRow[];
  payables: PayableRow[];
  summary: {
    receber: {
      total_previsto: number;
      a_receber_aberto: number;
      ja_recebido: number;
      qtd_total: number;
      qtd_aberto: number;
      qtd_pago: number;
      qtd_vencido: number;
    };
    pagar: {
      total_previsto: number;
      a_pagar_aberto: number;
      ja_pago: number;
      total_projecoes: number;
      qtd_total: number;
      qtd_aberto: number;
      qtd_pago: number;
      qtd_vencido: number;
    };
    saldo: {
      previsto_total: number;
      pendente_aberto: number;
      realizado_liquidado: number;
    };
    atrasados_anteriores: {
      receber_qtd: number;
      receber_valor: number;
      pagar_qtd: number;
      pagar_valor: number;
    };
  };
  by_payment_method: PaymentMethodBreakdown[];
  by_branch: BranchBreakdown[];
  by_expense_group: ExpenseGroupBreakdown[];
  meta: {
    elapsed_ms: number;
    pagination_mode: string;
    limit_per_side: number;
    truncated_receber: boolean;
    truncated_pagar: boolean;
    branches_count: number;
  };
}

type ViewMode = 'split' | 'payables' | 'receivables' | 'unified' | 'summary' | 'audit';
type SortField = 'vencimento' | 'documento' | 'lancamento' | 'valor';
type FooterTab = 'pagamento' | 'observacoes' | 'distribuicao';

// ── Helpers ──────────────────────────────────────────────────────────────────

const brlFormatter = new Intl.NumberFormat('pt-BR', {
  style: 'currency',
  currency: 'BRL',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function formatBRL(value: number | null | undefined): string {
  return brlFormatter.format(Number(value || 0));
}

function formatDateBR(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parts = iso.slice(0, 10).split('-');
  if (parts.length !== 3) return iso;
  return `${parts[2]}/${parts[1]}/${parts[0]}`;
}

function formatWeekdayBR(iso: string): string {
  try {
    const [y, m, d] = iso.split('-').map(Number);
    const dt = new Date(y, m - 1, d);
    return dt.toLocaleDateString('pt-BR', {
      weekday: 'long',
      day: '2-digit',
      month: 'long',
      year: 'numeric',
    });
  } catch {
    return iso;
  }
}

function shiftIsoDate(iso: string, deltaDays: number): string {
  const [y, m, d] = iso.split('-').map(Number);
  const dt = new Date(y, m - 1, d + deltaDays);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`;
}

function getWeekBounds(todayIso: string): [string, string] {
  const [y, m, d] = todayIso.split('-').map(Number);
  const dt = new Date(y, m - 1, d);
  const dow = dt.getDay();
  const mondayOffset = dow === 0 ? -6 : 1 - dow;
  const start = shiftIsoDate(todayIso, mondayOffset);
  return [start, shiftIsoDate(start, 6)];
}

function getMonthBounds(todayIso: string): [string, string] {
  const [y, m] = todayIso.split('-').map(Number);
  const lastDay = new Date(y, m, 0).getDate();
  const mm = String(m).padStart(2, '0');
  return [`${y}-${mm}-01`, `${y}-${mm}-${String(lastDay).padStart(2, '0')}`];
}

function statusBadgeClass(status: string): string {
  const st = (status || '').toUpperCase();
  if (st === 'PAGO') {
    return 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800';
  }
  if (st === 'VENCIDO') {
    return 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-800';
  }
  return 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800';
}

function isRowOpen(row: FinancialRow): boolean {
  const st = (row.status || '').toUpperCase();
  return st === 'ABERTO' || st === 'VENCIDO';
}

// ── Componente Principal ─────────────────────────────────────────────────────

export default function HorusDailyFinancialPage() {
  const [context, setContext] = useState<ContextResponse | null>(null);
  const [options, setOptions] = useState<OptionsResponse>({
    bank_accounts: [],
    payment_forms: [],
    expense_groups: [],
    expenses: [],
  });
  const [contextLoading, setContextLoading] = useState(true);
  const [contextError, setContextError] = useState<string | null>(null);

  // Filtros estilo Access Moderno (Bloco Esquerdo + Bloco Direito)
  const [dateFrom, setDateFrom] = useState<string>('');
  const [dateTo, setDateTo] = useState<string>('');
  const [selectedBranchId, setSelectedBranchId] = useState<string>('ALL');
  const [dateBasis, setDateBasis] = useState<'VENCIMENTO' | 'CAIXA' | 'PAGAMENTO'>('VENCIMENTO');
  const [statusFilter, setStatusFilter] = useState<'TODOS' | 'ABERTO' | 'PAGO'>('TODOS');
  const [sortField, setSortField] = useState<SortField>('vencimento');
  const [includeProjections, setIncludeProjections] = useState(true);
  const [includeOverdue, setIncludeOverdue] = useState(false);

  // Filtros "Buscar por" (client-side instantâneo + server-side)
  const [partnerSearch, setPartnerSearch] = useState('');
  const [groupFilter, setGroupFilter] = useState<string>('ALL');
  const [expenseFilter, setExpenseFilter] = useState<string>('ALL');
  const [formFilter, setFormFilter] = useState<string>('ALL');
  const [docFilter, setDocFilter] = useState('');
  const [lanctoFilter, setLanctoFilter] = useState('');

  // Dados & Estado
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  // Navegação e Seleção por Lançamento
  const [viewMode, setViewMode] = useState<ViewMode>('split');
  const [activeRowId, setActiveRowId] = useState<string | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [rowDrafts, setRowDrafts] = useState<Record<string, RowSettlementDraft>>({});
  const [footerTab, setFooterTab] = useState<FooterTab>('pagamento');

  // Painel Inferior Padrão (Aplicação em Lote no estilo PPagtoLanCPagar)
  const [batchDate, setBatchDate] = useState<string>('');
  const [batchForma, setBatchForma] = useState<number>(0);
  const [batchBanco, setBatchBanco] = useState<number>(0);
  const [batchAgencia, setBatchAgencia] = useState<number>(0);
  const [batchConta, setBatchConta] = useState<number>(0);
  const [batchDespCartorio, setBatchDespCartorio] = useState<number>(0);
  const [batchObsAppend, setBatchObsAppend] = useState<string>('');

  // Modal de Confirmação de Baixa
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [settling, setSettling] = useState(false);

  // Modal de Edição Direta de Lançamento + Histórico de Auditoria
  const [editingRow, setEditingRow] = useState<FinancialRow | null>(null);
  const [savingEdit, setSavingEdit] = useState(false);
  const [editTitleHistory, setEditTitleHistory] = useState<AuditEntry[]>([]);
  const [editForm, setEditForm] = useState({
    data_vencimento: '',
    valor_liquido: 0,
    vlr_desp_cartorio: 0,
    cod_forma: 0,
    cod_banco: 0,
    cod_agencia: 0,
    cod_contac: 0,
    nro_carteira: '',
    nro_documento: '',
    cod_departamento: 0,
    cod_centro_custo: 0,
    cod_grup_desp: 0,
    cod_despesa: 0,
    observacao: '',
    linha_digitavel: '',
    reason: '',
  });

  // Aba Histórico de Alterações & Baixas
  const [auditItems, setAuditItems] = useState<AuditEntry[]>([]);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditTypeFilter, setAuditTypeFilter] = useState<'ALL' | 'PAGAR' | 'RECEBER'>('ALL');
  const [auditActionFilter, setAuditActionFilter] = useState<'ALL' | 'EDIT' | 'SETTLE'>('ALL');
  const [auditSearch, setAuditSearch] = useState('');

  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const canSettle = Boolean(context?.permissions ? context.permissions.can_settle : true);
  const canEdit = Boolean(context?.permissions ? context.permissions.can_edit : true);

  // ── Catálogos Derivados de Bancos / Agências / Contas ──
  const uniqueBanks = useMemo(() => {
    const map = new Map<number, string>();
    for (const acc of options.bank_accounts) {
      if (acc.cod_banco > 0 && !map.has(acc.cod_banco)) {
        map.set(acc.cod_banco, acc.nome_banco);
      }
    }
    return Array.from(map.entries())
      .map(([cod_banco, nome_banco]) => ({ cod_banco, nome_banco }))
      .sort((a, b) => a.cod_banco - b.cod_banco);
  }, [options.bank_accounts]);

  const getAgenciesForBank = useCallback(
    (codBanco: number) => {
      if (!codBanco) return [];
      const map = new Map<number, string>();
      for (const acc of options.bank_accounts) {
        if (acc.cod_banco === codBanco && acc.cod_agencia > 0 && !map.has(acc.cod_agencia)) {
          map.set(acc.cod_agencia, acc.nome_agencia);
        }
      }
      return Array.from(map.entries())
        .map(([cod_agencia, nome_agencia]) => ({ cod_agencia, nome_agencia }))
        .sort((a, b) => a.cod_agencia - b.cod_agencia);
    },
    [options.bank_accounts]
  );

  const getAccountsForBankAgency = useCallback(
    (codBanco: number, codAgencia: number) => {
      if (!codBanco || !codAgencia) return [];
      const seen = new Set<number>();
      const out: BankAccountOption[] = [];
      for (const acc of options.bank_accounts) {
        if (acc.cod_banco === codBanco && acc.cod_agencia === codAgencia && !seen.has(acc.cod_contac)) {
          seen.add(acc.cod_contac);
          out.push(acc);
        }
      }
      return out.sort((a, b) => a.cod_contac - b.cod_contac);
    },
    [options.bank_accounts]
  );

  const findBankAccount = useCallback(
    (codBanco: number, codAgencia: number, codContac: number): BankAccountOption | undefined => {
      return options.bank_accounts.find(
        (a) => a.cod_banco === codBanco && a.cod_agencia === codAgencia && a.cod_contac === codContac
      );
    },
    [options.bank_accounts]
  );

  const filteredExpensesByGroup = useMemo(() => {
    if (groupFilter === 'ALL') return options.expenses;
    const gNum = Number(groupFilter);
    return options.expenses.filter((e) => e.cod_grup_desp === gNum);
  }, [options.expenses, groupFilter]);

  // ── 1. Carregar Contexto + Opções Bancárias do Horus ──
  useEffect(() => {
    let cancelled = false;
    async function init() {
      setContextLoading(true);
      setContextError(null);
      try {
        const token = getToken();
        const resCtx = await fetch(`${API_URL}/horus-direct/daily-financial/context`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!resCtx.ok) {
          const err = await resCtx.json().catch(() => ({}));
          throw new Error(err?.detail || `Erro HTTP ${resCtx.status} ao carregar contexto.`);
        }
        const ctx: ContextResponse = await resCtx.json();
        if (cancelled) return;
        setContext(ctx);
        setDateFrom(ctx.today);
        setDateTo(ctx.today);
        setBatchDate(ctx.today);

        if (ctx.sql_configured) {
          const resOpt = await fetch(`${API_URL}/horus-direct/daily-financial/options`, {
            headers: { Authorization: `Bearer ${token}` },
          });
          if (resOpt.ok) {
            const opt: OptionsResponse = await resOpt.json();
            if (!cancelled) {
              setOptions(opt);
              // Se existir apenas 1 conta bancária no Horus, já pré-seleciona no painel de lote
              if (opt.bank_accounts.length > 0) {
                const first = opt.bank_accounts[0];
                setBatchBanco(first.cod_banco);
                setBatchAgencia(first.cod_agencia);
                setBatchConta(first.cod_contac);
              }
            }
          }
        }
      } catch (err: any) {
        if (!cancelled) setContextError(err?.message || 'Erro ao inicializar Financeiro do Dia.');
      } finally {
        if (!cancelled) setContextLoading(false);
      }
    }
    init();
    return () => {
      cancelled = true;
    };
  }, []);

  // ── 2. Buscar Lançamentos no Horus SQL ──
  const fetchOverview = useCallback(async () => {
    if (!dateFrom) return;
    setLoading(true);
    setLoadError(null);
    try {
      const token = getToken();
      const params = new URLSearchParams();
      params.set('date_from', dateFrom);
      params.set('date_to', dateTo || dateFrom);
      params.set('date_basis', dateBasis);
      params.set('status', statusFilter);
      params.set('include_projections', String(includeProjections));
      params.set('include_overdue', String(includeOverdue));
      if (selectedBranchId !== 'ALL') {
        params.set('branch_ids', selectedBranchId);
      }

      const res = await fetch(`${API_URL}/horus-direct/daily-financial/overview?${params.toString()}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `Erro HTTP ${res.status} ao consultar Horus SQL.`);
      }
      const payload: OverviewResponse = await res.json();
      setData(payload);
      setSelectedIds(new Set());
    } catch (err: any) {
      const msg = err?.message || 'Falha ao carregar o Financeiro do Dia.';
      setLoadError(msg);
      toast.error(msg);
    } finally {
      setLoading(false);
    }
  }, [dateFrom, dateTo, dateBasis, statusFilter, includeProjections, includeOverdue, selectedBranchId]);

  useEffect(() => {
    if (context && context.sql_configured && dateFrom) {
      fetchOverview();
    }
  }, [context, fetchOverview, dateFrom]);

  // ── Inicializa rascunhos (Banco/Agência/Conta/Forma/Valor) para cada linha aberta ──
  useEffect(() => {
    if (!data) return;
    const defaultPayDate = batchDate || data.today || dateFrom;
    setRowDrafts((prev) => {
      const next: Record<string, RowSettlementDraft> = { ...prev };
      const allRows: FinancialRow[] = [...data.receivables, ...data.payables];
      for (const row of allRows) {
        if (next[row.id]) continue;
        // Tenta pré-preencher a conta já vinculada no Horus (se existir em BCONTAC_GERAL)
        let b = row.cod_banco || 0;
        let ag = row.cod_agencia || 0;
        let cc = row.cod_contac || 0;
        let empP = row.cod_empresa;
        let filP = row.cod_filial;
        let cart = row.tipo === 'RECEBER' ? row.nro_carteira || '' : '';

        if (b > 0 && (!ag || !cc)) {
          const matchedAcc = options.bank_accounts.find(
            (a) => a.cod_banco === b && (!ag || a.cod_agencia === ag)
          );
          if (matchedAcc) {
            ag = matchedAcc.cod_agencia;
            cc = matchedAcc.cod_contac;
            empP = matchedAcc.cod_empresa;
            filP = matchedAcc.cod_filial;
            if (!cart) cart = matchedAcc.nro_carteira;
          }
        } else if (b > 0 && ag > 0 && cc > 0) {
          const exact = findBankAccount(b, ag, cc);
          if (exact) {
            empP = exact.cod_empresa;
            filP = exact.cod_filial;
            if (!cart) cart = exact.nro_carteira;
          }
        }

        next[row.id] = {
          cod_banco: b,
          cod_agencia: ag,
          cod_contac: cc,
          cod_empresa_pagto: empP,
          cod_filial_pagto: filP,
          nro_carteira: cart,
          cod_forma: row.cod_forma || 0,
          data_pagamento: defaultPayDate,
          valor_pago: row.saldo_aberto > 0 ? row.saldo_aberto : row.valor_liquido,
          desp_cartorio: row.tipo === 'PAGAR' ? row.vlr_desp_cartorio || 0 : 0,
          obs_append: '',
        };
      }
      return next;
    });
  }, [data, options.bank_accounts, batchDate, dateFrom, findBankAccount]);

  // Helper para atualizar rascunho de um lançamento específico no grid
  const updateRowDraft = useCallback(
    (rowId: string, patch: Partial<RowSettlementDraft>) => {
      setRowDrafts((prev) => {
        const cur = prev[rowId];
        if (!cur) return prev;
        return { ...prev, [rowId]: { ...cur, ...patch } };
      });
    },
    []
  );

  // Ao trocar Banco numa linha: auto-seleciona Agência e Conta se houver 1 opção ou a primeira disponível!
  const handleRowBankChange = useCallback(
    (rowId: string, codBanco: number) => {
      if (!codBanco) {
        updateRowDraft(rowId, { cod_banco: 0, cod_agencia: 0, cod_contac: 0, nro_carteira: '' });
        return;
      }
      const ags = getAgenciesForBank(codBanco);
      const firstAg = ags.length > 0 ? ags[0].cod_agencia : 0;
      const ccs = firstAg ? getAccountsForBankAgency(codBanco, firstAg) : [];
      const firstAcc = ccs.length > 0 ? ccs[0] : undefined;
      updateRowDraft(rowId, {
        cod_banco: codBanco,
        cod_agencia: firstAg,
        cod_contac: firstAcc ? firstAcc.cod_contac : 0,
        cod_empresa_pagto: firstAcc ? firstAcc.cod_empresa : undefined,
        cod_filial_pagto: firstAcc ? firstAcc.cod_filial : undefined,
        nro_carteira: firstAcc ? firstAcc.nro_carteira : '',
      });
    },
    [getAgenciesForBank, getAccountsForBankAgency, updateRowDraft]
  );

  const handleRowAgencyChange = useCallback(
    (rowId: string, codBanco: number, codAgencia: number) => {
      const ccs = codAgencia ? getAccountsForBankAgency(codBanco, codAgencia) : [];
      const firstAcc = ccs.length > 0 ? ccs[0] : undefined;
      updateRowDraft(rowId, {
        cod_agencia: codAgencia,
        cod_contac: firstAcc ? firstAcc.cod_contac : 0,
        cod_empresa_pagto: firstAcc ? firstAcc.cod_empresa : undefined,
        cod_filial_pagto: firstAcc ? firstAcc.cod_filial : undefined,
        nro_carteira: firstAcc ? firstAcc.nro_carteira : '',
      });
    },
    [getAccountsForBankAgency, updateRowDraft]
  );

  const handleRowAccountChange = useCallback(
    (rowId: string, codBanco: number, codAgencia: number, codContac: number) => {
      const acc = findBankAccount(codBanco, codAgencia, codContac);
      updateRowDraft(rowId, {
        cod_contac: codContac,
        cod_empresa_pagto: acc ? acc.cod_empresa : undefined,
        cod_filial_pagto: acc ? acc.cod_filial : undefined,
        nro_carteira: acc ? acc.nro_carteira : '',
      });
    },
    [findBankAccount, updateRowDraft]
  );

  // Troca em cascata no Painel Inferior de Lote
  const handleBatchBankChange = (codBanco: number) => {
    setBatchBanco(codBanco);
    const ags = getAgenciesForBank(codBanco);
    const firstAg = ags.length > 0 ? ags[0].cod_agencia : 0;
    setBatchAgencia(firstAg);
    const ccs = firstAg ? getAccountsForBankAgency(codBanco, firstAg) : [];
    setBatchConta(ccs.length > 0 ? ccs[0].cod_contac : 0);
  };

  const handleBatchAgencyChange = (codAgencia: number) => {
    setBatchAgencia(codAgencia);
    const ccs = codAgencia ? getAccountsForBankAgency(batchBanco, codAgencia) : [];
    setBatchConta(ccs.length > 0 ? ccs[0].cod_contac : 0);
  };

  // Aplica Banco/Agência/Conta/Forma/Data do painel inferior a TODOS os selecionados no grid
  const handleApplyBatchToSelected = () => {
    if (selectedIds.size === 0) {
      toast.warning('Selecione ao menos um lançamento no grid antes de aplicar em lote.');
      return;
    }
    const acc = batchBanco && batchAgencia && batchConta ? findBankAccount(batchBanco, batchAgencia, batchConta) : undefined;
    setRowDrafts((prev) => {
      const next = { ...prev };
      selectedIds.forEach((id) => {
        const cur = next[id];
        if (!cur) return;
        next[id] = {
          ...cur,
          ...(batchBanco > 0 ? { cod_banco: batchBanco, cod_agencia: batchAgencia, cod_contac: batchConta } : {}),
          ...(acc ? { cod_empresa_pagto: acc.cod_empresa, cod_filial_pagto: acc.cod_filial, nro_carteira: acc.nro_carteira } : {}),
          ...(batchForma > 0 ? { cod_forma: batchForma } : {}),
          ...(batchDate ? { data_pagamento: batchDate } : {}),
          ...(batchDespCartorio > 0 ? { desp_cartorio: batchDespCartorio } : {}),
          ...(batchObsAppend.trim() ? { obs_append: batchObsAppend.trim().toUpperCase() } : {}),
        };
      });
      return next;
    });
    toast.success(`Dados bancários/pagamento aplicados a ${selectedIds.size} lançamento(s) no grid!`);
  };

  // ── 3. Filtragem & Ordenação Instantânea ──
  const sortRows = useCallback(
    <T extends FinancialRow>(rows: T[]): T[] => {
      return [...rows].sort((a, b) => {
        if (sortField === 'vencimento') {
          const cmp = (a.data_vencimento || '').localeCompare(b.data_vencimento || '');
          return cmp !== 0 ? cmp : b.valor_liquido - a.valor_liquido;
        }
        if (sortField === 'documento') {
          return (a.nro_documento || '').localeCompare(b.nro_documento || '', 'pt-BR', { numeric: true });
        }
        if (sortField === 'lancamento') {
          return b.nro_lancamento - a.nro_lancamento;
        }
        return b.valor_liquido - a.valor_liquido;
      });
    },
    [sortField]
  );

  const filteredReceivables = useMemo(() => {
    if (!data) return [];
    const q = partnerSearch.trim().toLowerCase();
    const docQ = docFilter.trim().toLowerCase();
    const lctQ = lanctoFilter.trim();
    const list = data.receivables.filter((r) => {
      if (formFilter !== 'ALL' && String(r.cod_forma) !== formFilter) return false;
      if (docQ && !r.nro_documento.toLowerCase().includes(docQ)) return false;
      if (lctQ && !String(r.nro_lancamento).includes(lctQ)) return false;
      if (!q) return true;
      return (
        r.parceiro_nome.toLowerCase().includes(q) ||
        r.parceiro_documento.toLowerCase().includes(q) ||
        r.forma_pagto.toLowerCase().includes(q) ||
        r.observacao.toLowerCase().includes(q)
      );
    });
    return sortRows(list);
  }, [data, partnerSearch, formFilter, docFilter, lanctoFilter, sortRows]);

  const filteredPayables = useMemo(() => {
    if (!data) return [];
    const q = partnerSearch.trim().toLowerCase();
    const docQ = docFilter.trim().toLowerCase();
    const lctQ = lanctoFilter.trim();
    const list = data.payables.filter((p) => {
      if (groupFilter !== 'ALL' && String(p.cod_grup_desp) !== groupFilter) return false;
      if (expenseFilter !== 'ALL' && String(p.cod_despesa) !== expenseFilter) return false;
      if (formFilter !== 'ALL' && String(p.cod_forma) !== formFilter) return false;
      if (docQ && !p.nro_documento.toLowerCase().includes(docQ)) return false;
      if (lctQ && !String(p.nro_lancamento).includes(lctQ)) return false;
      if (!q) return true;
      return (
        p.parceiro_nome.toLowerCase().includes(q) ||
        p.parceiro_documento.toLowerCase().includes(q) ||
        p.grupo_despesa.toLowerCase().includes(q) ||
        p.despesa.toLowerCase().includes(q) ||
        p.forma_pagto.toLowerCase().includes(q) ||
        p.observacao.toLowerCase().includes(q)
      );
    });
    return sortRows(list);
  }, [data, partnerSearch, groupFilter, expenseFilter, formFilter, docFilter, lanctoFilter, sortRows]);

  const unifiedRows = useMemo<FinancialRow[]>(() => {
    return sortRows<FinancialRow>([...filteredReceivables, ...filteredPayables]);
  }, [filteredReceivables, filteredPayables, sortRows]);

  const allRowsMap = useMemo(() => {
    const map = new Map<string, FinancialRow>();
    data?.receivables.forEach((r) => map.set(r.id, r));
    data?.payables.forEach((p) => map.set(p.id, p));
    return map;
  }, [data]);

  const activeRow = useMemo(() => {
    if (activeRowId && allRowsMap.has(activeRowId)) return allRowsMap.get(activeRowId)!;
    if (viewMode === 'payables' && filteredPayables.length > 0) return filteredPayables[0];
    if (viewMode === 'receivables' && filteredReceivables.length > 0) return filteredReceivables[0];
    return filteredPayables[0] || filteredReceivables[0] || null;
  }, [activeRowId, allRowsMap, viewMode, filteredPayables, filteredReceivables]);

  // Totais visíveis
  const filteredTotals = useMemo(() => {
    let recTotal = 0, recAberto = 0, recPago = 0;
    for (const r of filteredReceivables) {
      recTotal += r.valor_liquido;
      recAberto += r.saldo_aberto;
      recPago += r.valor_pago;
    }
    let pagTotal = 0, pagAberto = 0, pagPago = 0, pagProj = 0;
    for (const p of filteredPayables) {
      pagTotal += p.valor_liquido;
      pagAberto += p.saldo_aberto;
      pagPago += p.valor_pago;
      if (p.is_projection) pagProj += p.valor_liquido;
    }
    return {
      recTotal, recAberto, recPago, recCount: filteredReceivables.length,
      pagTotal, pagAberto, pagPago, pagProj, pagCount: filteredPayables.length,
      saldoTotal: recTotal - pagTotal,
      saldoAberto: recAberto - pagAberto,
    };
  }, [filteredReceivables, filteredPayables]);

  // Totais dos selecionados para baixa
  const selectionStats = useMemo(() => {
    const rows: FinancialRow[] = [];
    let totalCobrado = 0;
    let totalPago = 0;
    let totalDesp = 0;
    let missingBankCount = 0;
    let missingFormCount = 0;
    let countRec = 0;
    let countPag = 0;

    selectedIds.forEach((id) => {
      const row = allRowsMap.get(id);
      if (!row || !isRowOpen(row)) return;
      rows.push(row);
      if (row.tipo === 'RECEBER') countRec += 1;
      else countPag += 1;
      const d = rowDrafts[id];
      totalCobrado += row.saldo_aberto > 0 ? row.saldo_aberto : row.valor_liquido;
      totalPago += d ? d.valor_pago : row.saldo_aberto;
      totalDesp += d ? d.desp_cartorio : 0;
      if (!d || !d.cod_banco || !d.cod_agencia || !d.cod_contac) missingBankCount += 1;
      if (!d || !d.cod_forma) missingFormCount += 1;
    });

    return {
      rows,
      count: rows.length,
      countRec,
      countPag,
      totalCobrado,
      totalPago,
      totalDesp,
      missingBankCount,
      missingFormCount,
      ready: rows.length > 0 && missingBankCount === 0 && missingFormCount === 0,
    };
  }, [selectedIds, allRowsMap, rowDrafts]);

  // Seleção individual e em massa
  const toggleSelectRow = (row: FinancialRow) => {
    if (!isRowOpen(row)) return;
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(row.id)) next.delete(row.id);
      else next.add(row.id);
      return next;
    });
  };

  const toggleSelectAllInList = (rows: FinancialRow[]) => {
    const openRows = rows.filter(isRowOpen);
    if (openRows.length === 0) return;
    const allSelected = openRows.every((r) => selectedIds.has(r.id));
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (allSelected) {
        openRows.forEach((r) => next.delete(r.id));
      } else {
        openRows.forEach((r) => next.add(r.id));
      }
      return next;
    });
  };

  // ── 4. Confirmação e Execução da Baixa no Horus ERP ──
  const handleConfirmSettle = async () => {
    if (!selectionStats.ready) {
      toast.error('Preencha Banco, Agência, Conta e Forma de Pagamento para todos os lançamentos selecionados.');
      return;
    }
    setSettling(true);
    try {
      const token = getToken();
      const itemsPayload = selectionStats.rows.map((row) => {
        const d = rowDrafts[row.id];
        return {
          tipo: row.tipo,
          cod_empresa: row.cod_empresa,
          cod_filial: row.cod_filial,
          nro_lancamento: row.nro_lancamento,
          cod_parcela: row.tipo === 'RECEBER' ? row.cod_parcela : 1,
          parceiro_nome: row.parceiro_nome,
          nro_documento: row.nro_documento,
          cod_empresa_pagto: d.cod_empresa_pagto || row.cod_empresa,
          cod_filial_pagto: d.cod_filial_pagto || row.cod_filial,
          cod_banco: d.cod_banco,
          cod_agencia: d.cod_agencia,
          cod_contac: d.cod_contac,
          nro_carteira: d.nro_carteira || null,
          cod_forma: d.cod_forma,
          data_pagamento: d.data_pagamento || batchDate || dateFrom,
          valor_pago: d.valor_pago,
          desp_cartorio: d.desp_cartorio || 0,
          obs_append: d.obs_append || batchObsAppend || null,
        };
      });

      const res = await fetch(`${API_URL}/horus-direct/daily-financial/settle`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ items: itemsPayload }),
      });

      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(body?.detail || `Erro HTTP ${res.status} ao confirmar baixa no Horus.`);
      }

      const okCount = Number(body.settled_count || 0);
      const skipCount = Number(body.skipped_count || 0);
      const errCount = Number(body.error_count || 0);

      if (okCount > 0) {
        toast.success(
          `${okCount} lançamento(s) baixado(s) no Horus com sucesso!${
            skipCount > 0 ? ` (${skipCount} já liquidado(s))` : ''
          }`
        );
      }
      if (errCount > 0) {
        const firstErr = body.errors?.[0]?.reason || 'Falha em um ou mais títulos.';
        toast.error(`${errCount} lançamento(s) com erro na baixa: ${firstErr}`);
      }

      setConfirmOpen(false);
      setBatchObsAppend('');
      await fetchOverview();
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao executar baixa no Horus.');
    } finally {
      setSettling(false);
    }
  };

  // ── 5. Exportação Excel ──
  const handleExportXlsx = async () => {
    if (!dateFrom) return;
    setExporting(true);
    try {
      const token = getToken();
      const params = new URLSearchParams();
      params.set('date_from', dateFrom);
      params.set('date_to', dateTo || dateFrom);
      params.set('date_basis', dateBasis);
      params.set('status', statusFilter);
      params.set('include_projections', String(includeProjections));
      params.set('include_overdue', String(includeOverdue));
      if (selectedBranchId !== 'ALL') params.set('branch_ids', selectedBranchId);
      if (partnerSearch.trim()) params.set('search', partnerSearch.trim());

      const res = await fetch(`${API_URL}/horus-direct/daily-financial/export/xlsx?${params.toString()}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `Erro HTTP ${res.status} ao exportar Excel.`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `financeiro_dia_horus_${dateFrom === dateTo ? dateFrom : `${dateFrom}_a_${dateTo}`}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success('Planilha Excel gerada com sucesso!');
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao exportar planilha.');
    } finally {
      setExporting(false);
    }
  };

  // ── 4B. Histórico de Alterações & Edição Direta de Lançamento ──
  const fetchAudit = useCallback(async () => {
    setAuditLoading(true);
    try {
      const token = getToken();
      const params = new URLSearchParams();
      if (auditTypeFilter !== 'ALL') params.set('tipo', auditTypeFilter);
      if (auditActionFilter !== 'ALL') params.set('action', auditActionFilter);
      if (auditSearch.trim()) params.set('search', auditSearch.trim());
      params.set('limit', '200');
      const res = await fetch(`${API_URL}/horus-direct/daily-financial/audit?${params.toString()}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `Erro HTTP ${res.status} ao carregar histórico.`);
      }
      const body = await res.json();
      setAuditItems(Array.isArray(body.items) ? body.items : []);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao carregar histórico de alterações.');
    } finally {
      setAuditLoading(false);
    }
  }, [auditTypeFilter, auditActionFilter, auditSearch]);

  useEffect(() => {
    if (viewMode === 'audit' && context) {
      fetchAudit();
    }
  }, [viewMode, context, fetchAudit]);

  const openEditModal = useCallback(async (row: FinancialRow) => {
    if (!canEdit) {
      toast.error('Seu usuário não possui privilégio para alterar lançamentos no Horus.');
      return;
    }
    if (!isRowOpen(row)) {
      toast.warning('Somente títulos em aberto podem ser alterados.');
      return;
    }
    setEditingRow(row);
    setEditTitleHistory([]);
    setEditForm({
      data_vencimento: row.data_vencimento || dateFrom,
      valor_liquido: row.valor_liquido,
      vlr_desp_cartorio: row.tipo === 'PAGAR' ? row.vlr_desp_cartorio || 0 : 0,
      cod_forma: row.cod_forma || 0,
      cod_banco: row.cod_banco || 0,
      cod_agencia: row.cod_agencia || 0,
      cod_contac: row.cod_contac || 0,
      nro_carteira: row.tipo === 'RECEBER' ? row.nro_carteira || '' : '',
      nro_documento: row.nro_documento || '',
      cod_departamento: row.tipo === 'PAGAR' ? row.cod_departamento || 0 : 0,
      cod_centro_custo: row.tipo === 'PAGAR' ? row.cod_centro_custo || 0 : 0,
      cod_grup_desp: row.tipo === 'PAGAR' ? row.cod_grup_desp || 0 : 0,
      cod_despesa: row.tipo === 'PAGAR' ? row.cod_despesa || 0 : 0,
      observacao: row.observacao || '',
      linha_digitavel: row.tipo === 'PAGAR' ? row.linha_digitavel || '' : '',
      reason: '',
    });

    try {
      const token = getToken();
      const res = await fetch(
        `${API_URL}/horus-direct/daily-financial/audit?tipo=${row.tipo}&nro_lancamento=${row.nro_lancamento}&limit=20`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (res.ok) {
        const body = await res.json();
        setEditTitleHistory(Array.isArray(body.items) ? body.items : []);
      }
    } catch {
      // silencioso no mini-histórico do modal
    }
  }, [canEdit, dateFrom]);

  const handleSaveEdit = async () => {
    if (!editingRow) return;
    if (editForm.valor_liquido <= 0) {
      toast.error('O valor do lançamento deve ser maior que zero.');
      return;
    }
    setSavingEdit(true);
    try {
      const token = getToken();
      const payload: Record<string, any> = {
        tipo: editingRow.tipo,
        cod_empresa: editingRow.cod_empresa,
        cod_filial: editingRow.cod_filial,
        nro_lancamento: editingRow.nro_lancamento,
        cod_parcela: editingRow.tipo === 'RECEBER' ? editingRow.cod_parcela : 1,
        parceiro_nome: editingRow.parceiro_nome,
        data_vencimento: editForm.data_vencimento,
        valor_liquido: editForm.valor_liquido,
        cod_forma: editForm.cod_forma,
        cod_banco: editForm.cod_banco,
        observacao: editForm.observacao,
        reason: editForm.reason.trim() || null,
      };
      if (editingRow.tipo === 'PAGAR') {
        payload.nro_documento = editForm.nro_documento;
        payload.vlr_desp_cartorio = editForm.vlr_desp_cartorio;
        payload.cod_departamento = editForm.cod_departamento;
        payload.cod_centro_custo = editForm.cod_centro_custo;
        payload.cod_grup_desp = editForm.cod_grup_desp;
        payload.cod_despesa = editForm.cod_despesa;
        payload.linha_digitavel = editForm.linha_digitavel;
      } else {
        payload.cod_agencia = editForm.cod_agencia;
        payload.cod_contac = editForm.cod_contac;
        payload.nro_carteira = editForm.nro_carteira;
        payload.nro_documento = editingRow.nro_documento;
      }

      const res = await fetch(`${API_URL}/horus-direct/daily-financial/title`, {
        method: 'PATCH',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(payload),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(body?.detail || `Erro HTTP ${res.status} ao alterar lançamento.`);
      }
      if (!body.changed) {
        toast.info('Nenhuma alteração detectada neste lançamento.');
      } else {
        toast.success(
          `Lançamento #${editingRow.nro_lancamento} alterado no Horus (${(body.changes || []).length} campo(s)) e registrado no histórico!`
        );
      }
      setEditingRow(null);
      await fetchOverview();
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao salvar alteração no Horus.');
    } finally {
      setSavingEdit(false);
    }
  };

  // ── Atalhos de Teclado (Excel / Access Moderno) ──
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        if (editingRow && !savingEdit) {
          setEditingRow(null);
          e.preventDefault();
          return;
        }
        if (confirmOpen && !settling) {
          setConfirmOpen(false);
          e.preventDefault();
          return;
        }
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        searchInputRef.current?.focus();
        return;
      }
      if (e.altKey) {
        if (e.key === '1') { setViewMode('split'); e.preventDefault(); }
        else if (e.key === '2') { setViewMode('payables'); e.preventDefault(); }
        else if (e.key === '3') { setViewMode('receivables'); e.preventDefault(); }
        else if (e.key === '4') { setViewMode('unified'); e.preventDefault(); }
        else if (e.key === '5') { setViewMode('summary'); e.preventDefault(); }
        else if (e.key === '6') { setViewMode('audit'); e.preventDefault(); }
      }
    }
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [confirmOpen, settling, editingRow, savingEdit]);

  const handleShiftDay = (delta: number) => {
    if (!dateFrom) return;
    const next = shiftIsoDate(dateFrom, delta);
    setDateFrom(next);
    setDateTo(next);
  };

  const copyText = (txt: string, label: string) => {
    if (!txt) return;
    navigator.clipboard?.writeText(txt).then(
      () => toast.success(`${label} copiado!`),
      () => toast.error('Não foi possível copiar.')
    );
  };

  // ── Renderização Inline dos Seletores de Banco / Agência / Conta / Forma / Data / Valor ──
  const renderOperationalTable = (rows: FinancialRow[], tableType: 'PAGAR' | 'RECEBER' | 'UNIFIED', compact = false) => {
    const openRows = rows.filter(isRowOpen);
    const allOpenSelected = openRows.length > 0 && openRows.every((r) => selectedIds.has(r.id));

    return (
      <div className="overflow-x-auto max-h-[48vh] overflow-y-auto">
        <table className="w-full text-left border-collapse">
          <thead className="sticky top-0 z-10 bg-slate-100/95 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700">
            <tr>
              <th className="px-2.5 py-2 w-9 text-center">
                <input
                  type="checkbox"
                  checked={allOpenSelected}
                  disabled={!canSettle || openRows.length === 0}
                  onChange={() => toggleSelectAllInList(rows)}
                  title={
                    canSettle
                      ? 'Selecionar todos os títulos em aberto desta grade'
                      : 'Sem privilégio para baixar títulos'
                  }
                  className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer disabled:opacity-30"
                />
              </th>
              {tableType === 'UNIFIED' && (
                <th className="px-2.5 py-2 text-xs font-semibold text-slate-600 dark:text-slate-300">Tipo</th>
              )}
              {!compact && (
                <th className="px-2.5 py-2 text-xs font-semibold text-slate-600 dark:text-slate-300">Filial</th>
              )}
              <th className="px-2.5 py-2 text-xs font-semibold text-slate-600 dark:text-slate-300 text-center">Venc.</th>
              <th className="px-2.5 py-2 text-xs font-semibold text-slate-600 dark:text-slate-300">
                {tableType === 'PAGAR' ? 'Fornecedor' : tableType === 'RECEBER' ? 'Cliente' : 'Parceiro'}
              </th>
              <th className="px-2.5 py-2 text-xs font-semibold text-slate-600 dark:text-slate-300">Lançto / Doc</th>
              <th className="px-2.5 py-2 text-xs font-semibold text-slate-600 dark:text-slate-300 text-right">Vlr Orig.</th>
              <th className="px-2.5 py-2 text-xs font-semibold text-indigo-700 dark:text-indigo-300">Banco</th>
              <th className="px-2.5 py-2 text-xs font-semibold text-indigo-700 dark:text-indigo-300">Agência</th>
              <th className="px-2.5 py-2 text-xs font-semibold text-indigo-700 dark:text-indigo-300">Conta</th>
              {!compact && (
                <>
                  <th className="px-2.5 py-2 text-xs font-semibold text-indigo-700 dark:text-indigo-300">Forma Baixa</th>
                  <th className="px-2.5 py-2 text-xs font-semibold text-indigo-700 dark:text-indigo-300 text-center">Data Pagto</th>
                  <th className="px-2.5 py-2 text-xs font-semibold text-indigo-700 dark:text-indigo-300 text-right">Valor Baixa</th>
                </>
              )}
              <th className="px-2.5 py-2 text-xs font-semibold text-slate-600 dark:text-slate-300 text-center">Status</th>
              {canEdit && (
                <th className="px-2 py-2 text-xs font-semibold text-slate-600 dark:text-slate-300 text-center w-12">Edit.</th>
              )}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80 text-[13px]">
            {rows.length === 0 ? (
              <tr>
                <td colSpan={compact ? 11 : 15} className="px-4 py-10 text-center text-slate-400">
                  Nenhum lançamento encontrado para os filtros informados.
                </td>
              </tr>
            ) : (
              rows.map((row) => {
                const open = isRowOpen(row);
                const checked = selectedIds.has(row.id);
                const focused = activeRow?.id === row.id;
                const draft = rowDrafts[row.id];
                const rowAgencies = draft?.cod_banco ? getAgenciesForBank(draft.cod_banco) : [];
                const rowAccounts = draft?.cod_banco && draft?.cod_agencia ? getAccountsForBankAgency(draft.cod_banco, draft.cod_agencia) : [];
                const isRec = row.tipo === 'RECEBER';
                const bankMissing = checked && (!draft?.cod_banco || !draft?.cod_agencia || !draft?.cod_contac);

                return (
                  <tr
                    key={row.id}
                    onClick={() => setActiveRowId(row.id)}
                    className={`transition-colors ${
                      checked
                        ? 'bg-indigo-50/75 dark:bg-indigo-950/40'
                        : focused
                        ? 'bg-slate-50 dark:bg-slate-800/60'
                        : 'hover:bg-slate-50/70 dark:hover:bg-slate-800/40'
                    }`}
                  >
                    {/* Checkbox */}
                    <td className="px-2.5 py-2 text-center" onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        disabled={!canSettle || !open}
                        checked={checked}
                        onChange={() => toggleSelectRow(row)}
                        className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer disabled:opacity-30"
                      />
                    </td>

                    {/* Direção no modo unificado */}
                    {tableType === 'UNIFIED' && (
                      <td className="px-2.5 py-2 whitespace-nowrap">
                        <span
                          className={`inline-flex px-2 py-0.5 rounded-full text-xs font-bold border ${
                            isRec
                              ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800'
                              : 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-800'
                          }`}
                        >
                          {isRec ? '+ CR' : '− CP'}
                        </span>
                      </td>
                    )}

                    {/* Filial */}
                    {!compact && (
                      <td className="px-2.5 py-2 whitespace-nowrap text-slate-600 dark:text-slate-300 max-w-[130px] truncate">
                        {row.filial_nome}
                      </td>
                    )}

                    {/* Vencimento */}
                    <td className="px-2.5 py-2 text-center font-mono whitespace-nowrap">
                      <div className="text-slate-800 dark:text-slate-200">{formatDateBR(row.data_vencimento)}</div>
                      {row.dias_atraso > 0 && (
                        <div className="text-xs font-semibold text-rose-600 dark:text-rose-400">
                          {row.dias_atraso}d atraso
                        </div>
                      )}
                    </td>

                    {/* Parceiro */}
                    <td className="px-2.5 py-2 max-w-[210px]">
                      <div className="flex items-center gap-1.5">
                        <span className="font-semibold text-slate-900 dark:text-slate-100 truncate" title={row.parceiro_nome}>
                          {row.parceiro_nome}
                        </span>
                        {row.tipo === 'PAGAR' && row.is_projection && (
                          <span className="px-1.5 rounded text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200 dark:bg-indigo-950/60 dark:text-indigo-300 shrink-0">
                            Proj
                          </span>
                        )}
                      </div>
                      <div className="text-xs text-slate-500 dark:text-slate-400 truncate">
                        {row.tipo === 'PAGAR' ? row.despesa || row.grupo_despesa : row.origem}
                      </div>
                    </td>

                    {/* Lançamento / NF / Duplicata */}
                    <td className="px-2.5 py-2 font-mono whitespace-nowrap">
                      <div className="text-slate-800 dark:text-slate-200 font-medium">
                        #{row.nro_lancamento}
                        {row.tipo === 'RECEBER' ? `/${row.cod_parcela}` : ''}
                      </div>
                      <div className="text-xs text-slate-400">
                        {row.nro_documento ? (isRec ? `NF ${row.nro_documento}` : `Dup ${row.nro_documento}`) : '—'}
                      </div>
                    </td>

                    {/* Valor Original / Líquido */}
                    <td
                      className={`px-2.5 py-2 text-right font-mono font-bold tabular-nums whitespace-nowrap ${
                        isRec ? 'text-emerald-700 dark:text-emerald-400' : 'text-rose-700 dark:text-rose-400'
                      }`}
                    >
                      {formatBRL(row.valor_liquido)}
                    </td>

                    {/* BANCO INLINE NO GRID */}
                    <td className="px-1.5 py-1.5 min-w-[145px]" onClick={(e) => e.stopPropagation()}>
                      {open ? (
                        <select
                          value={draft?.cod_banco || 0}
                          onChange={(e) => handleRowBankChange(row.id, Number(e.target.value))}
                          className={`w-full rounded-lg border px-2 py-1 text-[13px] bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/40 ${
                            bankMissing
                              ? 'border-amber-400 dark:border-amber-500'
                              : 'border-slate-200 dark:border-slate-700'
                          }`}
                        >
                          <option value={0}>Selecionar banco...</option>
                          {uniqueBanks.map((b) => (
                            <option key={b.cod_banco} value={b.cod_banco}>
                              {b.cod_banco} - {b.nome_banco}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <span className="text-xs text-slate-500 dark:text-slate-400 truncate block max-w-[145px]">
                          {row.banco_nome || (row.cod_banco ? `Banco ${row.cod_banco}` : '—')}
                        </span>
                      )}
                    </td>

                    {/* AGÊNCIA INLINE NO GRID */}
                    <td className="px-1.5 py-1.5 min-w-[105px]" onClick={(e) => e.stopPropagation()}>
                      {open ? (
                        <select
                          value={draft?.cod_agencia || 0}
                          disabled={!draft?.cod_banco}
                          onChange={(e) => handleRowAgencyChange(row.id, draft?.cod_banco || 0, Number(e.target.value))}
                          className={`w-full rounded-lg border px-2 py-1 text-[13px] bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/40 disabled:opacity-45 ${
                            bankMissing
                              ? 'border-amber-400 dark:border-amber-500'
                              : 'border-slate-200 dark:border-slate-700'
                          }`}
                        >
                          <option value={0}>Agência...</option>
                          {rowAgencies.map((a) => (
                            <option key={a.cod_agencia} value={a.cod_agencia}>
                              {a.cod_agencia} - {a.nome_agencia}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <span className="text-xs font-mono text-slate-500">{row.cod_agencia || '—'}</span>
                      )}
                    </td>

                    {/* CONTA INLINE NO GRID */}
                    <td className="px-1.5 py-1.5 min-w-[130px]" onClick={(e) => e.stopPropagation()}>
                      {open ? (
                        <select
                          value={draft?.cod_contac || 0}
                          disabled={!draft?.cod_agencia}
                          onChange={(e) =>
                            handleRowAccountChange(
                              row.id,
                              draft?.cod_banco || 0,
                              draft?.cod_agencia || 0,
                              Number(e.target.value)
                            )
                          }
                          className={`w-full rounded-lg border px-2 py-1 text-[13px] bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/40 disabled:opacity-45 ${
                            bankMissing
                              ? 'border-amber-400 dark:border-amber-500'
                              : 'border-slate-200 dark:border-slate-700'
                          }`}
                        >
                          <option value={0}>Conta...</option>
                          {rowAccounts.map((cc) => (
                            <option key={cc.cod_contac} value={cc.cod_contac}>
                              {cc.num_cc} {cc.nome_contac ? `(${cc.nome_contac})` : ''}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <span className="text-xs font-mono text-slate-500">{row.cod_contac || '—'}</span>
                      )}
                    </td>

                    {/* FORMA / DATA / VALOR BAIXA (nos modos expandidos) */}
                    {!compact && (
                      <>
                        <td className="px-1.5 py-1.5 min-w-[140px]" onClick={(e) => e.stopPropagation()}>
                          {open ? (
                            <select
                              value={draft?.cod_forma || 0}
                              onChange={(e) => updateRowDraft(row.id, { cod_forma: Number(e.target.value) })}
                              className="w-full rounded-lg border border-slate-200 dark:border-slate-700 px-2 py-1 text-[13px] bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/40"
                            >
                              <option value={0}>Forma...</option>
                              {options.payment_forms.map((fp) => (
                                <option key={fp.cod_forma} value={fp.cod_forma}>
                                  {fp.nom_forma}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <span className="text-xs text-slate-500 truncate block max-w-[140px]">{row.forma_pagto}</span>
                          )}
                        </td>

                        <td className="px-1.5 py-1.5 whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                          {open ? (
                            <input
                              type="date"
                              value={draft?.data_pagamento || batchDate || dateFrom}
                              onChange={(e) => updateRowDraft(row.id, { data_pagamento: e.target.value })}
                              className="rounded-lg border border-slate-200 dark:border-slate-700 px-2 py-1 text-[13px] font-mono bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/40"
                            />
                          ) : (
                            <span className="text-xs font-mono text-slate-500">{formatDateBR(row.data_pagamento)}</span>
                          )}
                        </td>

                        <td className="px-1.5 py-1.5 min-w-[120px]" onClick={(e) => e.stopPropagation()}>
                          {open ? (
                            <CurrencyInput
                              value={draft?.valor_pago ?? row.saldo_aberto}
                              onChangeValue={(v) => updateRowDraft(row.id, { valor_pago: v })}
                              prefixStr="R$ "
                              className="w-full rounded-lg border border-slate-200 dark:border-slate-700 px-2 py-1 text-[13px] font-mono font-semibold text-right bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500/40"
                            />
                          ) : (
                            <span className="font-mono text-xs text-emerald-700 dark:text-emerald-400 font-semibold block text-right">
                              {formatBRL(row.valor_pago)}
                            </span>
                          )}
                        </td>
                      </>
                    )}

                    {/* Status */}
                    <td className="px-2.5 py-2 text-center whitespace-nowrap">
                      <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-semibold border ${statusBadgeClass(row.status)}`}>
                        {row.status}
                      </span>
                    </td>

                    {/* Editar Direto (se usuário tiver privilégio) */}
                    {canEdit && (
                      <td className="px-2 py-2 text-center whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                        {open ? (
                          <button
                            type="button"
                            onClick={() => openEditModal(row)}
                            title={`Alterar lançamento #${row.nro_lancamento} direto no Horus`}
                            className="inline-flex items-center justify-center p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-indigo-50 hover:border-indigo-300 hover:text-indigo-700 dark:hover:bg-indigo-950/50 text-slate-600 dark:text-slate-300 transition"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                        ) : (
                          <span className="text-xs text-slate-300 dark:text-slate-700">—</span>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    );
  };

  // ── Estados de Carregamento / Erro Inicial ──
  if (contextLoading) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[60vh] gap-3 text-slate-500">
        <Loader2 className="h-8 w-8 animate-spin text-indigo-600" />
        <p className="text-sm font-medium">Conectando ao Financeiro do Dia (Horus Direct)...</p>
      </div>
    );
  }

  if (contextError || (context && !context.sql_configured)) {
    return (
      <div className="p-4 md:p-6 max-w-3xl mx-auto">
        <div className="rounded-2xl border border-amber-200 dark:border-amber-900 bg-amber-50/70 dark:bg-amber-950/30 p-6 flex items-start gap-4">
          <AlertTriangle className="h-6 w-6 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <h2 className="text-base font-bold text-amber-900 dark:text-amber-200">
              {contextError ? 'Não foi possível abrir o Financeiro do Dia' : 'Conexão Horus SQL Direct não configurada'}
            </h2>
            <p className="text-sm text-amber-800 dark:text-amber-300 mt-1">
              {contextError ||
                'Configure o servidor SQL Server do Horus nas configurações do Horus Direct para consultar e baixar Contas a Receber e Contas a Pagar.'}
            </p>
          </div>
        </div>
      </div>
    );
  }

  const todayIso = context?.today || dateFrom;
  const totalMov = filteredTotals.recTotal + filteredTotals.pagTotal;
  const recSharePct = totalMov > 0 ? Math.round((filteredTotals.recTotal / totalMov) * 100) : 50;
  const pagSharePct = totalMov > 0 ? 100 - recSharePct : 50;
  const atrasados = data?.summary.atrasados_anteriores || {
    receber_qtd: 0,
    receber_valor: 0,
    pagar_qtd: 0,
    pagar_valor: 0,
  };
  const batchAgencies = getAgenciesForBank(batchBanco);
  const batchAccounts = getAccountsForBankAgency(batchBanco, batchAgencia);

  return (
    <div className="min-h-screen bg-slate-50/80 dark:bg-slate-950 p-3 md:p-4 space-y-3.5">
      {/* ── Barra de Título + KPIs Compactos do Dia ── */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-indigo-600 text-white flex items-center justify-center shadow-sm shrink-0">
            <Wallet className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h1 className="text-base md:text-lg font-bold text-slate-900 dark:text-white tracking-tight">
                Financeiro do Dia — Receber &amp; Pagar (Horus Direct)
              </h1>
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200 dark:bg-indigo-950/60 dark:text-indigo-300 dark:border-indigo-800">
                <ShieldCheck className="h-3.5 w-3.5" />
                {canSettle && canEdit
                  ? 'Baixa + Edição'
                  : canSettle
                  ? 'Somente Baixa'
                  : canEdit
                  ? 'Somente Edição'
                  : 'Somente Leitura'}
              </span>
              {data?.meta?.elapsed_ms !== undefined && (
                <span className="px-2 py-0.5 rounded-full text-xs font-mono bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                  {data.meta.elapsed_ms}ms
                </span>
              )}
            </div>
            <p className="text-[13px] text-slate-500 dark:text-slate-400 capitalize">
              {dateFrom === dateTo ? formatWeekdayBR(dateFrom) : `${formatDateBR(dateFrom)} até ${formatDateBR(dateTo)}`}
              {' • '}Selecione Banco, Agência e Conta por lançamento diretamente no grid
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={handleExportXlsx}
            disabled={exporting || loading}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-[13px] font-semibold shadow-sm transition disabled:opacity-50"
          >
            {exporting ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileSpreadsheet className="h-4 w-4" />}
            Exportar Excel
          </button>
        </div>
      </div>

      {/* ── 4 KPIs Executivos ── */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-emerald-200/80 dark:border-emerald-900/60 px-4 py-3 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-emerald-700 dark:text-emerald-400">A Receber ({filteredTotals.recCount})</span>
            <ArrowDownCircle className="h-4 w-4 text-emerald-600" />
          </div>
          <div className="text-xl font-bold font-mono tabular-nums text-emerald-700 dark:text-emerald-300 mt-1">
            {formatBRL(filteredTotals.recTotal)}
          </div>
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400 mt-1">
            <span>Aberto: <strong className="font-mono text-amber-700 dark:text-amber-400">{formatBRL(filteredTotals.recAberto)}</strong></span>
            <span>Rec: <strong className="font-mono text-emerald-700 dark:text-emerald-400">{formatBRL(filteredTotals.recPago)}</strong></span>
          </div>
        </div>

        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-rose-200/80 dark:border-rose-900/60 px-4 py-3 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-rose-700 dark:text-rose-400">A Pagar ({filteredTotals.pagCount})</span>
            <ArrowUpCircle className="h-4 w-4 text-rose-600" />
          </div>
          <div className="text-xl font-bold font-mono tabular-nums text-rose-700 dark:text-rose-300 mt-1">
            {formatBRL(filteredTotals.pagTotal)}
          </div>
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400 mt-1">
            <span>Aberto: <strong className="font-mono text-rose-700 dark:text-rose-400">{formatBRL(filteredTotals.pagAberto)}</strong></span>
            <span>Pago: <strong className="font-mono text-emerald-700 dark:text-emerald-400">{formatBRL(filteredTotals.pagPago)}</strong></span>
          </div>
        </div>

        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 px-4 py-3 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-slate-600 dark:text-slate-400">Saldo do Dia (CR − CP)</span>
            <Scale className="h-4 w-4 text-indigo-600" />
          </div>
          <div
            className={`text-xl font-bold font-mono tabular-nums mt-1 ${
              filteredTotals.saldoTotal >= 0 ? 'text-emerald-700 dark:text-emerald-300' : 'text-rose-700 dark:text-rose-300'
            }`}
          >
            {filteredTotals.saldoTotal >= 0 ? '+' : ''}
            {formatBRL(filteredTotals.saldoTotal)}
          </div>
          <div className="mt-1.5 h-1.5 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden flex">
            <div className="bg-emerald-500 h-full" style={{ width: `${recSharePct}%` }} />
            <div className="bg-rose-500 h-full" style={{ width: `${pagSharePct}%` }} />
          </div>
        </div>

        <div
          className={`rounded-2xl border px-4 py-3 shadow-sm flex flex-col justify-between ${
            includeOverdue
              ? 'bg-amber-50/90 dark:bg-amber-950/30 border-amber-300 dark:border-amber-700'
              : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800'
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-amber-700 dark:text-amber-400">Vencidos Anteriores</span>
            <Clock className="h-4 w-4 text-amber-600" />
          </div>
          <div className="text-xs flex items-center justify-between mt-1">
            <span>CR ({atrasados.receber_qtd}): <strong className="font-mono text-emerald-700 dark:text-emerald-400">{formatBRL(atrasados.receber_valor)}</strong></span>
            <span>CP ({atrasados.pagar_qtd}): <strong className="font-mono text-rose-700 dark:text-rose-400">{formatBRL(atrasados.pagar_valor)}</strong></span>
          </div>
          <button
            type="button"
            onClick={() => setIncludeOverdue((v) => !v)}
            className={`mt-1.5 w-full py-1 px-2.5 rounded-lg text-xs font-semibold border transition ${
              includeOverdue
                ? 'bg-amber-600 text-white border-amber-600'
                : 'bg-amber-50 dark:bg-amber-950/40 text-amber-800 dark:text-amber-300 border-amber-200 dark:border-amber-800 hover:bg-amber-100'
            }`}
          >
            {includeOverdue ? 'Ocultar atrasados do grid' : 'Incluir atrasados no grid'}
          </button>
        </div>
      </div>

      {/* ── Painel de Filtros Estilo Front Access Moderno (2 Blocos) ── */}
      <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-4 shadow-sm">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {/* Bloco Esquerdo (5 cols): Filial, Período de Vencimento e Ordenação */}
          <div className="lg:col-span-5 space-y-2.5 lg:pr-4 lg:border-r border-slate-100 dark:border-slate-800">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Empresa / Filial
                </label>
                <select
                  value={selectedBranchId}
                  onChange={(e) => setSelectedBranchId(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-medium text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
                >
                  <option value="ALL">(TODAS AS FILIAIS)</option>
                  {context?.branches.map((b) => (
                    <option key={b.id} value={String(b.id)}>
                      {b.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Critério &amp; Status
                </label>
                <div className="grid grid-cols-2 gap-1.5">
                  <select
                    value={dateBasis}
                    onChange={(e) => setDateBasis(e.target.value as any)}
                    className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2 py-1.5 text-[13px] font-medium text-slate-800 dark:text-slate-100"
                  >
                    <option value="VENCIMENTO">Vencimento</option>
                    <option value="CAIXA">Fluxo Caixa</option>
                    <option value="PAGAMENTO">Liquidados</option>
                  </select>
                  <select
                    value={statusFilter}
                    onChange={(e) => setStatusFilter(e.target.value as any)}
                    className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2 py-1.5 text-[13px] font-medium text-slate-800 dark:text-slate-100"
                  >
                    <option value="TODOS">Todos</option>
                    <option value="ABERTO">Em Aberto</option>
                    <option value="PAGO">Baixados</option>
                  </select>
                </div>
              </div>
            </div>

            {/* Período De / À + Atalhos de Dia */}
            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="text-xs font-semibold text-slate-600 dark:text-slate-400">
                  Período de Data
                </label>
                <div className="inline-flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => { setDateFrom(todayIso); setDateTo(todayIso); }}
                    className={`px-2 py-0.5 rounded-md text-xs font-semibold transition ${
                      dateFrom === todayIso && dateTo === todayIso
                        ? 'bg-indigo-600 text-white'
                        : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200'
                    }`}
                  >
                    Hoje
                  </button>
                  <button
                    type="button"
                    onClick={() => { const t = shiftIsoDate(todayIso, 1); setDateFrom(t); setDateTo(t); }}
                    className="px-2 py-0.5 rounded-md text-xs font-semibold bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200"
                  >
                    Amanhã
                  </button>
                  <button
                    type="button"
                    onClick={() => { const [ws, we] = getWeekBounds(todayIso); setDateFrom(ws); setDateTo(we); }}
                    className="px-2 py-0.5 rounded-md text-xs font-semibold bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200"
                  >
                    Semana
                  </button>
                  <button
                    type="button"
                    onClick={() => { const [ms, me] = getMonthBounds(todayIso); setDateFrom(ms); setDateTo(me); }}
                    className="px-2 py-0.5 rounded-md text-xs font-semibold bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200"
                  >
                    Mês
                  </button>
                </div>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => handleShiftDay(-1)}
                  title="Dia anterior"
                  className="p-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 hover:bg-slate-100 text-slate-600 dark:text-slate-300"
                >
                  <ChevronLeft className="h-4 w-4" />
                </button>
                <input
                  type="date"
                  value={dateFrom}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (!v) return;
                    setDateFrom(v);
                    if (v > dateTo) setDateTo(v);
                  }}
                  className="flex-1 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-mono font-semibold text-slate-800 dark:text-slate-100"
                />
                <span className="text-xs font-semibold text-slate-400">à</span>
                <input
                  type="date"
                  value={dateTo}
                  min={dateFrom}
                  onChange={(e) => e.target.value && setDateTo(e.target.value)}
                  className="flex-1 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-mono font-semibold text-slate-800 dark:text-slate-100"
                />
                <button
                  type="button"
                  onClick={() => handleShiftDay(1)}
                  title="Próximo dia"
                  className="p-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 hover:bg-slate-100 text-slate-600 dark:text-slate-300"
                >
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Ordenar grid por (Radio pills estilo Access) */}
            <div className="flex flex-wrap items-center gap-2 pt-0.5">
              <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">Ordenar grid por:</span>
              {(
                [
                  ['vencimento', 'Data Vencimento'],
                  ['documento', 'Nº Nota / Dup.'],
                  ['lancamento', 'Nº Lançto'],
                  ['valor', 'Maior Valor'],
                ] as const
              ).map(([key, label]) => (
                <label
                  key={key}
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold cursor-pointer border transition ${
                    sortField === key
                      ? 'bg-indigo-50 text-indigo-700 border-indigo-300 dark:bg-indigo-950/60 dark:text-indigo-300 dark:border-indigo-700'
                      : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:bg-slate-50'
                  }`}
                >
                  <input
                    type="radio"
                    name="sortField"
                    checked={sortField === key}
                    onChange={() => setSortField(key)}
                    className="sr-only"
                  />
                  {label}
                </label>
              ))}
            </div>
          </div>

          {/* Bloco Direito (7 cols): "Buscar por" */}
          <div className="lg:col-span-7 space-y-2.5">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Fornecedor / Cliente (Ctrl+K)
                </label>
                <div className="relative">
                  <Search className="h-4 w-4 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                  <input
                    ref={searchInputRef}
                    type="text"
                    value={partnerSearch}
                    onChange={(e) => setPartnerSearch(e.target.value)}
                    placeholder="Nome, CNPJ/CPF ou observação..."
                    className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 pl-8 pr-7 py-1.5 text-[13px] text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
                  />
                  {partnerSearch && (
                    <button
                      type="button"
                      onClick={() => setPartnerSearch('')}
                      className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Forma de Pagamento
                </label>
                <select
                  value={formFilter}
                  onChange={(e) => setFormFilter(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-medium text-slate-800 dark:text-slate-100"
                >
                  <option value="ALL">(TODAS AS FORMAS)</option>
                  {options.payment_forms.map((fp) => (
                    <option key={fp.cod_forma} value={String(fp.cod_forma)}>
                      {fp.nom_forma}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Grupo Desp. (Contas a Pagar)
                </label>
                <select
                  value={groupFilter}
                  onChange={(e) => {
                    setGroupFilter(e.target.value);
                    setExpenseFilter('ALL');
                  }}
                  className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-medium text-slate-800 dark:text-slate-100"
                >
                  <option value="ALL">(TODOS OS GRUPOS)</option>
                  {options.expense_groups.map((g) => (
                    <option key={g.cod_grup_desp} value={String(g.cod_grup_desp)}>
                      {g.nom_grup_desp}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Despesa (Contas a Pagar)
                </label>
                <select
                  value={expenseFilter}
                  onChange={(e) => setExpenseFilter(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-medium text-slate-800 dark:text-slate-100"
                >
                  <option value="ALL">(TODAS AS DESPESAS)</option>
                  {filteredExpensesByGroup.map((d) => (
                    <option key={d.cod_despesa} value={String(d.cod_despesa)}>
                      {d.nom_despesa}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 items-end">
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Nº Duplic. / NF
                </label>
                <input
                  type="text"
                  value={docFilter}
                  onChange={(e) => setDocFilter(e.target.value)}
                  placeholder="Ex: 12345"
                  className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-mono text-slate-800 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Nº Lançto.
                </label>
                <input
                  type="text"
                  value={lanctoFilter}
                  onChange={(e) => setLanctoFilter(e.target.value.replace(/\D/g, ''))}
                  placeholder="0"
                  className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-mono text-slate-800 dark:text-slate-100"
                />
              </div>
              <label className="inline-flex items-center gap-2 py-2 px-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={includeProjections}
                  onChange={(e) => setIncludeProjections(e.target.checked)}
                  className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                />
                <span className="text-xs font-semibold text-slate-700 dark:text-slate-200">Projeções</span>
              </label>
              <button
                type="button"
                onClick={fetchOverview}
                disabled={loading}
                className="inline-flex items-center justify-center gap-1.5 py-2 px-3 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-semibold shadow-sm transition disabled:opacity-50"
              >
                <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
                Buscar
              </button>
            </div>
          </div>
        </div>
      </div>

      {loadError && (
        <div className="rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 px-4 py-3 text-[13px] text-rose-800 dark:text-rose-200 flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{loadError}</span>
        </div>
      )}

      {/* ── Abas Principais Estilo Access Moderno ── */}
      <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
        <div className="px-3 pt-2.5 bg-slate-50/80 dark:bg-slate-800/60 border-b border-slate-200 dark:border-slate-700 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1">
            {(
              [
                ['split', 'Lado a Lado (Receber × Pagar)', Columns2, 'Alt+1'],
                ['payables', `Baixa Contas a Pagar (${filteredTotals.pagCount})`, ArrowUpCircle, 'Alt+2'],
                ['receivables', `Baixa Contas a Receber (${filteredTotals.recCount})`, ArrowDownCircle, 'Alt+3'],
                ['unified', `Extrato Unificado (${filteredTotals.recCount + filteredTotals.pagCount})`, List, 'Alt+4'],
                ['summary', 'Resumos Gerenciais', PieChart, 'Alt+5'],
                ['audit', 'Histórico de Alterações', History, 'Alt+6'],
              ] as const
            ).map(([id, label, Icon, hotkey]) => {
              const active = viewMode === id;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => setViewMode(id)}
                  title={`Atalho: ${hotkey}`}
                  className={`inline-flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-t-xl border-x border-t transition -mb-px ${
                    active
                      ? 'bg-white dark:bg-slate-900 text-indigo-700 dark:text-indigo-300 border-slate-200 dark:border-slate-700'
                      : 'bg-transparent text-slate-600 dark:text-slate-400 border-transparent hover:text-slate-900 dark:hover:text-slate-200'
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {label}
                </button>
              );
            })}
          </div>

          {selectionStats.count > 0 && (
            <div className="pb-1.5 flex items-center gap-2 text-xs">
              <span className="px-2.5 py-1 rounded-full bg-indigo-600 text-white font-bold">
                {selectionStats.count} selecionado(s) • {formatBRL(selectionStats.totalPago)}
              </span>
              <button
                type="button"
                onClick={() => setSelectedIds(new Set())}
                className="text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 font-semibold"
              >
                Limpar seleção
              </button>
            </div>
          )}
        </div>

        {/* Conteúdo das Abas */}
        {loading && !data ? (
          <div className="p-12 flex flex-col items-center justify-center gap-3 text-slate-500">
            <Loader2 className="h-7 w-7 animate-spin text-indigo-600" />
            <p className="text-sm font-medium">Carregando lançamentos do Horus ERP...</p>
          </div>
        ) : viewMode === 'split' ? (
          <div className="grid grid-cols-1 2xl:grid-cols-2 divide-y 2xl:divide-y-0 2xl:divide-x divide-slate-200 dark:divide-slate-800">
            <div>
              <div className="px-4 py-2.5 bg-emerald-50/60 dark:bg-emerald-950/25 border-b border-emerald-100 dark:border-emerald-900/40 flex items-center justify-between">
                <span className="text-xs font-bold uppercase text-emerald-800 dark:text-emerald-300 flex items-center gap-1.5">
                  <ArrowDownCircle className="h-4 w-4" />
                  Contas a Receber ({filteredReceivables.length})
                </span>
                <span className="text-[13px] font-bold font-mono text-emerald-700 dark:text-emerald-300">
                  {formatBRL(filteredTotals.recTotal)}
                </span>
              </div>
              {renderOperationalTable(filteredReceivables, 'RECEBER', true)}
            </div>
            <div>
              <div className="px-4 py-2.5 bg-rose-50/60 dark:bg-rose-950/25 border-b border-rose-100 dark:border-rose-900/40 flex items-center justify-between">
                <span className="text-xs font-bold uppercase text-rose-800 dark:text-rose-300 flex items-center gap-1.5">
                  <ArrowUpCircle className="h-4 w-4" />
                  Contas a Pagar ({filteredPayables.length})
                </span>
                <span className="text-[13px] font-bold font-mono text-rose-700 dark:text-rose-300">
                  {formatBRL(filteredTotals.pagTotal)}
                </span>
              </div>
              {renderOperationalTable(filteredPayables, 'PAGAR', true)}
            </div>
          </div>
        ) : viewMode === 'payables' ? (
          renderOperationalTable(filteredPayables, 'PAGAR', false)
        ) : viewMode === 'receivables' ? (
          renderOperationalTable(filteredReceivables, 'RECEBER', false)
        ) : viewMode === 'unified' ? (
          renderOperationalTable(unifiedRows, 'UNIFIED', false)
        ) : viewMode === 'audit' ? (
          /* ABA HISTÓRICO DE ALTERAÇÕES & BAIXAS (AUDITORIA POSTGRESQL) */
          <div className="p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={auditTypeFilter}
                  onChange={(e) => setAuditTypeFilter(e.target.value as any)}
                  className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-1.5 text-[13px] font-medium"
                >
                  <option value="ALL">Tipo: Todos (CR + CP)</option>
                  <option value="PAGAR">Contas a Pagar</option>
                  <option value="RECEBER">Contas a Receber</option>
                </select>
                <select
                  value={auditActionFilter}
                  onChange={(e) => setAuditActionFilter(e.target.value as any)}
                  className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-1.5 text-[13px] font-medium"
                >
                  <option value="ALL">Ação: Todas</option>
                  <option value="EDIT">Somente Alterações</option>
                  <option value="SETTLE">Somente Baixas</option>
                </select>
                <div className="relative">
                  <Search className="h-4 w-4 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                  <input
                    type="text"
                    value={auditSearch}
                    onChange={(e) => setAuditSearch(e.target.value)}
                    placeholder="Operador, parceiro, doc ou motivo..."
                    className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 pl-8 pr-3 py-1.5 text-[13px] w-64"
                  />
                </div>
              </div>
              <button
                type="button"
                onClick={fetchAudit}
                disabled={auditLoading}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-50 text-[13px] font-semibold"
              >
                <RefreshCw className={`h-4 w-4 ${auditLoading ? 'animate-spin' : ''}`} />
                Atualizar Histórico
              </button>
            </div>

            <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
              <table className="w-full text-left border-collapse text-[13px]">
                <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-xs">
                  <tr>
                    <th className="px-3 py-2.5">Data / Hora (BRT)</th>
                    <th className="px-3 py-2.5">Operador</th>
                    <th className="px-3 py-2.5 text-center">Ação</th>
                    <th className="px-3 py-2.5">Título / Parceiro</th>
                    <th className="px-3 py-2.5">Alterações (De → Para)</th>
                    <th className="px-3 py-2.5">Motivo / Obs.</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {auditLoading ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-10 text-center text-slate-400">
                        <Loader2 className="h-5 w-5 animate-spin inline mr-2 text-indigo-600" />
                        Carregando histórico de auditoria...
                      </td>
                    </tr>
                  ) : auditItems.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-10 text-center text-slate-400">
                        Nenhuma alteração ou baixa registrada ainda para os filtros selecionados.
                      </td>
                    </tr>
                  ) : (
                    auditItems.map((entry) => (
                      <tr key={entry.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40 align-top">
                        <td className="px-3 py-2.5 font-mono text-xs whitespace-nowrap text-slate-600 dark:text-slate-300">
                          {entry.created_at_br}
                        </td>
                        <td className="px-3 py-2.5 whitespace-nowrap">
                          <div className="font-semibold text-slate-900 dark:text-slate-100">{entry.user_name}</div>
                          {entry.user_email && <div className="text-xs text-slate-400">{entry.user_email}</div>}
                        </td>
                        <td className="px-3 py-2.5 text-center whitespace-nowrap">
                          <span
                            className={`inline-flex px-2 py-0.5 rounded-full text-xs font-bold border ${
                              entry.action === 'SETTLE'
                                ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300'
                                : 'bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-950/50 dark:text-indigo-300'
                            }`}
                          >
                            {entry.action === 'SETTLE' ? 'BAIXA' : 'ALTERAÇÃO'}
                          </span>
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="font-mono font-semibold text-slate-800 dark:text-slate-100">
                            {entry.tipo === 'PAGAR' ? 'CP' : 'CR'} #{entry.nro_lancamento}
                            {entry.tipo === 'RECEBER' ? `/${entry.cod_parcela}` : ''}
                            {entry.nro_documento ? ` • Doc ${entry.nro_documento}` : ''}
                          </div>
                          <div className="text-xs text-slate-500 dark:text-slate-400 truncate max-w-[240px]">
                            {entry.parceiro_nome || '—'}
                          </div>
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="flex flex-wrap gap-1.5">
                            {(entry.changes || []).map((c, idx) => (
                              <span
                                key={idx}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-xs text-slate-700 dark:text-slate-200 border border-slate-200/80 dark:border-slate-700"
                              >
                                <strong className="text-slate-900 dark:text-white">{c.label}:</strong>
                                <span className="line-through text-slate-400 font-mono">
                                  {c.from === null || c.from === '' ? '—' : String(c.from)}
                                </span>
                                <span>→</span>
                                <span className="font-mono font-semibold text-indigo-700 dark:text-indigo-300">
                                  {c.to === null || c.to === '' ? '—' : String(c.to)}
                                </span>
                              </span>
                            ))}
                          </div>
                        </td>
                        <td className="px-3 py-2.5 text-xs text-slate-600 dark:text-slate-300 max-w-[220px] break-words">
                          {entry.reason || '—'}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        ) : (
          /* RESUMOS */
          data && (
            <div className="p-4 grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden lg:col-span-2">
                <div className="px-4 py-2.5 bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-xs font-bold uppercase text-slate-700 dark:text-slate-200">
                  Por Forma de Pagamento
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-[13px]">
                    <thead className="bg-slate-50/70 dark:bg-slate-800/70 border-b border-slate-200 dark:border-slate-700 text-xs">
                      <tr>
                        <th className="px-4 py-2">Forma</th>
                        <th className="px-4 py-2 text-right">A Receber</th>
                        <th className="px-4 py-2 text-center">Qtd CR</th>
                        <th className="px-4 py-2 text-right">A Pagar</th>
                        <th className="px-4 py-2 text-center">Qtd CP</th>
                        <th className="px-4 py-2 text-right">Saldo</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                      {data.by_payment_method.map((pm) => (
                        <tr key={pm.forma_pagto}>
                          <td className="px-4 py-2 font-semibold">{pm.forma_pagto}</td>
                          <td className="px-4 py-2 text-right font-mono text-emerald-700 dark:text-emerald-400">{formatBRL(pm.receber_total)}</td>
                          <td className="px-4 py-2 text-center font-mono">{pm.receber_qtd}</td>
                          <td className="px-4 py-2 text-right font-mono text-rose-700 dark:text-rose-400">{formatBRL(pm.pagar_total)}</td>
                          <td className="px-4 py-2 text-center font-mono">{pm.pagar_qtd}</td>
                          <td className={`px-4 py-2 text-right font-mono font-bold ${pm.saldo_liquido >= 0 ? 'text-emerald-700 dark:text-emerald-300' : 'text-rose-700 dark:text-rose-300'}`}>
                            {formatBRL(pm.saldo_liquido)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden">
                <div className="px-4 py-2.5 bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-xs font-bold uppercase text-slate-700 dark:text-slate-200">
                  Posição por Filial
                </div>
                <table className="w-full text-left border-collapse text-[13px]">
                  <thead className="bg-slate-50/70 dark:bg-slate-800/70 border-b border-slate-200 dark:border-slate-700 text-xs">
                    <tr>
                      <th className="px-3 py-2">Filial</th>
                      <th className="px-3 py-2 text-right">Receber</th>
                      <th className="px-3 py-2 text-right">Pagar</th>
                      <th className="px-3 py-2 text-right">Saldo</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {data.by_branch.map((b) => (
                      <tr key={b.filial_nome}>
                        <td className="px-3 py-2 font-semibold">{b.filial_nome}</td>
                        <td className="px-3 py-2 text-right font-mono text-emerald-700 dark:text-emerald-400">{formatBRL(b.receber_total)}</td>
                        <td className="px-3 py-2 text-right font-mono text-rose-700 dark:text-rose-400">{formatBRL(b.pagar_total)}</td>
                        <td className={`px-3 py-2 text-right font-mono font-bold ${b.saldo_liquido >= 0 ? 'text-emerald-700' : 'text-rose-700'}`}>
                          {formatBRL(b.saldo_liquido)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden">
                <div className="px-4 py-2.5 bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-xs font-bold uppercase text-slate-700 dark:text-slate-200">
                  A Pagar por Grupo de Despesa
                </div>
                <table className="w-full text-left border-collapse text-[13px]">
                  <thead className="bg-slate-50/70 dark:bg-slate-800/70 border-b border-slate-200 dark:border-slate-700 text-xs">
                    <tr>
                      <th className="px-3 py-2">Grupo</th>
                      <th className="px-3 py-2 text-center">Qtd</th>
                      <th className="px-3 py-2 text-right">Aberto</th>
                      <th className="px-3 py-2 text-right">Total</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {data.by_expense_group.map((eg) => (
                      <tr key={eg.grupo_despesa}>
                        <td className="px-3 py-2 font-semibold">{eg.grupo_despesa}</td>
                        <td className="px-3 py-2 text-center font-mono">{eg.qtd}</td>
                        <td className="px-3 py-2 text-right font-mono text-rose-700 dark:text-rose-400">{formatBRL(eg.aberto)}</td>
                        <td className="px-3 py-2 text-right font-mono font-bold">{formatBRL(eg.total)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )
        )}
      </div>

      {/* ── Painel Inferior Estilo Access Moderno ("Informações de Pagamento / Baixa") ── */}
      {viewMode !== 'summary' && viewMode !== 'audit' && (
        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
          <div className="px-4 pt-2 bg-slate-50 dark:bg-slate-800/70 border-b border-slate-200 dark:border-slate-700 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1">
              {(
                [
                  ['pagamento', 'Informações de Pagamento / Baixa em Lote'],
                  ['observacoes', 'Observações & Obs. a Inserir'],
                  ['distribuicao', 'Centro de Custos & Linha Digitável'],
                ] as const
              ).map(([tabKey, tabLabel]) => (
                <button
                  key={tabKey}
                  type="button"
                  onClick={() => setFooterTab(tabKey)}
                  className={`px-3 py-1.5 text-xs font-bold rounded-t-lg border-x border-t transition -mb-px ${
                    footerTab === tabKey
                      ? 'bg-white dark:bg-slate-900 text-indigo-700 dark:text-indigo-300 border-slate-200 dark:border-slate-700'
                      : 'border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400'
                  }`}
                >
                  {tabLabel}
                </button>
              ))}
            </div>

            {activeRow && (
              <div className="pb-1.5 flex items-center gap-2">
                <span className="text-xs text-slate-500 dark:text-slate-400 truncate max-w-sm">
                  Foco: <strong className="text-slate-800 dark:text-slate-200">#{activeRow.nro_lancamento} — {activeRow.parceiro_nome}</strong>
                </span>
                {canEdit && isRowOpen(activeRow) && (
                  <button
                    type="button"
                    onClick={() => openEditModal(activeRow)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-indigo-50 hover:bg-indigo-100 dark:bg-indigo-950/50 text-indigo-700 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800 text-xs font-semibold transition"
                  >
                    <Pencil className="h-3 w-3" />
                    Alterar Lançamento
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="p-4">
            {footerTab === 'pagamento' && !canSettle ? (
              <div className="rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50/70 dark:bg-amber-950/30 px-4 py-3 text-[13px] text-amber-800 dark:text-amber-200 flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 shrink-0" />
                <span>
                  Seu usuário está em modo <strong>consulta</strong> para baixas. Para executar baixas no Horus, solicite ao administrador o privilégio <strong>Financeiro do Dia — Baixar Títulos</strong> em <em>Empresas → Usuários</em>.
                </span>
              </div>
            ) : footerTab === 'pagamento' && (
              <div className="space-y-3.5">
                <div className="grid grid-cols-1 md:grid-cols-12 gap-3 items-end">
                  {/* Data Pagto + Forma Pagto */}
                  <div className="md:col-span-2">
                    <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                      Data Pagto / Rec.
                    </label>
                    <input
                      type="date"
                      value={batchDate}
                      onChange={(e) => setBatchDate(e.target.value)}
                      className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-mono font-semibold text-slate-800 dark:text-slate-100"
                    />
                  </div>

                  <div className="md:col-span-2">
                    <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                      Forma Pagto (Lote)
                    </label>
                    <select
                      value={batchForma}
                      onChange={(e) => setBatchForma(Number(e.target.value))}
                      className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-medium text-slate-800 dark:text-slate-100"
                    >
                      <option value={0}>Manter a do título</option>
                      {options.payment_forms.map((fp) => (
                        <option key={fp.cod_forma} value={fp.cod_forma}>
                          {fp.nom_forma}
                        </option>
                      ))}
                    </select>
                  </div>

                  {/* Banco / Agência / Conta em cascata */}
                  <div className="md:col-span-3">
                    <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                      Banco (Aplicar em Lote)
                    </label>
                    <select
                      value={batchBanco}
                      onChange={(e) => handleBatchBankChange(Number(e.target.value))}
                      className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-medium text-slate-800 dark:text-slate-100"
                    >
                      <option value={0}>Selecionar banco...</option>
                      {uniqueBanks.map((b) => (
                        <option key={b.cod_banco} value={b.cod_banco}>
                          {b.cod_banco} - {b.nome_banco}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="md:col-span-2">
                    <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                      Agência
                    </label>
                    <select
                      value={batchAgencia}
                      disabled={!batchBanco}
                      onChange={(e) => handleBatchAgencyChange(Number(e.target.value))}
                      className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-medium text-slate-800 dark:text-slate-100 disabled:opacity-45"
                    >
                      <option value={0}>Agência...</option>
                      {batchAgencies.map((a) => (
                        <option key={a.cod_agencia} value={a.cod_agencia}>
                          {a.cod_agencia} - {a.nome_agencia}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="md:col-span-3">
                    <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                      Conta Corrente
                    </label>
                    <select
                      value={batchConta}
                      disabled={!batchAgencia}
                      onChange={(e) => setBatchConta(Number(e.target.value))}
                      className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-medium text-slate-800 dark:text-slate-100 disabled:opacity-45"
                    >
                      <option value={0}>Conta...</option>
                      {batchAccounts.map((cc) => (
                        <option key={cc.cod_contac} value={cc.cod_contac}>
                          {cc.num_cc} {cc.nome_contac ? `— ${cc.nome_contac}` : ''}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {/* Linha de Ação + Resumo Financeiro da Baixa */}
                <div className="pt-3 border-t border-slate-100 dark:border-slate-800 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      type="button"
                      onClick={handleApplyBatchToSelected}
                      disabled={selectedIds.size === 0}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-indigo-200 dark:border-indigo-800 bg-indigo-50/80 dark:bg-indigo-950/40 hover:bg-indigo-100 text-indigo-700 dark:text-indigo-300 text-[13px] font-semibold transition disabled:opacity-40"
                    >
                      <Sparkles className="h-4 w-4" />
                      Aplicar aos Selecionados no Grid ({selectionStats.count})
                    </button>

                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold text-slate-500">Desp. Cartório:</span>
                      <CurrencyInput
                        value={batchDespCartorio}
                        onChangeValue={setBatchDespCartorio}
                        prefixStr="R$ "
                        className="w-28 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5 text-[13px] font-mono text-right"
                      />
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-4">
                    <div className="text-right">
                      <div className="text-xs text-slate-500 dark:text-slate-400">
                        Cobrado: <strong className="font-mono text-slate-700 dark:text-slate-200">{formatBRL(selectionStats.totalCobrado)}</strong>
                      </div>
                      <div className="text-sm font-bold font-mono text-indigo-700 dark:text-indigo-300">
                        Total Baixa: {formatBRL(selectionStats.totalPago)}
                      </div>
                    </div>

                    <button
                      type="button"
                      disabled={selectionStats.count === 0}
                      onClick={() => {
                        if (!selectionStats.ready) {
                          toast.warning(
                            `Falta preencher Banco/Agência/Conta (${selectionStats.missingBankCount}) ou Forma (${selectionStats.missingFormCount}) nos itens selecionados. Use o seletor no grid ou clique em "Aplicar aos Selecionados".`
                          );
                          return;
                        }
                        setConfirmOpen(true);
                      }}
                      className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-bold shadow-sm transition disabled:opacity-40"
                    >
                      <CheckCircle2 className="h-4 w-4" />
                      Confirmar Baixa ({selectionStats.count})
                    </button>
                  </div>
                </div>
              </div>
            )}

            {footerTab === 'observacoes' && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-[13px]">
                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Observação Atual do Título em Foco
                  </label>
                  <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/70 p-3 min-h-[76px] text-slate-700 dark:text-slate-200 whitespace-pre-wrap">
                    {activeRow?.observacao || 'Sem observações registradas no Horus.'}
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Observação a Inserir na Baixa (gravada em CAIXA ALTA)
                  </label>
                  <textarea
                    rows={3}
                    value={batchObsAppend}
                    onChange={(e) => setBatchObsAppend(e.target.value)}
                    placeholder="EX: PAGO VIA PIX ITAÚ CONFORME COMPROVANTE DO DIA"
                    className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-2.5 text-[13px] uppercase text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
                  />
                </div>
              </div>
            )}

            {footerTab === 'distribuicao' && (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-[13px]">
                {activeRow ? (
                  <>
                    <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800/60 p-3 space-y-1">
                      <div className="text-xs font-bold text-slate-500 uppercase">Classificação</div>
                      {activeRow.tipo === 'PAGAR' ? (
                        <>
                          <div><strong>Grupo:</strong> {activeRow.grupo_despesa}</div>
                          <div><strong>Despesa:</strong> {activeRow.despesa || '—'}</div>
                          <div><strong>Depto:</strong> {activeRow.departamento || '—'}</div>
                          <div><strong>Centro Custo:</strong> {activeRow.centro_custo || '—'}</div>
                        </>
                      ) : (
                        <>
                          <div><strong>Origem:</strong> {activeRow.origem}</div>
                          <div><strong>Pedido:</strong> {activeRow.cod_pedido || '—'}</div>
                          <div><strong>Borderô:</strong> {activeRow.cod_bordero || '—'}</div>
                        </>
                      )}
                    </div>
                    <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800/60 p-3 space-y-1">
                      <div className="text-xs font-bold text-slate-500 uppercase">Datas &amp; Documento</div>
                      <div><strong>Emissão:</strong> {formatDateBR(activeRow.data_emissao)}</div>
                      <div><strong>Vencimento:</strong> {formatDateBR(activeRow.data_vencimento)}</div>
                      <div><strong>Pagamento:</strong> {formatDateBR(activeRow.data_pagamento)}</div>
                      <div><strong>CNPJ/CPF:</strong> <span className="font-mono">{activeRow.parceiro_documento || '—'}</span></div>
                    </div>
                    <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800/60 p-3 space-y-1.5">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold text-slate-500 uppercase">Linha Digitável</span>
                        {activeRow.tipo === 'PAGAR' && activeRow.linha_digitavel && (
                          <button
                            type="button"
                            onClick={() => copyText(activeRow.linha_digitavel, 'Linha digitável')}
                            className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 hover:underline"
                          >
                            <Copy className="h-3.5 w-3.5" />
                            Copiar
                          </button>
                        )}
                      </div>
                      <p className="font-mono text-xs break-all text-slate-700 dark:text-slate-200">
                        {activeRow.tipo === 'PAGAR' && activeRow.linha_digitavel
                          ? activeRow.linha_digitavel
                          : 'Não informada neste lançamento.'}
                      </p>
                    </div>
                  </>
                ) : (
                  <p className="text-slate-400">Clique em qualquer lançamento na grade acima para visualizar sua distribuição.</p>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ── Modal de Confirmação Segura de Baixa no Horus ERP ── */}
      {confirmOpen && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4"
          onClick={() => !settling && setConfirmOpen(false)}
        >
          <div
            className="w-full max-w-3xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-2xl overflow-hidden flex flex-col max-h-[85vh]"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-4 bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-700 flex items-center justify-between">
              <div>
                <h3 className="text-base font-bold text-slate-900 dark:text-white">
                  Confirmar Baixa no Horus ERP ({selectionStats.count} lançamento{selectionStats.count > 1 ? 's' : ''})
                </h3>
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                  Revise o Banco, Agência, Conta Corrente e Valor de cada título antes de gravar no Horus (BLANCTOS).
                </p>
              </div>
              <button
                type="button"
                disabled={settling}
                onClick={() => setConfirmOpen(false)}
                className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-200/70 dark:hover:bg-slate-700"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="overflow-y-auto p-4 flex-1">
              <table className="w-full text-left border-collapse text-[13px]">
                <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-xs">
                  <tr>
                    <th className="px-2.5 py-2">Tipo</th>
                    <th className="px-2.5 py-2">Lançto / Parceiro</th>
                    <th className="px-2.5 py-2">Banco / Agência / Conta</th>
                    <th className="px-2.5 py-2 text-center">Data</th>
                    <th className="px-2.5 py-2 text-right">Valor</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {selectionStats.rows.map((row) => {
                    const d = rowDrafts[row.id];
                    const acc = d ? findBankAccount(d.cod_banco, d.cod_agencia, d.cod_contac) : undefined;
                    return (
                      <tr key={row.id}>
                        <td className="px-2.5 py-2">
                          <span className={`px-2 py-0.5 rounded-full text-xs font-bold ${row.tipo === 'RECEBER' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'}`}>
                            {row.tipo === 'RECEBER' ? 'CR' : 'CP'}
                          </span>
                        </td>
                        <td className="px-2.5 py-2">
                          <div className="font-semibold text-slate-900 dark:text-slate-100">
                            #{row.nro_lancamento} — {row.parceiro_nome}
                          </div>
                          <div className="text-xs text-slate-400">{row.filial_nome}</div>
                        </td>
                        <td className="px-2.5 py-2 font-mono text-xs text-slate-700 dark:text-slate-300">
                          {acc
                            ? `${acc.cod_banco} ${acc.nome_banco} • Ag ${acc.cod_agencia} • CC ${acc.num_cc}`
                            : `B:${d?.cod_banco} Ag:${d?.cod_agencia} CC:${d?.cod_contac}`}
                        </td>
                        <td className="px-2.5 py-2 text-center font-mono text-xs">
                          {formatDateBR(d?.data_pagamento)}
                        </td>
                        <td className="px-2.5 py-2 text-right font-mono font-bold">
                          {formatBRL(d?.valor_pago)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="px-5 py-3.5 bg-slate-50 dark:bg-slate-800/80 border-t border-slate-200 dark:border-slate-700 flex items-center justify-between gap-3">
              <div className="text-sm font-bold font-mono text-slate-800 dark:text-white">
                Total a Baixar: {formatBRL(selectionStats.totalPago)}
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={settling}
                  onClick={() => setConfirmOpen(false)}
                  className="px-4 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-semibold text-slate-700 dark:text-slate-200"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  disabled={settling}
                  onClick={handleConfirmSettle}
                  className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-[13px] font-bold shadow-sm transition disabled:opacity-50"
                >
                  {settling ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
                  {settling ? 'Gravando no Horus...' : 'Executar Baixa Agora'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ── Modal de Alteração Direta de Lançamento no Horus (+ Histórico do Título) ── */}
      {editingRow && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4"
          onClick={() => !savingEdit && setEditingRow(null)}
        >
          <div
            className="w-full max-w-3xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-2xl overflow-hidden flex flex-col max-h-[90vh]"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-4 bg-indigo-50/70 dark:bg-indigo-950/40 border-b border-indigo-200/70 dark:border-indigo-900 flex items-center justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <span
                    className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                      editingRow.tipo === 'PAGAR' ? 'bg-rose-100 text-rose-800' : 'bg-emerald-100 text-emerald-800'
                    }`}
                  >
                    {editingRow.tipo === 'PAGAR' ? 'CONTA A PAGAR' : 'CONTA A RECEBER'}
                  </span>
                  <span className="text-xs font-mono font-bold text-slate-600 dark:text-slate-300">
                    #{editingRow.nro_lancamento}
                    {editingRow.tipo === 'RECEBER' ? `/${editingRow.cod_parcela}` : ''} • {editingRow.filial_nome}
                  </span>
                </div>
                <h3 className="text-base font-bold text-slate-900 dark:text-white mt-1">
                  Alterar Lançamento — {editingRow.parceiro_nome}
                </h3>
              </div>
              <button
                type="button"
                disabled={savingEdit}
                onClick={() => setEditingRow(null)}
                className="p-1.5 rounded-lg text-slate-500 hover:bg-white/70 dark:hover:bg-slate-800"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="p-5 overflow-y-auto space-y-4 flex-1 text-[13px]">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Data de Vencimento
                  </label>
                  <input
                    type="date"
                    value={editForm.data_vencimento}
                    onChange={(e) => setEditForm((f) => ({ ...f, data_vencimento: e.target.value }))}
                    className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2 font-mono font-semibold"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Valor Líquido (R$)
                  </label>
                  <CurrencyInput
                    value={editForm.valor_liquido}
                    onChangeValue={(v) => setEditForm((f) => ({ ...f, valor_liquido: v }))}
                    prefixStr="R$ "
                    className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2 font-mono font-bold text-right"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Forma de Pagamento
                  </label>
                  <select
                    value={editForm.cod_forma}
                    onChange={(e) => setEditForm((f) => ({ ...f, cod_forma: Number(e.target.value) }))}
                    className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2 font-medium"
                  >
                    <option value={0}>(Sem forma)</option>
                    {options.payment_forms.map((fp) => (
                      <option key={fp.cod_forma} value={fp.cod_forma}>
                        {fp.nom_forma}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {/* Campos Bancários */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Banco
                  </label>
                  <select
                    value={editForm.cod_banco}
                    onChange={(e) => {
                      const b = Number(e.target.value);
                      const ags = getAgenciesForBank(b);
                      const firstAg = ags.length > 0 ? ags[0].cod_agencia : 0;
                      const ccs = firstAg ? getAccountsForBankAgency(b, firstAg) : [];
                      setEditForm((f) => ({
                        ...f,
                        cod_banco: b,
                        cod_agencia: firstAg,
                        cod_contac: ccs.length > 0 ? ccs[0].cod_contac : 0,
                        nro_carteira: ccs.length > 0 ? ccs[0].nro_carteira : '',
                      }));
                    }}
                    className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2 font-medium"
                  >
                    <option value={0}>(Sem banco)</option>
                    {uniqueBanks.map((b) => (
                      <option key={b.cod_banco} value={b.cod_banco}>
                        {b.cod_banco} - {b.nome_banco}
                      </option>
                    ))}
                  </select>
                </div>

                {editingRow.tipo === 'RECEBER' ? (
                  <>
                    <div>
                      <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                        Agência
                      </label>
                      <select
                        value={editForm.cod_agencia}
                        disabled={!editForm.cod_banco}
                        onChange={(e) => {
                          const ag = Number(e.target.value);
                          const ccs = ag ? getAccountsForBankAgency(editForm.cod_banco, ag) : [];
                          setEditForm((f) => ({
                            ...f,
                            cod_agencia: ag,
                            cod_contac: ccs.length > 0 ? ccs[0].cod_contac : 0,
                            nro_carteira: ccs.length > 0 ? ccs[0].nro_carteira : '',
                          }));
                        }}
                        className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2 font-medium disabled:opacity-45"
                      >
                        <option value={0}>(Sem agência)</option>
                        {getAgenciesForBank(editForm.cod_banco).map((a) => (
                          <option key={a.cod_agencia} value={a.cod_agencia}>
                            {a.cod_agencia} - {a.nome_agencia}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                        Conta Corrente
                      </label>
                      <select
                        value={editForm.cod_contac}
                        disabled={!editForm.cod_agencia}
                        onChange={(e) => {
                          const cc = Number(e.target.value);
                          const acc = findBankAccount(editForm.cod_banco, editForm.cod_agencia, cc);
                          setEditForm((f) => ({
                            ...f,
                            cod_contac: cc,
                            nro_carteira: acc ? acc.nro_carteira : f.nro_carteira,
                          }));
                        }}
                        className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2 font-medium disabled:opacity-45"
                      >
                        <option value={0}>(Sem conta)</option>
                        {getAccountsForBankAgency(editForm.cod_banco, editForm.cod_agencia).map((cc) => (
                          <option key={cc.cod_contac} value={cc.cod_contac}>
                            {cc.num_cc} {cc.nome_contac ? `— ${cc.nome_contac}` : ''}
                          </option>
                        ))}
                      </select>
                    </div>
                  </>
                ) : (
                  <>
                    <div>
                      <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                        Nº Duplicata
                      </label>
                      <input
                        type="text"
                        maxLength={12}
                        value={editForm.nro_documento}
                        onChange={(e) => setEditForm((f) => ({ ...f, nro_documento: e.target.value.toUpperCase() }))}
                        className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2 font-mono uppercase"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                        Desp. Cartório (R$)
                      </label>
                      <CurrencyInput
                        value={editForm.vlr_desp_cartorio}
                        onChangeValue={(v) => setEditForm((f) => ({ ...f, vlr_desp_cartorio: v }))}
                        prefixStr="R$ "
                        className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2 font-mono text-right"
                      />
                    </div>
                  </>
                )}
              </div>

              {/* Classificação Contas a Pagar */}
              {editingRow.tipo === 'PAGAR' && (
                <>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                        Grupo de Despesa
                      </label>
                      <select
                        value={editForm.cod_grup_desp}
                        onChange={(e) =>
                          setEditForm((f) => ({ ...f, cod_grup_desp: Number(e.target.value), cod_despesa: 0 }))
                        }
                        className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2"
                      >
                        <option value={0}>(Sem grupo)</option>
                        {options.expense_groups.map((g) => (
                          <option key={g.cod_grup_desp} value={g.cod_grup_desp}>
                            {g.nom_grup_desp}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                        Despesa
                      </label>
                      <select
                        value={editForm.cod_despesa}
                        onChange={(e) => setEditForm((f) => ({ ...f, cod_despesa: Number(e.target.value) }))}
                        className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2"
                      >
                        <option value={0}>(Sem despesa)</option>
                        {options.expenses
                          .filter((d) => !editForm.cod_grup_desp || d.cod_grup_desp === editForm.cod_grup_desp)
                          .map((d) => (
                            <option key={d.cod_despesa} value={d.cod_despesa}>
                              {d.nom_despesa}
                            </option>
                          ))}
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                        Departamento
                      </label>
                      <select
                        value={editForm.cod_departamento}
                        onChange={(e) =>
                          setEditForm((f) => ({ ...f, cod_departamento: Number(e.target.value), cod_centro_custo: 0 }))
                        }
                        className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2"
                      >
                        <option value={0}>(Sem departamento)</option>
                        {(options.departments || []).map((dep) => (
                          <option key={dep.cod_departamento} value={dep.cod_departamento}>
                            {dep.nom_departamento}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                        Centro de Custo
                      </label>
                      <select
                        value={editForm.cod_centro_custo}
                        onChange={(e) => setEditForm((f) => ({ ...f, cod_centro_custo: Number(e.target.value) }))}
                        className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2"
                      >
                        <option value={0}>(Sem centro de custo)</option>
                        {(options.cost_centers || [])
                          .filter((cc) => !editForm.cod_departamento || cc.cod_departamento === editForm.cod_departamento)
                          .map((cc) => (
                            <option key={`${cc.cod_departamento}-${cc.cod_centro_custo}`} value={cc.cod_centro_custo}>
                              {cc.nom_centro_custo}
                            </option>
                          ))}
                      </select>
                    </div>
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                      Linha Digitável
                    </label>
                    <input
                      type="text"
                      value={editForm.linha_digitavel}
                      onChange={(e) => setEditForm((f) => ({ ...f, linha_digitavel: e.target.value }))}
                      placeholder="Código de barras / linha digitável do boleto"
                      className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2 font-mono text-xs"
                    />
                  </div>
                </>
              )}

              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Observação do Título no Horus (gravada em CAIXA ALTA)
                </label>
                <textarea
                  rows={2}
                  value={editForm.observacao}
                  onChange={(e) => setEditForm((f) => ({ ...f, observacao: e.target.value }))}
                  className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2 uppercase"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-indigo-700 dark:text-indigo-300 mb-1">
                  Motivo da Alteração (gravado no Histórico de Auditoria Cronuz)
                </label>
                <input
                  type="text"
                  value={editForm.reason}
                  onChange={(e) => setEditForm((f) => ({ ...f, reason: e.target.value }))}
                  placeholder="Ex: Prorrogação negociada com fornecedor / Ajuste de vencimento"
                  className="w-full rounded-xl border border-indigo-200 dark:border-indigo-800 bg-indigo-50/40 dark:bg-indigo-950/30 px-3 py-2"
                />
              </div>

              {/* Mini-Histórico deste Lançamento */}
              {editTitleHistory.length > 0 && (
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/40 p-3 space-y-2">
                  <div className="text-xs font-bold uppercase text-slate-600 dark:text-slate-300 flex items-center gap-1.5">
                    <History className="h-3.5 w-3.5 text-indigo-600" />
                    Histórico Anterior deste Lançamento ({editTitleHistory.length})
                  </div>
                  <div className="space-y-1.5 max-h-32 overflow-y-auto">
                    {editTitleHistory.map((h) => (
                      <div key={h.id} className="text-xs text-slate-600 dark:text-slate-300 flex flex-wrap items-center gap-1.5">
                        <span className="font-mono text-slate-400">{h.created_at_br}</span>
                        <strong className="text-slate-800 dark:text-slate-100">{h.user_name}</strong>
                        <span>({h.action === 'SETTLE' ? 'Baixa' : 'Alteração'}):</span>
                        {(h.changes || []).map((c, i) => (
                          <span key={i} className="px-1.5 py-0.5 rounded bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 font-mono">
                            {c.label}: {String(c.from ?? '—')} → {String(c.to ?? '—')}
                          </span>
                        ))}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <div className="px-5 py-3.5 bg-slate-50 dark:bg-slate-800/80 border-t border-slate-200 dark:border-slate-700 flex items-center justify-end gap-2">
              <button
                type="button"
                disabled={savingEdit}
                onClick={() => setEditingRow(null)}
                className="px-4 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-semibold"
              >
                Cancelar (Esc)
              </button>
              <button
                type="button"
                disabled={savingEdit}
                onClick={handleSaveEdit}
                className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold shadow-sm transition disabled:opacity-50"
              >
                {savingEdit ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
                {savingEdit ? 'Salvando no Horus...' : 'Salvar Alteração + Registrar Histórico'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
