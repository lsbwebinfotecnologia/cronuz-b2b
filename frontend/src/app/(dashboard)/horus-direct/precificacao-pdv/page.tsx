'use client';

import React, { useState, useEffect, useMemo, useCallback, useRef } from 'react';
import {
  Tag,
  Search,
  Upload,
  FileSpreadsheet,
  Layers,
  History,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  RefreshCw,
  Trash2,
  RotateCcw,
  ShieldCheck,
  Building2,
  MonitorSmartphone,
  Calendar,
  Download,
  ChevronDown,
  Eye,
  Loader2,
  Check,
  TrendingUp,
  X,
  SlidersHorizontal,
  FileText,
} from 'lucide-react';
import { toast } from 'sonner';
import { getToken } from '@/lib/auth';
import { CurrencyInput } from '@/components/CurrencyInput';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
const MAX_SHEET_BYTES = 10 * 1024 * 1024; // 10 MB

// ── Types ─────────────────────────────────────────────────────────────────────

interface BranchInfo {
  id: number;
  nome: string;
  cnpj?: string | null;
  cod_empresa: number;
  cod_filial: number;
  cod_local?: number | null;
  uf?: string | null;
}

interface HorusPricingPdv {
  key: string;
  cod_empresa: number;
  cod_filial: number;
  cod_pdv: number;
  cod_local: number | null;
  desc_pdv: string;
  nom_pdve: string;
  nom_filial: string;
  nom_local: string;
  active_desc_count: number;
  total_desc_count: number;
  active_asc_count: number;
  total_asc_count: number;
  ready: boolean;
}

interface CatalogOption {
  code: number;
  name: string;
}

interface EntryInvoiceOption {
  cod_nf_entrada: number;
  nro_nota_fiscal: string;
  dat_entrada: string | null;
  nom_fornecedor: string;
  cod_natureza: string;
  vlr_liquido_nf: number;
  qtd_itens: number;
  qtd_unidades: number;
}

interface HorusPricingItem {
  cod_item: number;
  isbn: string;
  titulo: string;
  cod_editora: number | null;
  nom_editora: string;
  cod_genero: number | null;
  nom_genero: string;
  cod_grupo_item: number | null;
  nom_grupo_item: string;
  cod_tipo: number | null;
  vlr_capa: number;
  custo_medio: number;
  custo_efetivo?: number;
  nf_entrada_cod?: number | null;
  nf_entrada_nro?: string | null;
  nf_entrada_data?: string | null;
  nf_entrada_qtd?: number | null;
  nf_entrada_custo?: number | null;
  nf_entrada_cfop?: string | null;
  nf_entrada_fornecedor?: string | null;
  saldo_filial: number;
  saldo_geral: number;
  active_asc_pct: number;
  active_asc_scope: string | null;
  active_asc_venc: string | null;
  inherited_asc_pct: number;
  inherited_asc_scope: string | null;
  has_item_asc: boolean;
  active_desc_pct: number;
  active_desc_scope: string | null;
  active_desc_venc: string | null;
  inherited_desc_pct: number;
  inherited_desc_scope: string | null;
  has_item_desc: boolean;
  preco_base_pdv: number;
  preco_atual_pdv: number;
  margem_atual_pct: number | null;
}

interface SimPdvCalc {
  pdv_key: string;
  cod_empresa: number;
  cod_filial: number;
  cod_pdv: number;
  desc_pdv: string;
  nom_filial: string;
  mode?: string;
  vlr_capa?: number;
  base_pdv?: number;
  inherited_asc_pct?: number;
  inherited_asc_scope?: string | null;
  current_final?: number;
  target_price?: number;
  simulated_final?: number;
  calc_desc_pct?: number;
  calc_asc_pct?: number;
  above_capa_alert?: boolean;
  above_base_alert?: boolean;
  requires_markup?: boolean;
  below_cost_alert?: boolean;
  margin_pct?: number | null;
  error?: string;
}

interface SimItemRow {
  cod_item: number;
  isbn?: string;
  titulo?: string;
  nom_editora?: string;
  vlr_capa?: number;
  custo_medio?: number;
  target_price?: number | null;
  above_base_alert?: boolean;
  below_cost_alert?: boolean;
  has_pdv_diff?: boolean;
  error?: string | null;
  per_pdv: SimPdvCalc[];
}

interface ActivePolicyRow {
  table: 'DESC' | 'ASC';
  sta: string;
  codigo: number;
  isbn?: string | null;
  label: string;
  vlr_capa?: number | null;
  pct: number;
  prioridade?: number | null;
  dat_venc?: string | null;
  active: boolean;
  dat_ult_atl?: string | null;
  nom_usu?: string;
}

interface PricingJobStatus {
  id: number;
  action_type: string;
  title: string;
  status: 'PENDING' | 'BACKING_UP' | 'PROCESSING' | 'VALIDATING' | 'COMPLETED' | 'FAILED';
  progress_pct: number;
  progress_stage?: string | null;
  total_pdvs: number;
  total_items: number;
  total_operations: number;
  processed_operations: number;
  validated_operations: number;
  expiration_mode?: string;
  expiration_date?: string | null;
  summary: Record<string, any>;
  validation_report: {
    verified?: boolean;
    checked_ops?: number;
    matched_ops?: number;
    mismatches?: any[];
    mismatches_count?: number;
  };
  has_backup: boolean;
  backup_mode?: string;
  backup_counts?: { desc_rows: number; asc_rows: number };
  restored_from_batch_id?: number | null;
  error_message?: string | null;
  created_by_name?: string | null;
  created_at?: string | null;
  finished_at?: string | null;
}

// ── Format Helpers ────────────────────────────────────────────────────────────

function fmtBRL(v: number | null | undefined): string {
  return Number(v || 0).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

function fmtPct(v: number | null | undefined, dec = 2): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
  return `${Number(v).toLocaleString('pt-BR', { minimumFractionDigits: dec, maximumFractionDigits: dec })}%`;
}

function fmtDateBR(iso?: string | null): string {
  if (!iso) return 'Sem vencimento';
  if (iso.startsWith('2055-12-31')) return 'Até 31/12/2055';
  const parts = iso.slice(0, 10).split('-');
  return parts.length === 3 ? `${parts[2]}/${parts[1]}/${parts[0]}` : iso;
}

const ACTION_LABELS: Record<string, string> = {
  APPLY_ITEMS: 'Precificação Direta',
  APPLY_SPREADSHEET: 'Planilha',
  APPLY_SCOPE_RULE: 'Regra em Massa',
  REMOVE_ITEMS: 'Remoção',
  REPLACE_ALL_PDVS: 'Substituição Total',
  RESTORE_BACKUP: 'Restauração',
};

type StockOperator = 'GT_ZERO' | 'GTE' | 'EQ' | 'LTE' | 'ZERO' | 'ANY';

// ── Main Component ────────────────────────────────────────────────────────────

export default function HorusPrecificacaoPdvPage() {
  const [activeTab, setActiveTab] = useState<'direct' | 'spreadsheet' | 'scope' | 'history'>('direct');

  // Bootstrap & PDVs
  const [loadingBootstrap, setLoadingBootstrap] = useState(true);
  const [bootstrapError, setBootstrapError] = useState<string | null>(null);
  const [branches, setBranches] = useState<BranchInfo[]>([]);
  const [pdvs, setPdvs] = useState<HorusPricingPdv[]>([]);
  const [generos, setGeneros] = useState<CatalogOption[]>([]);
  const [tipos, setTipos] = useState<CatalogOption[]>([]);

  // Contexto Global: Filial + Combo Multi-PDV + Vigência
  const [selectedBranchKey, setSelectedBranchKey] = useState<string>('');
  const [selectedPdvKeys, setSelectedPdvKeys] = useState<string[]>([]);
  const [pdvComboOpen, setPdvComboOpen] = useState(false);
  const [pdvSearchQuery, setPdvSearchQuery] = useState('');
  const pdvComboRef = useRef<HTMLDivElement | null>(null);

  const [expirationMode, setExpirationMode] = useState<'NO_EXPIRATION' | 'DATE'>('NO_EXPIRATION');
  const [expirationDate, setExpirationDate] = useState<string>('');

  // Job Progress Bar
  const [activeJob, setActiveJob] = useState<PricingJobStatus | null>(null);
  const pollTimerRef = useRef<NodeJS.Timeout | null>(null);

  // ── Tab 1: Direct Filters & Items ───────────────────────────────────────────
  const [searchQ, setSearchQ] = useState('');
  const [filterEditora, setFilterEditora] = useState<CatalogOption | null>(null);
  const [editoraQuery, setEditoraQuery] = useState('');
  const [editoraOptions, setEditoraOptions] = useState<CatalogOption[]>([]);
  const [showEditoraDrop, setShowEditoraDrop] = useState(false);
  const editoraBoxRef = useRef<HTMLDivElement | null>(null);

  const [filterGenero, setFilterGenero] = useState<string>('');
  const [stockOp, setStockOp] = useState<StockOperator>('GT_ZERO');
  const [stockQtyInput, setStockQtyInput] = useState<string>('5');
  const [onlyWithPolicy, setOnlyWithPolicy] = useState<boolean>(false);

  // Filtro NF_ENTRADA e Data de Última Entrada
  const [nfEntradaInput, setNfEntradaInput] = useState<string>('');
  const [entryDateFrom, setEntryDateFrom] = useState<string>('');
  const [entryDateTo, setEntryDateTo] = useState<string>('');
  const [onlyLastEntryInPeriod, setOnlyLastEntryInPeriod] = useState<boolean>(true);
  const [showNfDrop, setShowNfDrop] = useState<boolean>(false);
  const [nfOptions, setNfOptions] = useState<EntryInvoiceOption[]>([]);
  const [loadingNfOptions, setLoadingNfOptions] = useState<boolean>(false);
  const nfBoxRef = useRef<HTMLDivElement | null>(null);

  const [hasLoadedOnce, setHasLoadedOnce] = useState<boolean>(false);
  const [page, setPage] = useState<number>(1);
  const [pageSize] = useState<number>(50);
  const [itemsTotal, setItemsTotal] = useState<number>(0);
  const [items, setItems] = useState<HorusPricingItem[]>([]);
  const [loadingItems, setLoadingItems] = useState<boolean>(false);

  // Inline edits & row selection
  const [editedPrices, setEditedPrices] = useState<Record<number, { target_price: number; item: HorusPricingItem }>>({});
  const [checkedItemIds, setCheckedItemIds] = useState<Set<number>>(new Set());

  // Quick fill for checked items
  const [quickFillMode, setQuickFillMode] = useState<'PRICE' | 'DISC'>('DISC');
  const [quickFillValue, setQuickFillValue] = useState<number>(0);

  // Modals
  const [simLoading, setSimLoading] = useState(false);
  const [simResult, setSimResult] = useState<{ summary: any; rows: SimItemRow[] } | null>(null);
  const [showSimModal, setShowSimModal] = useState(false);
  const [inspectItemRow, setInspectItemRow] = useState<SimItemRow | null>(null);
  const [replaceModalConfig, setReplaceModalConfig] = useState<{
    open: boolean;
    source: 'direct' | 'spreadsheet';
    clearMarkups: boolean;
    clearNonItem: boolean;
  }>({ open: false, source: 'direct', clearMarkups: false, clearNonItem: false });

  // ── Tab 2: Spreadsheet ──────────────────────────────────────────────────────
  const [sheetFile, setSheetFile] = useState<File | null>(null);
  const [parsingSheet, setParsingSheet] = useState(false);
  const [sheetData, setSheetData] = useState<{
    filename: string;
    detected_columns: Record<string, string | null>;
    summary: any;
    matched: SimItemRow[];
    unmatched: { line: number; isbn: string; reason: string }[];
    invalid_value_rows: { line: number; isbn: string; cod_item: number; reason: string }[];
  } | null>(null);
  const [sheetAllowMarkup, setSheetAllowMarkup] = useState(true);

  // ── Tab 3: Mass Rules (Editora / Assunto / Grupo / Tipo) ────────────────────
  const [scopeType, setScopeType] = useState<'EDIT' | 'GENERO' | 'GRUPO' | 'TIPO'>('EDIT');
  const [scopeQuery, setScopeQuery] = useState('');
  const [scopeSearchOptions, setScopeSearchOptions] = useState<CatalogOption[]>([]);
  const [loadingScopeOptions, setLoadingScopeOptions] = useState(false);
  const [selectedScopeEntities, setSelectedScopeEntities] = useState<CatalogOption[]>([]);
  const [scopeApplyMode, setScopeApplyMode] = useState<'NATIVE_POLICY' | 'EXPAND_ITEMS'>('NATIVE_POLICY');
  const [scopeOperation, setScopeOperation] = useState<'DISCOUNT_PCT' | 'MARKUP_PCT' | 'FIXED_PRICE' | 'REMOVE'>('DISCOUNT_PCT');
  const [scopeValue, setScopeValue] = useState<number>(0);
  const [scopeOnlyStock, setScopeOnlyStock] = useState<boolean>(true);
  const [submittingScope, setSubmittingScope] = useState(false);

  // ── Tab 4: History / Backups & Active Policies ──────────────────────────────
  const [historySubTab, setHistorySubTab] = useState<'batches' | 'policies'>('batches');
  const [batches, setBatches] = useState<PricingJobStatus[]>([]);
  const [loadingBatches, setLoadingBatches] = useState(false);
  const [policies, setPolicies] = useState<ActivePolicyRow[]>([]);
  const [loadingPolicies, setLoadingPolicies] = useState(false);
  const [policyKindFilter, setPolicyKindFilter] = useState<'ALL' | 'DESC' | 'ASC'>('ALL');
  const [policyScopeFilter, setPolicyScopeFilter] = useState<'ALL' | 'ITEM' | 'EDIT' | 'TIPO'>('ALL');
  const [policySearchQ, setPolicySearchQ] = useState('');
  const [checkedPolicyKeys, setCheckedPolicyKeys] = useState<Set<string>>(new Set());

  const authHeaders = useCallback(() => ({ Authorization: `Bearer ${getToken()}` }), []);

  // Close dropdowns on outside click / Escape
  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (pdvComboRef.current && !pdvComboRef.current.contains(e.target as Node)) {
        setPdvComboOpen(false);
      }
      if (editoraBoxRef.current && !editoraBoxRef.current.contains(e.target as Node)) {
        setShowEditoraDrop(false);
      }
      if (nfBoxRef.current && !nfBoxRef.current.contains(e.target as Node)) {
        setShowNfDrop(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setPdvComboOpen(false);
        setShowEditoraDrop(false);
        setShowNfDrop(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onKey);
    };
  }, []);

  // ── Derived Data ────────────────────────────────────────────────────────────
  const readyPdvs = useMemo(() => pdvs.filter((p) => p.ready), [pdvs]);

  const pdvsByBranch = useMemo(() => {
    const map: Record<string, { label: string; cod_empresa: number; cod_filial: number; pdvs: HorusPricingPdv[] }> = {};
    for (const p of pdvs) {
      const bk = `${p.cod_empresa}:${p.cod_filial}`;
      if (!map[bk]) {
        map[bk] = {
          label: `${p.nom_filial} (Emp ${p.cod_empresa}/Fil ${p.cod_filial})`,
          cod_empresa: p.cod_empresa,
          cod_filial: p.cod_filial,
          pdvs: [],
        };
      }
      map[bk].pdvs.push(p);
    }
    return map;
  }, [pdvs]);

  const selectedBranchParts = useMemo(() => {
    if (!selectedBranchKey) return null;
    const [e, f] = selectedBranchKey.split(':').map(Number);
    return { cod_empresa: e, cod_filial: f };
  }, [selectedBranchKey]);

  const branchReadyPdvs = useMemo(() => {
    if (!selectedBranchKey) return readyPdvs;
    return (pdvsByBranch[selectedBranchKey]?.pdvs || []).filter((p) => p.ready);
  }, [selectedBranchKey, pdvsByBranch, readyPdvs]);

  const selectedPdvsList = useMemo(() => {
    const set = new Set(selectedPdvKeys);
    return readyPdvs.filter((p) => set.has(p.key));
  }, [readyPdvs, selectedPdvKeys]);

  const selectedPdvsPayload = useMemo(
    () => selectedPdvsList.map((p) => ({ cod_empresa: p.cod_empresa, cod_filial: p.cod_filial, cod_pdv: p.cod_pdv })),
    [selectedPdvsList]
  );

  // PDV de referência automático (1º PDV selecionado da filial atual, ou 1º da filial)
  const refPdv = useMemo(() => {
    const inBranch = selectedPdvsList.find((p) => `${p.cod_empresa}:${p.cod_filial}` === selectedBranchKey);
    return inBranch || branchReadyPdvs[0] || selectedPdvsList[0] || readyPdvs[0] || null;
  }, [selectedPdvsList, selectedBranchKey, branchReadyPdvs, readyPdvs]);

  // Rótulo limpo e amigável do Combo Box de PDVs
  const pdvComboLabel = useMemo(() => {
    if (selectedPdvsList.length === 0) return 'Selecione os PDVs...';
    if (readyPdvs.length > 0 && selectedPdvsList.length === readyPdvs.length) {
      return `Todas as Filiais (${selectedPdvsList.length} PDVs)`;
    }
    if (
      branchReadyPdvs.length > 0 &&
      selectedPdvsList.length === branchReadyPdvs.length &&
      branchReadyPdvs.every((p) => selectedPdvKeys.includes(p.key))
    ) {
      return `Todos da Filial (${branchReadyPdvs.length} PDVs)`;
    }
    if (selectedPdvsList.length === 1) {
      const p = selectedPdvsList[0];
      return `#${p.cod_pdv} ${p.desc_pdv}`;
    }
    return `#${selectedPdvsList[0].cod_pdv} ${selectedPdvsList[0].desc_pdv} (+${selectedPdvsList.length - 1})`;
  }, [selectedPdvsList, readyPdvs, branchReadyPdvs, selectedPdvKeys]);

  const filteredPdvGroups = useMemo(() => {
    const q = pdvSearchQuery.trim().toLowerCase();
    const out: { bk: string; label: string; pdvs: HorusPricingPdv[] }[] = [];
    for (const [bk, group] of Object.entries(pdvsByBranch)) {
      const list = group.pdvs.filter((p) => {
        if (!p.ready) return false;
        if (!q) return true;
        return (
          p.desc_pdv.toLowerCase().includes(q) ||
          p.nom_filial.toLowerCase().includes(q) ||
          String(p.cod_pdv).includes(q) ||
          p.nom_local.toLowerCase().includes(q)
        );
      });
      if (list.length > 0) out.push({ bk, label: group.label, pdvs: list });
    }
    return out;
  }, [pdvsByBranch, pdvSearchQuery]);

  const editedList = useMemo(() => Object.values(editedPrices), [editedPrices]);

  const editedAlertsSummary = useMemo(() => {
    let aboveBase = 0;
    let belowCost = 0;
    for (const { target_price, item } of editedList) {
      if (target_price <= 0) continue;
      const baseInherited = Number((item.vlr_capa * (1 + (item.inherited_asc_pct || 0) / 100)).toFixed(2));
      if (target_price > baseInherited) aboveBase++;
      const effCost = item.custo_efetivo || item.custo_medio || 0;
      if (effCost > 0 && target_price < effCost) belowCost++;
    }
    return { aboveBase, belowCost };
  }, [editedList]);

  // ── Bootstrap ───────────────────────────────────────────────────────────────
  const loadBootstrap = useCallback(async () => {
    setLoadingBootstrap(true);
    setBootstrapError(null);
    try {
      const res = await fetch(`${API_URL}/horus-pdv-pricing/bootstrap`, { headers: authHeaders() });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || `Erro HTTP ${res.status} ao carregar módulo.`);
      const bList: BranchInfo[] = data.branches || [];
      const pList: HorusPricingPdv[] = data.pdvs || [];
      setBranches(bList);
      setPdvs(pList);
      setGeneros(data.generos || []);
      setTipos(data.tipos || []);

      if (bList.length > 0 && !selectedBranchKey) {
        const firstBk = `${bList[0].cod_empresa}:${bList[0].cod_filial}`;
        setSelectedBranchKey(firstBk);
        const firstBranchPdvs = pList.filter((p) => `${p.cod_empresa}:${p.cod_filial}` === firstBk && p.ready);
        if (firstBranchPdvs.length > 0) {
          setSelectedPdvKeys(firstBranchPdvs.map((p) => p.key));
        } else {
          const ready = pList.filter((p) => p.ready);
          if (ready.length > 0) setSelectedPdvKeys([ready[0].key]);
        }
      }
    } catch (err: any) {
      setBootstrapError(err?.message || 'Erro ao conectar no Horus Direct.');
      toast.error(err?.message || 'Erro ao carregar dados do Horus Direct.');
    } finally {
      setLoadingBootstrap(false);
    }
  }, [authHeaders, selectedBranchKey]);

  useEffect(() => {
    loadBootstrap();
  }, []);

  // ── Polling de Jobs ─────────────────────────────────────────────────────────
  const stopPolling = useCallback(() => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const loadBatches = useCallback(async () => {
    setLoadingBatches(true);
    try {
      const res = await fetch(`${API_URL}/horus-pdv-pricing/batches?limit=50`, { headers: authHeaders() });
      const data = await res.json().catch(() => ({}));
      if (res.ok) setBatches(data.batches || []);
    } finally {
      setLoadingBatches(false);
    }
  }, [authHeaders]);

  const startPollingJob = useCallback(
    (batchId: number) => {
      stopPolling();
      const poll = async () => {
        try {
          const res = await fetch(`${API_URL}/horus-pdv-pricing/jobs/${batchId}`, { headers: authHeaders() });
          if (!res.ok) return;
          const job: PricingJobStatus = await res.json();
          setActiveJob(job);
          if (job.status === 'COMPLETED' || job.status === 'FAILED') {
            stopPolling();
            loadBatches();
            if (job.status === 'COMPLETED') {
              if (job.validation_report?.verified) {
                toast.success(`Lote #${job.id} concluído e validado no Horus!`);
              } else {
                toast.warning(`Lote #${job.id} concluído com alertas na validação.`);
              }
            } else {
              toast.error(job.error_message || `Falha no lote #${job.id}.`);
            }
          }
        } catch {
          // tenta próximo tick
        }
      };
      poll();
      pollTimerRef.current = setInterval(poll, 1200);
    },
    [authHeaders, stopPolling, loadBatches]
  );

  useEffect(() => () => stopPolling(), [stopPolling]);

  // ── Filial & PDV Handlers ───────────────────────────────────────────────────
  const handleBranchChange = (newBk: string) => {
    setSelectedBranchKey(newBk);
    const bPdvs = (pdvsByBranch[newBk]?.pdvs || []).filter((p) => p.ready);
    if (bPdvs.length > 0) {
      setSelectedPdvKeys(bPdvs.map((p) => p.key));
    }
    setPage(1);
  };

  const togglePdvKey = (key: string) => {
    setSelectedPdvKeys((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]));
  };

  // ── Editora Autocomplete (Tab 1) ────────────────────────────────────────────
  useEffect(() => {
    if (!showEditoraDrop) return;
    const t = setTimeout(async () => {
      try {
        const res = await fetch(
          `${API_URL}/horus-pdv-pricing/catalog-search?entity=EDITORA&q=${encodeURIComponent(editoraQuery)}&limit=40`,
          { headers: authHeaders() }
        );
        if (res.ok) {
          const data = await res.json();
          setEditoraOptions(data.items || []);
        }
      } catch {
        // ignore
      }
    }, 220);
    return () => clearTimeout(t);
  }, [editoraQuery, showEditoraDrop, authHeaders]);

  // ── Autocomplete de Notas de Entrada (NF_ENTRADA) ───────────────────────────
  useEffect(() => {
    if (!showNfDrop || !selectedBranchParts) return;
    const t = setTimeout(async () => {
      setLoadingNfOptions(true);
      try {
        const params = new URLSearchParams({
          cod_empresa: String(selectedBranchParts.cod_empresa),
          cod_filial: String(selectedBranchParts.cod_filial),
          limit: '30',
        });
        if (nfEntradaInput.trim()) params.set('q', nfEntradaInput.trim());
        if (entryDateFrom) params.set('entry_date_from', entryDateFrom);
        if (entryDateTo) params.set('entry_date_to', entryDateTo);
        const res = await fetch(`${API_URL}/horus-pdv-pricing/entry-invoices?${params.toString()}`, {
          headers: authHeaders(),
        });
        if (res.ok) {
          const data = await res.json();
          setNfOptions(data.invoices || []);
        }
      } catch {
        // ignore
      } finally {
        setLoadingNfOptions(false);
      }
    }, 220);
    return () => clearTimeout(t);
  }, [showNfDrop, nfEntradaInput, entryDateFrom, entryDateTo, selectedBranchParts, authHeaders]);

  const applyEntryDatePreset = (daysBack: number) => {
    const today = new Date();
    const start = new Date();
    start.setDate(today.getDate() - daysBack);
    const fmtIso = (d: Date) =>
      `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    const dFrom = fmtIso(start);
    const dTo = fmtIso(today);
    setEntryDateFrom(dFrom);
    setEntryDateTo(dTo);
    setStockOp('ANY');
    fetchItems(1, { stockOp: 'ANY', entryDateFrom: dFrom, entryDateTo: dTo });
  };

  // ── Carregar Itens (Tab 1) ──────────────────────────────────────────────────
  const fetchItems = useCallback(
    async (
      targetPage = 1,
      overrides?: {
        stockOp?: StockOperator;
        onlyWithPolicy?: boolean;
        nfEntrada?: string;
        entryDateFrom?: string;
        entryDateTo?: string;
      }
    ) => {
      if (!selectedBranchParts) return;
      const effStockOp = overrides?.stockOp ?? stockOp;
      const effPolicy = overrides?.onlyWithPolicy ?? onlyWithPolicy;
      const effNf = overrides?.nfEntrada !== undefined ? overrides.nfEntrada : nfEntradaInput;
      const effFrom = overrides?.entryDateFrom !== undefined ? overrides.entryDateFrom : entryDateFrom;
      const effTo = overrides?.entryDateTo !== undefined ? overrides.entryDateTo : entryDateTo;

      setLoadingItems(true);
      setHasLoadedOnce(true);
      try {
        const params = new URLSearchParams();
        params.set('cod_empresa', String(selectedBranchParts.cod_empresa));
        params.set('cod_filial', String(selectedBranchParts.cod_filial));
        if (refPdv) params.set('cod_pdv', String(refPdv.cod_pdv));
        if (searchQ.trim()) params.set('q', searchQ.trim());
        if (filterEditora) params.set('cod_editora', String(filterEditora.code));
        if (filterGenero) params.set('cod_genero', filterGenero);
        if (effPolicy) params.set('only_with_policy', 'true');
        if (effNf.trim()) params.set('nf_entrada', effNf.trim());
        if (effFrom) params.set('entry_date_from', effFrom);
        if (effTo) params.set('entry_date_to', effTo);
        if ((effFrom || effTo) && onlyLastEntryInPeriod && !effNf.trim()) {
          params.set('only_last_entry_in_period', 'true');
        }

        if (effStockOp === 'GT_ZERO') {
          params.set('stock_op', 'GT');
          params.set('stock_qty', '0');
        } else if (effStockOp === 'ZERO') {
          params.set('stock_op', 'ZERO');
        } else if (effStockOp === 'GTE' || effStockOp === 'EQ' || effStockOp === 'LTE') {
          const qty = Math.max(0, parseInt(stockQtyInput || '0', 10) || 0);
          params.set('stock_op', effStockOp);
          params.set('stock_qty', String(qty));
        } else {
          params.set('stock_op', 'ANY');
        }

        params.set('page', String(targetPage));
        params.set('page_size', String(pageSize));

        const res = await fetch(`${API_URL}/horus-pdv-pricing/items?${params.toString()}`, {
          headers: authHeaders(),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data?.detail || 'Erro ao carregar itens do Horus.');
        setItems(data.items || []);
        setItemsTotal(data.total || 0);
        setPage(targetPage);
      } catch (err: any) {
        toast.error(err?.message || 'Erro ao consultar itens.');
      } finally {
        setLoadingItems(false);
      }
    },
    [
      selectedBranchParts,
      refPdv,
      searchQ,
      filterEditora,
      filterGenero,
      stockOp,
      stockQtyInput,
      onlyWithPolicy,
      nfEntradaInput,
      entryDateFrom,
      entryDateTo,
      onlyLastEntryInPeriod,
      pageSize,
      authHeaders,
    ]
  );

  // Quick Fill para itens marcados na grade
  const handleQuickFillChecked = () => {
    if (checkedItemIds.size === 0) {
      toast.error('Marque ao menos um item na tabela.');
      return;
    }
    if (quickFillValue <= 0) {
      toast.error('Informe um valor maior que zero.');
      return;
    }
    const updated = { ...editedPrices };
    let count = 0;
    for (const it of items) {
      if (!checkedItemIds.has(it.cod_item)) continue;
      if (quickFillMode === 'PRICE') {
        updated[it.cod_item] = { target_price: Number(quickFillValue.toFixed(2)), item: it };
        count++;
      } else if (it.vlr_capa > 0) {
        const p = Number((it.vlr_capa * (1 - quickFillValue / 100)).toFixed(2));
        if (p > 0) {
          updated[it.cod_item] = { target_price: p, item: it };
          count++;
        }
      }
    }
    setEditedPrices(updated);
    toast.success(`Novo preço preenchido em ${count} item(ns).`);
  };

  // ── Validate & Launch Jobs ──────────────────────────────────────────────────
  const validateCommonInputs = (): boolean => {
    if (selectedPdvsPayload.length === 0) {
      toast.error('Selecione ao menos um PDV no combo de destino.');
      setPdvComboOpen(true);
      return false;
    }
    if (expirationMode === 'DATE' && !expirationDate.trim()) {
      toast.error('Informe a data de vencimento ou selecione "Sem data (2055)".');
      return false;
    }
    return true;
  };

  const handleSimulateDirect = async () => {
    if (!validateCommonInputs()) return;
    if (editedList.length === 0) {
      toast.error('Informe o novo preço em ao menos um item.');
      return;
    }
    setSimLoading(true);
    try {
      const res = await fetch(`${API_URL}/horus-pdv-pricing/simulate`, {
        method: 'POST',
        headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({
          target_pdvs: selectedPdvsPayload,
          items: editedList.map((e) => ({ cod_item: e.item.cod_item, target_price: e.target_price })),
          ref_cod_empresa: selectedBranchParts?.cod_empresa,
          ref_cod_filial: selectedBranchParts?.cod_filial,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || 'Erro ao simular.');
      setSimResult(data);
      setShowSimModal(true);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao simular.');
    } finally {
      setSimLoading(false);
    }
  };

  const launchApplyJob = async (opts: {
    action_type: 'APPLY_ITEMS' | 'APPLY_SPREADSHEET' | 'REPLACE_ALL_PDVS' | 'REMOVE_ITEMS';
    itemsPayload: { cod_item: number; target_price?: number | null; discount_pct?: number | null; markup_pct?: number | null }[];
    title?: string;
    allow_markup?: boolean;
    clear_markups_on_replace?: boolean;
    clear_non_item_on_replace?: boolean;
  }) => {
    if (!validateCommonInputs()) return;
    if (opts.action_type !== 'REPLACE_ALL_PDVS' && opts.itemsPayload.length === 0) {
      toast.error('Nenhum item selecionado para processar.');
      return;
    }
    try {
      const res = await fetch(`${API_URL}/horus-pdv-pricing/apply`, {
        method: 'POST',
        headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: opts.title,
          action_type: opts.action_type,
          target_pdvs: selectedPdvsPayload,
          items: opts.itemsPayload,
          expiration_mode: expirationMode,
          expiration_date: expirationMode === 'DATE' ? expirationDate : null,
          allow_markup: opts.allow_markup ?? true,
          clear_markups_on_replace: opts.clear_markups_on_replace ?? false,
          clear_non_item_on_replace: opts.clear_non_item_on_replace ?? false,
          remove_discounts: true,
          remove_markups: true,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || 'Erro ao iniciar lote.');
      toast.success(`Lote #${data.batch_id} iniciado com backup prévio!`);
      setShowSimModal(false);
      setReplaceModalConfig((p) => ({ ...p, open: false }));
      startPollingJob(data.batch_id);
      if (opts.action_type === 'APPLY_ITEMS') setEditedPrices({});
      if (opts.action_type === 'REMOVE_ITEMS') setCheckedItemIds(new Set());
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao iniciar processamento.');
    }
  };

  // ── Tab 2: Spreadsheet ──────────────────────────────────────────────────────
  const handleSheetFileSelect = async (file: File | null) => {
    if (!file) return;
    if (file.size > MAX_SHEET_BYTES) {
      toast.error('Arquivo excede o limite de 10 MB.');
      return;
    }
    if (!validateCommonInputs()) return;
    setSheetFile(file);
    setParsingSheet(true);
    setSheetData(null);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('target_pdvs_json', JSON.stringify(selectedPdvsPayload));
      if (selectedBranchParts) {
        fd.append('ref_cod_empresa', String(selectedBranchParts.cod_empresa));
        fd.append('ref_cod_filial', String(selectedBranchParts.cod_filial));
      }
      const res = await fetch(`${API_URL}/horus-pdv-pricing/spreadsheet/parse`, {
        method: 'POST',
        headers: authHeaders(),
        body: fd,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || 'Erro ao processar planilha.');
      setSheetData(data);
      toast.success(`${data.summary?.matched_items || 0} item(ns) localizado(s) no Horus.`);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao ler planilha.');
    } finally {
      setParsingSheet(false);
    }
  };

  const handleDownloadTemplate = async () => {
    try {
      const res = await fetch(`${API_URL}/horus-pdv-pricing/spreadsheet/template`, { headers: authHeaders() });
      if (!res.ok) throw new Error('Falha ao baixar modelo.');
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'modelo_precificacao_pdv_horus.xlsx';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao baixar modelo.');
    }
  };

  // ── Tab 3: Scope Rules ──────────────────────────────────────────────────────
  useEffect(() => {
    if (activeTab !== 'scope') return;
    if (scopeType === 'TIPO') {
      setScopeSearchOptions(
        tipos.filter((t) => !scopeQuery.trim() || t.name.toLowerCase().includes(scopeQuery.toLowerCase()) || String(t.code).includes(scopeQuery))
      );
      return;
    }
    if (scopeType === 'GENERO') {
      setScopeSearchOptions(
        generos.filter((g) => !scopeQuery.trim() || g.name.toLowerCase().includes(scopeQuery.toLowerCase()) || String(g.code).includes(scopeQuery)).slice(0, 80)
      );
      return;
    }
    const entity = scopeType === 'EDIT' ? 'EDITORA' : 'GRUPO';
    const timer = setTimeout(async () => {
      setLoadingScopeOptions(true);
      try {
        const res = await fetch(
          `${API_URL}/horus-pdv-pricing/catalog-search?entity=${entity}&q=${encodeURIComponent(scopeQuery)}&limit=60`,
          { headers: authHeaders() }
        );
        if (res.ok) {
          const data = await res.json();
          setScopeSearchOptions(data.items || []);
        }
      } finally {
        setLoadingScopeOptions(false);
      }
    }, 220);
    return () => clearTimeout(timer);
  }, [activeTab, scopeType, scopeQuery, generos, tipos, authHeaders]);

  const handleApplyScopeRule = async () => {
    if (!validateCommonInputs()) return;
    if (selectedScopeEntities.length === 0) {
      toast.error('Selecione ao menos um item na lista.');
      return;
    }
    if (scopeOperation !== 'REMOVE' && scopeValue <= 0) {
      toast.error('Informe um valor maior que zero.');
      return;
    }
    setSubmittingScope(true);
    try {
      const effectiveMode =
        scopeType === 'GENERO' || scopeType === 'GRUPO' || scopeOperation === 'FIXED_PRICE'
          ? 'EXPAND_ITEMS'
          : scopeApplyMode;
      const res = await fetch(`${API_URL}/horus-pdv-pricing/apply-scope`, {
        method: 'POST',
        headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({
          target_pdvs: selectedPdvsPayload,
          scope_type: scopeType,
          scope_codes: selectedScopeEntities.map((s) => s.code),
          apply_mode: effectiveMode,
          operation: scopeOperation,
          value: scopeOperation === 'REMOVE' ? null : scopeValue,
          only_with_stock: scopeOnlyStock,
          stock_cod_empresa: selectedBranchParts?.cod_empresa,
          stock_cod_filial: selectedBranchParts?.cod_filial,
          expiration_mode: expirationMode,
          expiration_date: expirationMode === 'DATE' ? expirationDate : null,
          allow_markup: true,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || 'Erro ao aplicar regra.');
      toast.success(`Lote #${data.batch_id} iniciado com backup prévio!`);
      startPollingJob(data.batch_id);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao aplicar regra.');
    } finally {
      setSubmittingScope(false);
    }
  };

  // ── Tab 4: Policies & Backups ───────────────────────────────────────────────
  const loadPolicies = useCallback(async () => {
    if (!refPdv) return;
    setLoadingPolicies(true);
    try {
      const params = new URLSearchParams({
        cod_empresa: String(refPdv.cod_empresa),
        cod_filial: String(refPdv.cod_filial),
        cod_pdv: String(refPdv.cod_pdv),
        policy_kind: policyKindFilter,
        scope: policyScopeFilter,
        limit: '300',
      });
      if (policySearchQ.trim()) params.set('q', policySearchQ.trim());
      const res = await fetch(`${API_URL}/horus-pdv-pricing/pdv-policies?${params.toString()}`, {
        headers: authHeaders(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || 'Erro ao carregar políticas.');
      setPolicies(data.policies || []);
      setCheckedPolicyKeys(new Set());
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao consultar políticas.');
    } finally {
      setLoadingPolicies(false);
    }
  }, [refPdv, policyKindFilter, policyScopeFilter, policySearchQ, authHeaders]);

  useEffect(() => {
    if (activeTab === 'history') {
      loadBatches();
      if (historySubTab === 'policies') loadPolicies();
    }
  }, [activeTab, historySubTab, loadBatches, loadPolicies]);

  const handleRemoveCheckedPolicies = async () => {
    if (!validateCommonInputs()) return;
    const toRemove = policies.filter((p) => checkedPolicyKeys.has(`${p.table}:${p.sta}:${p.codigo}`));
    if (toRemove.length === 0) return;
    try {
      const res = await fetch(`${API_URL}/horus-pdv-pricing/remove-policies`, {
        method: 'POST',
        headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({
          target_pdvs: selectedPdvsPayload,
          rules: toRemove.map((r) => ({ table: r.table, sta: r.sta, codigo: r.codigo })),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || 'Erro ao remover.');
      toast.success(`Remoção iniciada (Lote #${data.batch_id})!`);
      startPollingJob(data.batch_id);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao remover.');
    }
  };

  const handleRestoreBackup = async (batchId: number) => {
    if (!confirm(`Restaurar no Horus exatamente o backup anterior ao Lote #${batchId}?`)) return;
    try {
      const res = await fetch(`${API_URL}/horus-pdv-pricing/batches/${batchId}/restore`, {
        method: 'POST',
        headers: authHeaders(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || 'Erro ao restaurar.');
      toast.success(`Restauração iniciada (Lote #${data.batch_id})!`);
      startPollingJob(data.batch_id);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao restaurar.');
    }
  };

  const totalPages = Math.max(1, Math.ceil(itemsTotal / pageSize));
  const needsQtyInput = stockOp === 'GTE' || stockOp === 'EQ' || stockOp === 'LTE';

  // ── Loading / Error States ──────────────────────────────────────────────────
  if (loadingBootstrap) {
    return (
      <div className="p-6 flex flex-col items-center justify-center min-h-[55vh] gap-3">
        <Loader2 className="w-7 h-7 animate-spin text-indigo-600" />
        <p className="text-sm text-slate-500 dark:text-slate-400">Carregando filiais e PDVs do Horus...</p>
      </div>
    );
  }

  if (bootstrapError) {
    return (
      <div className="p-6 max-w-xl mx-auto mt-10">
        <div className="rounded-2xl border border-rose-200 dark:border-rose-900 bg-white dark:bg-slate-900 p-6 space-y-3 shadow-sm">
          <div className="flex items-center gap-2 text-rose-600 font-bold text-base">
            <AlertTriangle className="w-5 h-5" />
            <span>Falha ao conectar no Horus Direct</span>
          </div>
          <p className="text-sm text-slate-600 dark:text-slate-300">{bootstrapError}</p>
          <button
            type="button"
            onClick={loadBootstrap}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-semibold cursor-pointer"
          >
            <RefreshCw className="w-4 h-4" />
            Tentar novamente
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-3 md:p-6 space-y-4 max-w-[1520px] mx-auto pb-24">
      {/* ── Cabeçalho Minimalista ───────────────────────────────────────────── */}
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-9 h-9 rounded-xl bg-indigo-600 text-white flex items-center justify-center shrink-0">
            <Tag className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <h1 className="text-base md:text-lg font-bold text-slate-900 dark:text-slate-100 truncate">
              Precificação de PDV
            </h1>
            <p className="text-xs text-slate-500 dark:text-slate-400 truncate">
              Horus Direct • Descontos e acréscimos com backup automático
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={loadBootstrap}
          title="Recarregar PDVs do Horus"
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-[13px] font-medium text-slate-600 dark:text-slate-300 cursor-pointer shrink-0"
        >
          <RefreshCw className="w-4 h-4" />
          <span className="hidden sm:inline">Sincronizar</span>
        </button>
      </div>

      {/* ── Barra de Contexto Clean (1 Linha: Filial + Combo PDVs + Vigência) ─ */}
      <div className="rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-xs">
        <div className="grid grid-cols-1 md:grid-cols-12 gap-3 items-end">
          {/* 1. Filial */}
          <div className="md:col-span-4">
            <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">
              <Building2 className="w-3.5 h-3.5 inline mr-1 text-slate-400" />
              Filial
            </label>
            <select
              value={selectedBranchKey}
              onChange={(e) => handleBranchChange(e.target.value)}
              className="w-full h-10 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/60 text-[13px] font-medium text-slate-800 dark:text-slate-100 focus:bg-white focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 outline-none transition"
            >
              {branches.map((b) => {
                const bk = `${b.cod_empresa}:${b.cod_filial}`;
                return (
                  <option key={bk} value={bk}>
                    {b.nome} (Emp {b.cod_empresa} / Fil {b.cod_filial})
                  </option>
                );
              })}
            </select>
          </div>

          {/* 2. Combo Box Multi-Select de PDVs */}
          <div className="md:col-span-4 relative" ref={pdvComboRef}>
            <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">
              <MonitorSmartphone className="w-3.5 h-3.5 inline mr-1 text-slate-400" />
              PDVs de Destino
            </label>
            <button
              type="button"
              onClick={() => setPdvComboOpen((v) => !v)}
              className={`w-full h-10 px-3 rounded-xl border text-left flex items-center justify-between gap-2 text-[13px] font-medium transition cursor-pointer ${
                pdvComboOpen
                  ? 'border-indigo-500 ring-2 ring-indigo-500/20 bg-white dark:bg-slate-900'
                  : 'border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/60 hover:bg-white dark:hover:bg-slate-800'
              }`}
            >
              <span className={`truncate ${selectedPdvsList.length === 0 ? 'text-slate-400' : 'text-slate-800 dark:text-slate-100'}`}>
                {pdvComboLabel}
              </span>
              <div className="flex items-center gap-1.5 shrink-0">
                <span className="px-2 py-0.5 rounded-md bg-indigo-50 dark:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300 text-xs font-bold font-mono">
                  {selectedPdvsList.length}
                </span>
                <ChevronDown className={`w-4 h-4 text-slate-400 transition-transform ${pdvComboOpen ? 'rotate-180' : ''}`} />
              </div>
            </button>

            {/* Dropdown do Combo de PDVs */}
            {pdvComboOpen && (
              <div className="absolute z-40 mt-1.5 left-0 right-0 sm:min-w-[380px] rounded-2xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl overflow-hidden">
                {/* Atalhos rápidos */}
                <div className="p-2.5 border-b border-slate-100 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-950/50 space-y-2">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedPdvKeys(branchReadyPdvs.map((p) => p.key));
                        toast.success(`${branchReadyPdvs.length} PDV(s) da filial marcados.`);
                      }}
                      className="px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold cursor-pointer"
                    >
                      Todos da Filial ({branchReadyPdvs.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedPdvKeys(readyPdvs.map((p) => p.key));
                        toast.success(`Todos os ${readyPdvs.length} PDVs marcados.`);
                      }}
                      className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-900 dark:bg-slate-700 text-white text-xs font-semibold cursor-pointer"
                    >
                      Todas as Filiais ({readyPdvs.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setSelectedPdvKeys([])}
                      className="px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-100 text-slate-600 dark:text-slate-300 text-xs font-semibold cursor-pointer"
                    >
                      Limpar
                    </button>
                  </div>
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={pdvSearchQuery}
                      onChange={(e) => setPdvSearchQuery(e.target.value)}
                      placeholder="Buscar PDV ou filial..."
                      className="w-full pl-8 pr-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] outline-none focus:border-indigo-500"
                    />
                  </div>
                </div>

                {/* Lista compacta agrupada por filial */}
                <div className="max-h-72 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
                  {filteredPdvGroups.length === 0 ? (
                    <div className="p-4 text-center text-xs text-slate-500">Nenhum PDV encontrado.</div>
                  ) : (
                    filteredPdvGroups.map((group) => {
                      const allGroupChecked = group.pdvs.every((p) => selectedPdvKeys.includes(p.key));
                      const toggleGroup = () => {
                        if (allGroupChecked) {
                          const rm = new Set(group.pdvs.map((p) => p.key));
                          setSelectedPdvKeys((prev) => prev.filter((k) => !rm.has(k)));
                        } else {
                          setSelectedPdvKeys((prev) => Array.from(new Set([...prev, ...group.pdvs.map((p) => p.key)])));
                        }
                      };
                      return (
                        <div key={group.bk} className="py-1.5">
                          <button
                            type="button"
                            onClick={toggleGroup}
                            className="w-full px-3 py-1 flex items-center justify-between text-xs font-bold text-slate-500 dark:text-slate-400 hover:text-indigo-600 cursor-pointer"
                          >
                            <span className="truncate">{group.label}</span>
                            <span className="text-indigo-600 dark:text-indigo-400 shrink-0 ml-2">
                              {allGroupChecked ? 'Desmarcar' : 'Todos'}
                            </span>
                          </button>
                          {group.pdvs.map((p) => {
                            const checked = selectedPdvKeys.includes(p.key);
                            return (
                              <label
                                key={p.key}
                                className="flex items-center justify-between gap-2 px-3 py-1.5 hover:bg-slate-50 dark:hover:bg-slate-800/60 cursor-pointer text-[13px]"
                              >
                                <div className="flex items-center gap-2 min-w-0">
                                  <input
                                    type="checkbox"
                                    checked={checked}
                                    onChange={() => togglePdvKey(p.key)}
                                    className="w-4 h-4 rounded accent-indigo-600 shrink-0"
                                  />
                                  <span className="truncate text-slate-800 dark:text-slate-100">
                                    <span className="font-mono text-xs text-slate-400 mr-1">#{p.cod_pdv}</span>
                                    {p.desc_pdv}
                                  </span>
                                </div>
                                {p.active_asc_count > 0 && (
                                  <span className="px-1.5 py-0.5 rounded bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 text-xs font-semibold shrink-0">
                                    +Acrésc
                                  </span>
                                )}
                              </label>
                            );
                          })}
                        </div>
                      );
                    })
                  )}
                </div>

                <div className="p-2 border-t border-slate-100 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40 flex justify-end">
                  <button
                    type="button"
                    onClick={() => setPdvComboOpen(false)}
                    className="px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold cursor-pointer"
                  >
                    Concluir ({selectedPdvsList.length})
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* 3. Vigência */}
          <div className="md:col-span-4">
            <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">
              <Calendar className="w-3.5 h-3.5 inline mr-1 text-slate-400" />
              Vigência da Regra
            </label>
            <div className="flex items-center gap-2">
              <div className="inline-flex h-10 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/60 p-1 shrink-0">
                <button
                  type="button"
                  onClick={() => setExpirationMode('NO_EXPIRATION')}
                  className={`px-2.5 rounded-lg text-xs font-semibold transition cursor-pointer ${
                    expirationMode === 'NO_EXPIRATION'
                      ? 'bg-white dark:bg-slate-900 text-indigo-700 dark:text-indigo-300 shadow-xs'
                      : 'text-slate-500 dark:text-slate-400'
                  }`}
                >
                  Sem data (2055)
                </button>
                <button
                  type="button"
                  onClick={() => setExpirationMode('DATE')}
                  className={`px-2.5 rounded-lg text-xs font-semibold transition cursor-pointer ${
                    expirationMode === 'DATE'
                      ? 'bg-white dark:bg-slate-900 text-indigo-700 dark:text-indigo-300 shadow-xs'
                      : 'text-slate-500 dark:text-slate-400'
                  }`}
                >
                  Data fixa
                </button>
              </div>
              {expirationMode === 'DATE' && (
                <input
                  type="date"
                  value={expirationDate}
                  onChange={(e) => setExpirationDate(e.target.value)}
                  className="flex-1 h-10 px-2.5 rounded-xl border border-indigo-300 dark:border-indigo-700 bg-white dark:bg-slate-800 text-[13px] font-medium outline-none focus:ring-2 focus:ring-indigo-500/20"
                />
              )}
            </div>
          </div>
        </div>
      </div>

      {/* ── Barra de Progresso (apenas quando um lote está em execução/concluído) */}
      {activeJob && (
        <div
          className={`rounded-2xl border p-4 shadow-xs ${
            activeJob.status === 'FAILED'
              ? 'border-rose-200 bg-rose-50/70 dark:border-rose-900 dark:bg-rose-950/30'
              : activeJob.status === 'COMPLETED'
              ? 'border-emerald-200 bg-emerald-50/70 dark:border-emerald-900 dark:bg-emerald-950/30'
              : 'border-indigo-200 bg-indigo-50/60 dark:border-indigo-900 dark:bg-indigo-950/30'
          }`}
        >
          <div className="flex items-center justify-between gap-3 mb-2">
            <div className="flex items-center gap-2.5 min-w-0">
              {activeJob.status === 'COMPLETED' ? (
                <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
              ) : activeJob.status === 'FAILED' ? (
                <XCircle className="w-5 h-5 text-rose-600 shrink-0" />
              ) : (
                <Loader2 className="w-5 h-5 text-indigo-600 animate-spin shrink-0" />
              )}
              <div className="min-w-0">
                <p className="text-[13px] font-bold text-slate-900 dark:text-slate-100 truncate">
                  Lote #{activeJob.id} — {activeJob.title}
                </p>
                <p className="text-xs text-slate-600 dark:text-slate-300">{activeJob.progress_stage || activeJob.status}</p>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <span className="text-xs font-mono font-bold text-slate-700 dark:text-slate-200">
                {activeJob.progress_pct}%
              </span>
              {activeJob.status === 'COMPLETED' && activeJob.has_backup && activeJob.action_type !== 'RESTORE_BACKUP' && (
                <button
                  type="button"
                  onClick={() => handleRestoreBackup(activeJob.id)}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  Desfazer
                </button>
              )}
              {(activeJob.status === 'COMPLETED' || activeJob.status === 'FAILED') && (
                <button
                  type="button"
                  onClick={() => setActiveJob(null)}
                  className="p-1 rounded-lg hover:bg-black/10 text-slate-500 cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              )}
            </div>
          </div>
          <div className="w-full h-2 rounded-full bg-slate-200/80 dark:bg-slate-800 overflow-hidden">
            <div
              className={`h-full transition-all duration-300 rounded-full ${
                activeJob.status === 'FAILED' ? 'bg-rose-600' : activeJob.status === 'COMPLETED' ? 'bg-emerald-600' : 'bg-indigo-600'
              }`}
              style={{ width: `${Math.max(4, activeJob.progress_pct)}%` }}
            />
          </div>
          {activeJob.error_message && (
            <p className="mt-2 text-xs text-rose-700 dark:text-rose-300 font-medium">{activeJob.error_message}</p>
          )}
        </div>
      )}

      {/* ── Abas Limpas (Underline Minimalista) ─────────────────────────────── */}
      <div className="border-b border-slate-200 dark:border-slate-800 flex items-center gap-1 overflow-x-auto">
        {[
          { id: 'direct', label: 'Precificação Direta', icon: Tag },
          { id: 'spreadsheet', label: 'Planilha', icon: FileSpreadsheet },
          { id: 'scope', label: 'Por Editora / Assunto', icon: Layers },
          { id: 'history', label: 'Histórico & Backups', icon: History },
        ].map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id as any)}
              className={`inline-flex items-center gap-2 px-4 py-2.5 text-[13px] font-semibold border-b-2 transition whitespace-nowrap cursor-pointer ${
                active
                  ? 'border-indigo-600 text-indigo-700 dark:text-indigo-400'
                  : 'border-transparent text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              <Icon className="w-4 h-4" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* ABA 1: PRECIFICAÇÃO DIRETA — FILTRO LIMPO + GRADE                     */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {activeTab === 'direct' && (
        <div className="space-y-4">
          {/* Bloco de Filtros Enxuto */}
          <div className="rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-xs space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-3 items-end">
              {/* Busca ISBN/Título */}
              <div className="lg:col-span-3">
                <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">
                  Produto (ISBN ou Título)
                </label>
                <div className="relative">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={searchQ}
                    onChange={(e) => setSearchQ(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && fetchItems(1)}
                    placeholder="ISBN, código ou título..."
                    className="w-full h-10 pl-9 pr-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/60 text-[13px] focus:bg-white focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 outline-none"
                  />
                </div>
              </div>

              {/* Editora Combo */}
              <div className="lg:col-span-3 relative" ref={editoraBoxRef}>
                <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">
                  Editora
                </label>
                <div className="relative">
                  <input
                    type="text"
                    value={filterEditora ? filterEditora.name : editoraQuery}
                    onFocus={() => setShowEditoraDrop(true)}
                    onChange={(e) => {
                      setFilterEditora(null);
                      setEditoraQuery(e.target.value);
                      setShowEditoraDrop(true);
                    }}
                    placeholder="Todas as editoras"
                    className="w-full h-10 px-3 pr-8 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/60 text-[13px] focus:bg-white focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 outline-none"
                  />
                  {(filterEditora || editoraQuery) && (
                    <button
                      type="button"
                      onClick={() => {
                        setFilterEditora(null);
                        setEditoraQuery('');
                      }}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 cursor-pointer"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  )}
                </div>
                {showEditoraDrop && (
                  <div className="absolute z-30 mt-1 w-full max-h-56 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-lg">
                    {editoraOptions.length === 0 ? (
                      <div className="px-3 py-2 text-xs text-slate-500">Digite o nome da editora...</div>
                    ) : (
                      editoraOptions.map((ed) => (
                        <button
                          key={ed.code}
                          type="button"
                          onClick={() => {
                            setFilterEditora(ed);
                            setEditoraQuery('');
                            setShowEditoraDrop(false);
                          }}
                          className="w-full text-left px-3 py-2 text-[13px] hover:bg-indigo-50 dark:hover:bg-indigo-950/40 cursor-pointer"
                        >
                          {ed.name}
                        </button>
                      ))
                    )}
                  </div>
                )}
              </div>

              {/* Assunto Combo */}
              <div className="lg:col-span-2">
                <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">
                  Assunto / Gênero
                </label>
                <select
                  value={filterGenero}
                  onChange={(e) => setFilterGenero(e.target.value)}
                  className="w-full h-10 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/60 text-[13px] focus:bg-white focus:border-indigo-500 outline-none"
                >
                  <option value="">Todos</option>
                  {generos.map((g) => (
                    <option key={g.code} value={String(g.code)}>
                      {g.name}
                    </option>
                  ))}
                </select>
              </div>

              {/* Filtro de Quantidade em Estoque */}
              <div className="lg:col-span-2">
                <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">
                  Quantidade em Estoque
                </label>
                <div className="flex items-center gap-1.5">
                  <select
                    value={stockOp}
                    onChange={(e) => setStockOp(e.target.value as StockOperator)}
                    className="flex-1 min-w-0 h-10 px-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/60 text-[13px] focus:bg-white focus:border-indigo-500 outline-none"
                  >
                    <option value="GT_ZERO">Com saldo (&gt; 0)</option>
                    <option value="GTE">Maior ou igual (≥)</option>
                    <option value="EQ">Exatamente (=)</option>
                    <option value="LTE">Menor ou igual (≤)</option>
                    <option value="ZERO">Zerado (= 0)</option>
                    <option value="ANY">Qualquer</option>
                  </select>
                  {needsQtyInput && (
                    <input
                      type="text"
                      inputMode="numeric"
                      value={stockQtyInput}
                      onChange={(e) => setStockQtyInput(e.target.value.replace(/\D/g, ''))}
                      onKeyDown={(e) => e.key === 'Enter' && fetchItems(1)}
                      placeholder="Qtd"
                      className="w-16 h-10 px-2 rounded-xl border border-indigo-300 dark:border-indigo-700 bg-white dark:bg-slate-800 text-[13px] font-mono font-bold text-center outline-none focus:ring-2 focus:ring-indigo-500/20"
                    />
                  )}
                </div>
              </div>

              {/* Botão Carregar */}
              <div className="lg:col-span-2">
                <button
                  type="button"
                  onClick={() => fetchItems(1)}
                  disabled={loadingItems}
                  className="w-full h-10 inline-flex items-center justify-center gap-2 px-4 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold shadow-xs transition cursor-pointer disabled:opacity-60"
                >
                  {loadingItems ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />}
                  Carregar Itens
                </button>
              </div>
            </div>

            {/* Linha 2 de Filtros: Nota de Entrada (NF_ENTRADA) & Data de Última Entrada */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-3 items-end pt-2 border-t border-slate-100 dark:border-slate-800">
              {/* Nota de Entrada Combo / Busca */}
              <div className="lg:col-span-4 relative" ref={nfBoxRef}>
                <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">
                  <FileText className="w-3.5 h-3.5 inline mr-1 text-slate-400" />
                  Nota de Entrada (NF_ENTRADA)
                </label>
                <div className="relative">
                  <input
                    type="text"
                    value={nfEntradaInput}
                    onFocus={() => setShowNfDrop(true)}
                    onChange={(e) => {
                      setNfEntradaInput(e.target.value);
                      setShowNfDrop(true);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        setShowNfDrop(false);
                        fetchItems(1, { stockOp: 'ANY' });
                      }
                    }}
                    placeholder="Nº da NF (ou selecione recentes)..."
                    className="w-full h-10 px-3 pr-8 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/60 text-[13px] focus:bg-white focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 outline-none"
                  />
                  {nfEntradaInput && (
                    <button
                      type="button"
                      onClick={() => setNfEntradaInput('')}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 cursor-pointer"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  )}
                </div>

                {showNfDrop && (
                  <div className="absolute z-30 mt-1 w-full sm:min-w-[380px] max-h-64 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl divide-y divide-slate-100 dark:divide-slate-800">
                    {loadingNfOptions ? (
                      <div className="p-3 text-center text-xs text-slate-500">
                        <Loader2 className="w-3.5 h-3.5 animate-spin inline mr-1.5" />
                        Buscando notas de entrada...
                      </div>
                    ) : nfOptions.length === 0 ? (
                      <div className="p-3 text-center text-xs text-slate-500">
                        Nenhuma NF de entrada encontrada nesta filial.
                      </div>
                    ) : (
                      nfOptions.map((nf) => (
                        <button
                          key={nf.cod_nf_entrada}
                          type="button"
                          onClick={() => {
                            setNfEntradaInput(nf.nro_nota_fiscal);
                            setStockOp('ANY');
                            setShowNfDrop(false);
                            fetchItems(1, { stockOp: 'ANY', nfEntrada: nf.nro_nota_fiscal });
                          }}
                          className="w-full text-left px-3 py-2 hover:bg-indigo-50 dark:hover:bg-indigo-950/40 transition cursor-pointer"
                        >
                          <div className="flex items-center justify-between gap-2 text-[13px]">
                            <span className="font-mono font-bold text-slate-900 dark:text-slate-100">
                              NF {nf.nro_nota_fiscal}
                            </span>
                            <span className="text-xs font-mono text-slate-500">
                              {fmtDateBR(nf.dat_entrada)} · {nf.qtd_itens} itens
                            </span>
                          </div>
                          <div className="text-xs text-slate-500 truncate mt-0.5">
                            {nf.nom_fornecedor || 'Fornecedor N/D'}
                            {nf.vlr_liquido_nf > 0 ? ` · ${fmtBRL(nf.vlr_liquido_nf)}` : ''}
                          </div>
                        </button>
                      ))
                    )}
                  </div>
                )}
              </div>

              {/* Data de Última Entrada: De */}
              <div className="lg:col-span-2">
                <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">
                  Entrada — De
                </label>
                <input
                  type="date"
                  value={entryDateFrom}
                  onChange={(e) => setEntryDateFrom(e.target.value)}
                  className="w-full h-10 px-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/60 text-[13px] focus:bg-white focus:border-indigo-500 outline-none"
                />
              </div>

              {/* Data de Última Entrada: Até */}
              <div className="lg:col-span-2">
                <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">
                  Entrada — Até
                </label>
                <input
                  type="date"
                  value={entryDateTo}
                  onChange={(e) => setEntryDateTo(e.target.value)}
                  className="w-full h-10 px-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/60 text-[13px] focus:bg-white focus:border-indigo-500 outline-none"
                />
              </div>

              {/* Atalhos de Período + Modo Última Entrada */}
              <div className="lg:col-span-4 flex flex-wrap items-center justify-between gap-2 pb-1">
                <div className="flex items-center gap-1">
                  {[
                    { label: 'Hoje', days: 0 },
                    { label: '7d', days: 7 },
                    { label: '30d', days: 30 },
                  ].map((p) => (
                    <button
                      key={p.label}
                      type="button"
                      onClick={() => applyEntryDatePreset(p.days)}
                      className="px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 hover:bg-indigo-50 hover:border-indigo-300 hover:text-indigo-700 text-xs font-semibold text-slate-600 dark:text-slate-300 cursor-pointer"
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
                <label className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 dark:text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={onlyLastEntryInPeriod}
                    onChange={(e) => setOnlyLastEntryInPeriod(e.target.checked)}
                    className="w-3.5 h-3.5 rounded accent-indigo-600"
                  />
                  Última entrada no período
                </label>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
              <div className="flex items-center gap-4 text-[13px]">
                <label className="inline-flex items-center gap-2 cursor-pointer text-slate-600 dark:text-slate-300">
                  <input
                    type="checkbox"
                    checked={onlyWithPolicy}
                    onChange={(e) => setOnlyWithPolicy(e.target.checked)}
                    className="w-4 h-4 rounded accent-indigo-600"
                  />
                  Somente itens com regra ativa
                </label>
                {(searchQ || filterEditora || filterGenero || onlyWithPolicy || stockOp !== 'GT_ZERO' || nfEntradaInput || entryDateFrom || entryDateTo) && (
                  <button
                    type="button"
                    onClick={() => {
                      setSearchQ('');
                      setFilterEditora(null);
                      setEditoraQuery('');
                      setFilterGenero('');
                      setStockOp('GT_ZERO');
                      setStockQtyInput('5');
                      setOnlyWithPolicy(false);
                      setNfEntradaInput('');
                      setEntryDateFrom('');
                      setEntryDateTo('');
                      setOnlyLastEntryInPeriod(true);
                    }}
                    className="text-xs font-semibold text-slate-400 hover:text-indigo-600 cursor-pointer"
                  >
                    Limpar filtros
                  </button>
                )}
              </div>
              {hasLoadedOnce && (
                <span className="text-xs font-medium text-slate-500">
                  {itemsTotal.toLocaleString('pt-BR')} itens • PDV ref.: #{refPdv?.cod_pdv} {refPdv?.desc_pdv}
                </span>
              )}
            </div>
          </div>

          {/* Estado Inicial Clean (antes de carregar) */}
          {!hasLoadedOnce ? (
            <div className="rounded-2xl border border-dashed border-slate-300 dark:border-slate-700 bg-white/70 dark:bg-slate-900/50 py-14 px-6 text-center space-y-4">
              <div className="w-12 h-12 rounded-2xl bg-indigo-50 dark:bg-indigo-950/60 text-indigo-600 dark:text-indigo-400 flex items-center justify-center mx-auto">
                <SlidersHorizontal className="w-6 h-6" />
              </div>
              <div className="max-w-md mx-auto space-y-1">
                <p className="text-sm font-bold text-slate-800 dark:text-slate-100">
                  Filtre os produtos para iniciar a precificação
                </p>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Escolha Editora, Assunto, Quantidade em estoque, <strong>Nota de Entrada (NF)</strong> ou <strong>Data de Última Entrada</strong> e clique em <strong>Carregar Itens</strong>.
                </p>
              </div>
              <div className="flex items-center justify-center gap-2 flex-wrap">
                <button
                  type="button"
                  onClick={() => applyEntryDatePreset(7)}
                  className="px-3.5 py-2 rounded-xl border border-indigo-200 dark:border-indigo-800 bg-indigo-50/70 dark:bg-indigo-950/40 hover:bg-indigo-100 text-[13px] font-semibold text-indigo-700 dark:text-indigo-300 cursor-pointer"
                >
                  Entradas dos últimos 7 dias
                </button>
                <button
                  type="button"
                  onClick={() => fetchItems(1, { stockOp: 'GT_ZERO', onlyWithPolicy: false })}
                  className="px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 text-[13px] font-semibold text-slate-700 dark:text-slate-200 cursor-pointer"
                >
                  Carregar itens com saldo
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setOnlyWithPolicy(true);
                    fetchItems(1, { stockOp: 'ANY', onlyWithPolicy: true });
                  }}
                  className="px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 text-[13px] font-semibold text-slate-700 dark:text-slate-200 cursor-pointer"
                >
                  Ver itens com regra ativa
                </button>
              </div>
            </div>
          ) : (
            <>
              {/* Preenchimento rápido para marcados */}
              {checkedItemIds.size > 0 && (
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/90 dark:bg-slate-900 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-3">
                  <span className="text-[13px] font-semibold text-slate-700 dark:text-slate-200">
                    {checkedItemIds.size} item(ns) marcado(s) — preencher preço em lote:
                  </span>
                  <div className="flex items-center gap-2 flex-wrap">
                    <div className="inline-flex rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-0.5">
                      <button
                        type="button"
                        onClick={() => {
                          setQuickFillMode('DISC');
                          setQuickFillValue(0);
                        }}
                        className={`px-2.5 py-1 rounded-md text-xs font-bold cursor-pointer ${
                          quickFillMode === 'DISC' ? 'bg-indigo-600 text-white' : 'text-slate-600 dark:text-slate-300'
                        }`}
                      >
                        % Desc.
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setQuickFillMode('PRICE');
                          setQuickFillValue(0);
                        }}
                        className={`px-2.5 py-1 rounded-md text-xs font-bold cursor-pointer ${
                          quickFillMode === 'PRICE' ? 'bg-indigo-600 text-white' : 'text-slate-600 dark:text-slate-300'
                        }`}
                      >
                        R$ Fixo
                      </button>
                    </div>
                    <CurrencyInput
                      value={quickFillValue}
                      onChangeValue={setQuickFillValue}
                      prefixStr={quickFillMode === 'PRICE' ? 'R$ ' : ''}
                      suffixStr={quickFillMode === 'DISC' ? '%' : ''}
                      max={quickFillMode === 'DISC' ? 99.99 : undefined}
                      className="w-28 h-8 px-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] font-mono font-bold text-right outline-none focus:border-indigo-500"
                    />
                    <button
                      type="button"
                      onClick={handleQuickFillChecked}
                      className="px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-indigo-600 text-white text-xs font-bold cursor-pointer"
                    >
                      Preencher
                    </button>
                  </div>
                </div>
              )}

              {/* Tabela Ultra-Clean */}
              <div className="overflow-x-auto rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-xs">
                <table className="w-full border-collapse text-left">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/50 text-xs font-semibold text-slate-500 dark:text-slate-400">
                      <th className="py-3 px-3.5 w-10">
                        <input
                          type="checkbox"
                          checked={items.length > 0 && items.every((i) => checkedItemIds.has(i.cod_item))}
                          onChange={(e) => {
                            if (e.target.checked) setCheckedItemIds(new Set(items.map((i) => i.cod_item)));
                            else setCheckedItemIds(new Set());
                          }}
                          className="w-4 h-4 rounded accent-indigo-600"
                        />
                      </th>
                      <th className="py-3 px-3">Produto</th>
                      <th className="py-3 px-3 text-right">Saldo</th>
                      <th className="py-3 px-3 text-right">Capa</th>
                      <th className="py-3 px-3 text-right">Custo / NF Entrada</th>
                      <th className="py-3 px-3 text-right">Atual no PDV</th>
                      <th className="py-3 px-3 w-40">Novo Preço</th>
                      <th className="py-3 px-3 text-right">Desconto / Margem</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80 text-[13px]">
                    {loadingItems ? (
                      <tr>
                        <td colSpan={8} className="py-12 text-center text-slate-500">
                          <Loader2 className="w-5 h-5 animate-spin inline mr-2 text-indigo-600" />
                          Carregando itens do Horus...
                        </td>
                      </tr>
                    ) : items.length === 0 ? (
                      <tr>
                        <td colSpan={8} className="py-12 text-center text-slate-500">
                          Nenhum produto encontrado com esses filtros.
                        </td>
                      </tr>
                    ) : (
                      items.map((it) => {
                        const edited = editedPrices[it.cod_item];
                        const newPrice = edited?.target_price ?? 0;
                        const isEdited = newPrice > 0;
                        const baseInherited = Number((it.vlr_capa * (1 + (it.inherited_asc_pct || 0) / 100)).toFixed(2));
                        const isAboveBase = isEdited && newPrice > baseInherited;
                        const effCost = it.custo_efetivo || it.nf_entrada_custo || it.custo_medio || 0;
                        const isBelowCost = isEdited && effCost > 0 && newPrice < effCost;
                        const calcDescPct =
                          isEdited && !isAboveBase && baseInherited > 0
                            ? Number((((baseInherited - newPrice) / baseInherited) * 100).toFixed(4))
                            : 0;
                        const calcAscPct =
                          isEdited && isAboveBase && it.vlr_capa > 0
                            ? Number((((newPrice / it.vlr_capa) - 1) * 100).toFixed(4))
                            : 0;
                        const projMargin =
                          isEdited && effCost > 0
                            ? Number((((newPrice - effCost) / newPrice) * 100).toFixed(1))
                            : null;

                        return (
                          <tr
                            key={it.cod_item}
                            className={`transition-colors ${
                              isEdited
                                ? isAboveBase
                                  ? 'bg-amber-50/50 dark:bg-amber-950/20'
                                  : isBelowCost
                                  ? 'bg-rose-50/50 dark:bg-rose-950/20'
                                  : 'bg-indigo-50/40 dark:bg-indigo-950/20'
                                : 'hover:bg-slate-50/70 dark:hover:bg-slate-800/30'
                            }`}
                          >
                            <td className="py-3 px-3.5">
                              <input
                                type="checkbox"
                                checked={checkedItemIds.has(it.cod_item)}
                                onChange={(e) => {
                                  setCheckedItemIds((prev) => {
                                    const next = new Set(prev);
                                    if (e.target.checked) next.add(it.cod_item);
                                    else next.delete(it.cod_item);
                                    return next;
                                  });
                                }}
                                className="w-4 h-4 rounded accent-indigo-600"
                              />
                            </td>
                            <td className="py-3 px-3 max-w-[340px]">
                              <div className="font-semibold text-slate-900 dark:text-slate-100 truncate" title={it.titulo}>
                                {it.titulo}
                              </div>
                              <div className="text-xs text-slate-500 dark:text-slate-400 truncate mt-0.5">
                                <span className="font-mono">{it.isbn || `#${it.cod_item}`}</span>
                                {it.nom_editora ? ` · ${it.nom_editora}` : ''}
                              </div>
                            </td>
                            <td className="py-3 px-3 text-right font-mono font-semibold text-slate-700 dark:text-slate-200">
                              {it.saldo_filial}
                            </td>
                            <td className="py-3 px-3 text-right font-mono text-slate-800 dark:text-slate-100">
                              {fmtBRL(it.vlr_capa)}
                            </td>
                            <td
                              className="py-3 px-3 text-right font-mono whitespace-nowrap"
                              title={
                                it.nf_entrada_nro
                                  ? `NF ${it.nf_entrada_nro} (${fmtDateBR(it.nf_entrada_data)}) • Qtd entrada: ${it.nf_entrada_qtd ?? 0} • Fornecedor: ${it.nf_entrada_fornecedor || 'N/D'} • Custo Médio: ${fmtBRL(it.custo_medio)}`
                                  : undefined
                              }
                            >
                              {it.nf_entrada_custo && it.nf_entrada_custo > 0 ? (
                                <div className="flex flex-col items-end">
                                  <span className="font-semibold text-slate-800 dark:text-slate-100">
                                    {fmtBRL(it.nf_entrada_custo)}
                                  </span>
                                  <span className="text-xs text-slate-500 dark:text-slate-400">
                                    NF {it.nf_entrada_nro} · {fmtDateBR(it.nf_entrada_data)}
                                  </span>
                                  {it.custo_medio > 0 && Math.abs(it.custo_medio - it.nf_entrada_custo) >= 0.01 && (
                                    <span className="text-xs text-slate-400">Méd. {fmtBRL(it.custo_medio)}</span>
                                  )}
                                </div>
                              ) : (
                                <div className="flex flex-col items-end">
                                  <span className="text-slate-600 dark:text-slate-300">
                                    {it.custo_medio > 0 ? fmtBRL(it.custo_medio) : '—'}
                                  </span>
                                  {it.nf_entrada_nro && (
                                    <span className="text-xs text-slate-400">
                                      NF {it.nf_entrada_nro} · {fmtDateBR(it.nf_entrada_data)}
                                    </span>
                                  )}
                                </div>
                              )}
                            </td>
                            <td className="py-3 px-3 text-right font-mono whitespace-nowrap">
                              <div className="font-semibold text-slate-900 dark:text-slate-100">{fmtBRL(it.preco_atual_pdv)}</div>
                              {(it.active_desc_pct > 0 || it.active_asc_pct > 0) && (
                                <div className="flex items-center justify-end gap-1 mt-0.5">
                                  {it.active_asc_pct > 0 && (
                                    <span className="text-xs font-semibold text-amber-700 dark:text-amber-400">
                                      +{fmtPct(it.active_asc_pct, 1)}
                                    </span>
                                  )}
                                  {it.active_desc_pct > 0 && (
                                    <span className="text-xs font-semibold text-emerald-700 dark:text-emerald-400">
                                      -{fmtPct(it.active_desc_pct, 1)}
                                    </span>
                                  )}
                                </div>
                              )}
                            </td>
                            <td className="py-3 px-3">
                              <div className="flex items-center gap-1">
                                <CurrencyInput
                                  value={newPrice}
                                  allowEmpty
                                  prefixStr="R$ "
                                  placeholder="R$ 0,00"
                                  onChangeValue={(val) => {
                                    setEditedPrices((prev) => {
                                      const next = { ...prev };
                                      if (val <= 0) delete next[it.cod_item];
                                      else next[it.cod_item] = { target_price: val, item: it };
                                      return next;
                                    });
                                  }}
                                  className="w-32 h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] font-mono font-bold text-right text-slate-900 dark:text-slate-100 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 outline-none"
                                />
                                {isEdited && (
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setEditedPrices((prev) => {
                                        const next = { ...prev };
                                        delete next[it.cod_item];
                                        return next;
                                      })
                                    }
                                    className="p-1 text-slate-400 hover:text-rose-600 cursor-pointer"
                                  >
                                    <X className="w-4 h-4" />
                                  </button>
                                )}
                              </div>
                            </td>
                            <td className="py-3 px-3 text-right whitespace-nowrap font-mono">
                              {isEdited ? (
                                <div className="flex flex-col items-end gap-0.5">
                                  {isAboveBase ? (
                                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-amber-100 dark:bg-amber-900/50 text-amber-800 dark:text-amber-200 text-xs font-bold">
                                      <TrendingUp className="w-3 h-3" />
                                      +{fmtPct(calcAscPct, 2)}
                                    </span>
                                  ) : (
                                    <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-indigo-50 dark:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300 text-xs font-bold">
                                      -{fmtPct(calcDescPct, 2)}
                                    </span>
                                  )}
                                  {projMargin !== null && (
                                    <span
                                      className={`text-xs font-semibold ${
                                        isBelowCost ? 'text-rose-600' : 'text-emerald-700 dark:text-emerald-400'
                                      }`}
                                    >
                                      Mg {fmtPct(projMargin, 1)}
                                    </span>
                                  )}
                                </div>
                              ) : (
                                <span className="text-xs text-slate-300 dark:text-slate-600">—</span>
                              )}
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>

              {/* Paginação Clean */}
              {totalPages > 1 && (
                <div className="flex items-center justify-between pt-1 text-[13px]">
                  <button
                    type="button"
                    disabled={page <= 1 || loadingItems}
                    onClick={() => fetchItems(page - 1)}
                    className="px-3.5 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 font-semibold text-slate-700 dark:text-slate-200 disabled:opacity-40 cursor-pointer"
                  >
                    Anterior
                  </button>
                  <span className="text-xs font-semibold text-slate-500">
                    Página {page} de {totalPages}
                  </span>
                  <button
                    type="button"
                    disabled={page >= totalPages || loadingItems}
                    onClick={() => fetchItems(page + 1)}
                    className="px-3.5 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 font-semibold text-slate-700 dark:text-slate-200 disabled:opacity-40 cursor-pointer"
                  >
                    Próxima
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* ABA 2: PLANILHA                                                       */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {activeTab === 'spreadsheet' && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 shadow-xs space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
                  Importar Planilha (.xlsx ou .csv)
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                  Envie colunas <code className="font-mono">ISBN</code> e <code className="font-mono">PRECO_FINAL</code> (ou <code className="font-mono">DESCONTO_PCT</code>). O sistema calcula o desconto de cada PDV automaticamente.
                </p>
              </div>
              <button
                type="button"
                onClick={handleDownloadTemplate}
                className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 hover:bg-slate-100 text-[13px] font-semibold text-slate-700 dark:text-slate-200 cursor-pointer shrink-0"
              >
                <Download className="w-4 h-4" />
                Baixar Modelo
              </button>
            </div>

            <label className="flex flex-col items-center justify-center gap-2 py-8 px-4 rounded-2xl border-2 border-dashed border-slate-200 dark:border-slate-700 hover:border-indigo-400 bg-slate-50/50 dark:bg-slate-950/30 transition cursor-pointer">
              {parsingSheet ? (
                <>
                  <Loader2 className="w-7 h-7 text-indigo-600 animate-spin" />
                  <p className="text-sm font-semibold text-indigo-700 dark:text-indigo-300">
                    Cruzando planilha com {selectedPdvsList.length} PDV(s)...
                  </p>
                </>
              ) : (
                <>
                  <Upload className="w-7 h-7 text-slate-400" />
                  <p className="text-sm font-semibold text-slate-700 dark:text-slate-200">
                    {sheetFile ? sheetFile.name : 'Clique para selecionar a planilha (.xlsx ou .csv)'}
                  </p>
                  <p className="text-xs text-slate-400">Máximo 10 MB</p>
                </>
              )}
              <input
                type="file"
                accept=".xlsx,.csv,.txt"
                className="hidden"
                onChange={(e) => handleSheetFileSelect(e.target.files?.[0] || null)}
              />
            </label>
          </div>

          {sheetData && (
            <div className="space-y-4">
              {/* Resumo limpo */}
              <div className="rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 flex flex-col lg:flex-row lg:items-center justify-between gap-4 shadow-xs">
                <div className="flex flex-wrap items-center gap-4 text-[13px]">
                  <div>
                    <span className="text-xs text-slate-500 block">Encontrados</span>
                    <strong className="font-mono text-emerald-600 text-base">{sheetData.summary.matched_items}</strong>
                  </div>
                  <div className="h-7 w-px bg-slate-200 dark:bg-slate-800" />
                  <div>
                    <span className="text-xs text-slate-500 block">Não encontrados</span>
                    <strong className="font-mono text-rose-600 text-base">{sheetData.summary.unmatched_items}</strong>
                  </div>
                  {sheetData.summary.items_above_base_alert > 0 && (
                    <>
                      <div className="h-7 w-px bg-slate-200 dark:bg-slate-800" />
                      <div>
                        <span className="text-xs text-amber-700 block">Acréscimos</span>
                        <strong className="font-mono text-amber-700 text-base">{sheetData.summary.items_above_base_alert}</strong>
                      </div>
                    </>
                  )}
                  {sheetData.summary.items_below_cost_alert > 0 && (
                    <>
                      <div className="h-7 w-px bg-slate-200 dark:bg-slate-800" />
                      <div>
                        <span className="text-xs text-rose-700 block">Abaixo Custo</span>
                        <strong className="font-mono text-rose-700 text-base">{sheetData.summary.items_below_cost_alert}</strong>
                      </div>
                    </>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={sheetData.matched.length === 0}
                    onClick={() =>
                      launchApplyJob({
                        action_type: 'APPLY_SPREADSHEET',
                        title: `Planilha ${sheetData.filename} (${sheetData.matched.length} itens)`,
                        itemsPayload: sheetData.matched.map((r) => ({ cod_item: r.cod_item, target_price: r.target_price })),
                        allow_markup: sheetAllowMarkup,
                      })
                    }
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold cursor-pointer disabled:opacity-50"
                  >
                    <CheckCircle2 className="w-4 h-4" />
                    Aplicar ({selectedPdvsList.length} PDVs)
                  </button>
                  <button
                    type="button"
                    disabled={sheetData.matched.length === 0}
                    onClick={() => setReplaceModalConfig({ open: true, source: 'spreadsheet', clearMarkups: false, clearNonItem: false })}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-800 text-[13px] font-bold cursor-pointer disabled:opacity-50"
                  >
                    Apagar Tudo &amp; Subir
                  </button>
                  <button
                    type="button"
                    disabled={sheetData.matched.length === 0}
                    onClick={() => {
                      if (!confirm(`Remover regras vigentes dos ${sheetData.matched.length} itens nos ${selectedPdvsList.length} PDVs?`)) return;
                      launchApplyJob({
                        action_type: 'REMOVE_ITEMS',
                        title: `Remoção Planilha ${sheetData.filename}`,
                        itemsPayload: sheetData.matched.map((r) => ({ cod_item: r.cod_item })),
                      });
                    }}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-700 text-[13px] font-bold cursor-pointer disabled:opacity-50"
                  >
                    Remover Itens
                  </button>
                </div>
              </div>

              {sheetData.summary.items_above_base_alert > 0 && (
                <label className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 text-xs font-semibold text-amber-800 dark:text-amber-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={sheetAllowMarkup}
                    onChange={(e) => setSheetAllowMarkup(e.target.checked)}
                    className="w-4 h-4 rounded accent-amber-600"
                  />
                  Permitir gravar Acréscimo para os {sheetData.summary.items_above_base_alert} item(ns) acima da capa/base
                </label>
              )}

              <div className="overflow-x-auto rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-xs">
                <table className="w-full border-collapse text-left">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/50 text-xs font-semibold text-slate-500">
                      <th className="py-3 px-3.5">Produto</th>
                      <th className="py-3 px-3 text-right">Capa</th>
                      <th className="py-3 px-3 text-right">Custo</th>
                      <th className="py-3 px-3 text-right">Preço Alvo</th>
                      <th className="py-3 px-3 text-right">Cálculo</th>
                      <th className="py-3 px-3 text-right">Detalhes</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                    {sheetData.matched.slice(0, 200).map((row) => {
                      const first = row.per_pdv[0];
                      return (
                        <tr key={row.cod_item} className="hover:bg-slate-50/60 dark:hover:bg-slate-800/30">
                          <td className="py-2.5 px-3.5 max-w-[320px]">
                            <div className="font-semibold text-slate-900 dark:text-slate-100 truncate">{row.titulo}</div>
                            <div className="text-xs text-slate-500 font-mono">{row.isbn} · {row.nom_editora}</div>
                          </td>
                          <td className="py-2.5 px-3 text-right font-mono">{fmtBRL(row.vlr_capa)}</td>
                          <td className="py-2.5 px-3 text-right font-mono text-slate-500">{row.custo_medio ? fmtBRL(row.custo_medio) : '—'}</td>
                          <td className="py-2.5 px-3 text-right font-mono font-bold text-indigo-700 dark:text-indigo-300">
                            {fmtBRL(first?.target_price)}
                          </td>
                          <td className="py-2.5 px-3 text-right font-mono">
                            {first?.requires_markup ? (
                              <span className="px-2 py-0.5 rounded-md bg-amber-100 text-amber-800 text-xs font-bold">
                                +{fmtPct(first.calc_asc_pct, 2)}
                              </span>
                            ) : (
                              <span className="px-2 py-0.5 rounded-md bg-indigo-50 text-indigo-700 text-xs font-bold">
                                -{fmtPct(first?.calc_desc_pct, 2)}
                              </span>
                            )}
                          </td>
                          <td className="py-2.5 px-3 text-right">
                            <button
                              type="button"
                              onClick={() => setInspectItemRow(row)}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 text-xs font-semibold text-slate-600 dark:text-slate-300 cursor-pointer"
                            >
                              <Eye className="w-3.5 h-3.5" />
                              {row.per_pdv.length} PDV(s)
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* ABA 3: REGRAS POR EDITORA / ASSUNTO / GRUPO / TIPO                    */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {activeTab === 'scope' && (
        <div className="rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 shadow-xs grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-7 space-y-3">
            <div className="flex items-center gap-2 flex-wrap">
              {[
                { id: 'EDIT', label: 'Editora' },
                { id: 'GENERO', label: 'Assunto' },
                { id: 'GRUPO', label: 'Grupo' },
                { id: 'TIPO', label: 'Tipo' },
              ].map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => {
                    setScopeType(opt.id as any);
                    setSelectedScopeEntities([]);
                    setScopeQuery('');
                  }}
                  className={`px-3.5 py-1.5 rounded-xl text-[13px] font-semibold border cursor-pointer transition ${
                    scopeType === opt.id
                      ? 'bg-indigo-600 text-white border-indigo-600'
                      : 'bg-slate-50 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <div className="relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={scopeQuery}
                onChange={(e) => setScopeQuery(e.target.value)}
                placeholder="Pesquisar..."
                className="w-full h-10 pl-9 pr-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/60 text-[13px] focus:bg-white focus:border-indigo-500 outline-none"
              />
            </div>

            {selectedScopeEntities.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {selectedScopeEntities.map((s) => (
                  <span key={s.code} className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 text-xs font-semibold">
                    {s.name}
                    <button
                      type="button"
                      onClick={() => setSelectedScopeEntities((p) => p.filter((x) => x.code !== s.code))}
                      className="cursor-pointer"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </span>
                ))}
              </div>
            )}

            <div className="max-h-64 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-800 divide-y divide-slate-100 dark:divide-slate-800">
              {loadingScopeOptions ? (
                <div className="p-6 text-center text-xs text-slate-500">Buscando...</div>
              ) : scopeSearchOptions.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-500">Nenhum resultado.</div>
              ) : (
                scopeSearchOptions.map((opt) => {
                  const checked = selectedScopeEntities.some((x) => x.code === opt.code);
                  return (
                    <label key={opt.code} className="flex items-center gap-2.5 px-3 py-2 text-[13px] hover:bg-slate-50 dark:hover:bg-slate-800/50 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setSelectedScopeEntities((prev) =>
                            checked ? prev.filter((x) => x.code !== opt.code) : [...prev, opt]
                          )
                        }
                        className="w-4 h-4 rounded accent-indigo-600"
                      />
                      <span className="text-slate-800 dark:text-slate-100">{opt.name}</span>
                    </label>
                  );
                })
              )}
            </div>
          </div>

          <div className="lg:col-span-5 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/30 p-4 space-y-4">
            <div>
              <label className="block text-xs font-semibold text-slate-500 mb-1.5">Ação</label>
              <select
                value={scopeOperation}
                onChange={(e) => {
                  setScopeOperation(e.target.value as any);
                  setScopeValue(0);
                }}
                className="w-full h-10 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-medium outline-none"
              >
                <option value="DISCOUNT_PCT">Aplicar Desconto (%)</option>
                <option value="MARKUP_PCT">Aplicar Acréscimo (%)</option>
                <option value="FIXED_PRICE">Aplicar Preço Fixo (R$)</option>
                <option value="REMOVE">Remover Regras</option>
              </select>
            </div>

            {scopeOperation !== 'REMOVE' && (
              <div>
                <label className="block text-xs font-semibold text-slate-500 mb-1">
                  {scopeOperation === 'FIXED_PRICE' ? 'Preço Final (R$)' : 'Percentual (%)'}
                </label>
                <CurrencyInput
                  value={scopeValue}
                  onChangeValue={setScopeValue}
                  prefixStr={scopeOperation === 'FIXED_PRICE' ? 'R$ ' : ''}
                  suffixStr={scopeOperation === 'FIXED_PRICE' ? '' : '%'}
                  max={scopeOperation === 'DISCOUNT_PCT' ? 99.99 : undefined}
                  className="w-full h-10 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-sm font-mono font-bold outline-none focus:border-indigo-500"
                />
              </div>
            )}

            {(scopeType === 'EDIT' || scopeType === 'TIPO') && scopeOperation !== 'FIXED_PRICE' && (
              <div>
                <label className="block text-xs font-semibold text-slate-500 mb-1">Modo no Horus</label>
                <select
                  value={scopeApplyMode}
                  onChange={(e) => setScopeApplyMode(e.target.value as any)}
                  className="w-full h-10 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px]"
                >
                  <option value="NATIVE_POLICY">Política Nativa (1 regra geral por {scopeType === 'EDIT' ? 'Editora' : 'Tipo'})</option>
                  <option value="EXPAND_ITEMS">Expandir Item a Item (ajusta acréscimo de cada PDV)</option>
                </select>
              </div>
            )}

            {(scopeType === 'GENERO' || scopeType === 'GRUPO' || scopeOperation === 'FIXED_PRICE' || scopeApplyMode === 'EXPAND_ITEMS') && (
              <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-600 dark:text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={scopeOnlyStock}
                  onChange={(e) => setScopeOnlyStock(e.target.checked)}
                  className="w-4 h-4 rounded accent-indigo-600"
                />
                Apenas itens com saldo na filial
              </label>
            )}

            <button
              type="button"
              disabled={submittingScope || selectedScopeEntities.length === 0}
              onClick={handleApplyScopeRule}
              className={`w-full h-10 inline-flex items-center justify-center gap-2 rounded-xl text-[13px] font-bold text-white cursor-pointer disabled:opacity-50 ${
                scopeOperation === 'REMOVE' ? 'bg-rose-600 hover:bg-rose-700' : 'bg-indigo-600 hover:bg-indigo-700'
              }`}
            >
              {submittingScope ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
              {scopeOperation === 'REMOVE'
                ? `Remover em ${selectedPdvsList.length} PDV(s)`
                : `Aplicar em ${selectedPdvsList.length} PDV(s)`}
            </button>
          </div>
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* ABA 4: HISTÓRICO, BACKUPS & POLÍTICAS ATIVAS                          */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {activeTab === 'history' && (
        <div className="space-y-4">
          <div className="inline-flex rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 p-1">
            <button
              type="button"
              onClick={() => setHistorySubTab('batches')}
              className={`px-3.5 py-1.5 rounded-lg text-[13px] font-semibold cursor-pointer ${
                historySubTab === 'batches' ? 'bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 shadow-xs' : 'text-slate-500'
              }`}
            >
              Backups &amp; Histórico
            </button>
            <button
              type="button"
              onClick={() => setHistorySubTab('policies')}
              className={`px-3.5 py-1.5 rounded-lg text-[13px] font-semibold cursor-pointer ${
                historySubTab === 'policies' ? 'bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 shadow-xs' : 'text-slate-500'
              }`}
            >
              Regras Vigentes no PDV
            </button>
          </div>

          {historySubTab === 'batches' ? (
            <div className="overflow-x-auto rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-xs">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/50 text-xs font-semibold text-slate-500">
                    <th className="py-3 px-3.5">Lote</th>
                    <th className="py-3 px-3">Operação</th>
                    <th className="py-3 px-3">Status &amp; Validação</th>
                    <th className="py-3 px-3">Backup</th>
                    <th className="py-3 px-3 text-right">Ação</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                  {loadingBatches ? (
                    <tr>
                      <td colSpan={5} className="py-10 text-center text-slate-500">Carregando...</td>
                    </tr>
                  ) : batches.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="py-10 text-center text-slate-500">Nenhum lote executado ainda.</td>
                    </tr>
                  ) : (
                    batches.map((b) => (
                      <tr key={b.id} className="hover:bg-slate-50/60 dark:hover:bg-slate-800/30">
                        <td className="py-3 px-3.5 font-mono whitespace-nowrap">
                          <div className="font-bold text-slate-900 dark:text-slate-100">#{b.id}</div>
                          <div className="text-xs text-slate-400">{b.created_at}</div>
                        </td>
                        <td className="py-3 px-3 max-w-[340px]">
                          <div className="font-semibold text-slate-900 dark:text-slate-100 truncate">{b.title}</div>
                          <div className="text-xs text-slate-500">
                            {ACTION_LABELS[b.action_type] || b.action_type} · {b.total_pdvs} PDV(s) · {b.created_by_name}
                          </div>
                        </td>
                        <td className="py-3 px-3">
                          {b.status === 'COMPLETED' ? (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 text-xs font-bold">
                              <CheckCircle2 className="w-3.5 h-3.5" />
                              {b.validation_report?.verified ? 'Validado' : 'Concluído'}
                            </span>
                          ) : b.status === 'FAILED' ? (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-rose-50 text-rose-700 text-xs font-bold">
                              <XCircle className="w-3.5 h-3.5" /> Falhou
                            </span>
                          ) : (
                            <span className="text-xs font-semibold text-indigo-600">{b.progress_pct}%</span>
                          )}
                        </td>
                        <td className="py-3 px-3 text-xs font-mono text-slate-600 dark:text-slate-300">
                          {b.has_backup ? `${b.backup_counts?.desc_rows || 0}D / ${b.backup_counts?.asc_rows || 0}A` : '—'}
                        </td>
                        <td className="py-3 px-3 text-right">
                          {b.has_backup && (
                            <button
                              type="button"
                              onClick={() => handleRestoreBackup(b.id)}
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-900 hover:text-white text-xs font-semibold transition cursor-pointer"
                            >
                              <RotateCcw className="w-3.5 h-3.5" />
                              Restaurar
                            </button>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 flex flex-wrap items-center gap-2.5">
                <input
                  type="text"
                  value={policySearchQ}
                  onChange={(e) => setPolicySearchQ(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && loadPolicies()}
                  placeholder={`Buscar em #${refPdv?.cod_pdv} ${refPdv?.desc_pdv}...`}
                  className="flex-1 min-w-[200px] h-9 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800 text-[13px] outline-none focus:border-indigo-500"
                />
                <select
                  value={policyKindFilter}
                  onChange={(e) => setPolicyKindFilter(e.target.value as any)}
                  className="h-9 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px]"
                >
                  <option value="ALL">Descontos e Acréscimos</option>
                  <option value="DESC">Descontos</option>
                  <option value="ASC">Acréscimos</option>
                </select>
                <select
                  value={policyScopeFilter}
                  onChange={(e) => setPolicyScopeFilter(e.target.value as any)}
                  className="h-9 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px]"
                >
                  <option value="ALL">Todos escopos</option>
                  <option value="ITEM">Item</option>
                  <option value="EDIT">Editora</option>
                  <option value="TIPO">Tipo</option>
                </select>
                <button
                  type="button"
                  onClick={loadPolicies}
                  className="h-9 px-4 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold cursor-pointer"
                >
                  Buscar
                </button>
                {checkedPolicyKeys.size > 0 && (
                  <button
                    type="button"
                    onClick={handleRemoveCheckedPolicies}
                    className="h-9 px-3.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-[13px] font-bold cursor-pointer"
                  >
                    Remover ({checkedPolicyKeys.size})
                  </button>
                )}
              </div>

              <div className="overflow-x-auto rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-xs">
                <table className="w-full border-collapse text-left">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/50 text-xs font-semibold text-slate-500">
                      <th className="py-3 px-3.5 w-10">
                        <input
                          type="checkbox"
                          checked={policies.length > 0 && policies.every((p) => checkedPolicyKeys.has(`${p.table}:${p.sta}:${p.codigo}`))}
                          onChange={(e) => {
                            if (e.target.checked) setCheckedPolicyKeys(new Set(policies.map((p) => `${p.table}:${p.sta}:${p.codigo}`)));
                            else setCheckedPolicyKeys(new Set());
                          }}
                          className="w-4 h-4 rounded accent-indigo-600"
                        />
                      </th>
                      <th className="py-3 px-3">Tipo</th>
                      <th className="py-3 px-3">Item / Editora</th>
                      <th className="py-3 px-3 text-right">Percentual</th>
                      <th className="py-3 px-3">Vigência</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                    {loadingPolicies ? (
                      <tr>
                        <td colSpan={5} className="py-10 text-center text-slate-500">Carregando...</td>
                      </tr>
                    ) : policies.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="py-10 text-center text-slate-500">Nenhuma regra ativa encontrada.</td>
                      </tr>
                    ) : (
                      policies.map((p) => {
                        const pk = `${p.table}:${p.sta}:${p.codigo}`;
                        return (
                          <tr key={pk} className="hover:bg-slate-50/60 dark:hover:bg-slate-800/30">
                            <td className="py-2.5 px-3.5">
                              <input
                                type="checkbox"
                                checked={checkedPolicyKeys.has(pk)}
                                onChange={(e) =>
                                  setCheckedPolicyKeys((prev) => {
                                    const next = new Set(prev);
                                    if (e.target.checked) next.add(pk);
                                    else next.delete(pk);
                                    return next;
                                  })
                                }
                                className="w-4 h-4 rounded accent-indigo-600"
                              />
                            </td>
                            <td className="py-2.5 px-3 whitespace-nowrap">
                              <span className={`px-2 py-0.5 rounded-md text-xs font-bold ${p.table === 'ASC' ? 'bg-amber-50 text-amber-700' : 'bg-emerald-50 text-emerald-700'}`}>
                                {p.table === 'ASC' ? 'Acréscimo' : 'Desconto'} · {p.sta}
                              </span>
                            </td>
                            <td className="py-2.5 px-3 max-w-[340px]">
                              <div className="font-medium text-slate-900 dark:text-slate-100 truncate">{p.label}</div>
                              <div className="text-xs font-mono text-slate-400">{p.isbn || `#${p.codigo}`}</div>
                            </td>
                            <td className="py-2.5 px-3 text-right font-mono font-bold">
                              {p.table === 'ASC' ? `+${fmtPct(p.pct, 2)}` : `-${fmtPct(p.pct, 2)}`}
                            </td>
                            <td className="py-2.5 px-3 text-xs text-slate-500">{fmtDateBR(p.dat_venc)}</td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ── Barra Flutuante Inferior (Aparece SOMENTE ao editar/marcar itens) ─ */}
      {activeTab === 'direct' && (editedList.length > 0 || checkedItemIds.size > 0) && (
        <div className="fixed bottom-4 left-1/2 -translate-x-1/2 z-30 w-[calc(100%-1.5rem)] max-w-4xl rounded-2xl border border-slate-200 dark:border-slate-700 bg-white/95 dark:bg-slate-900/95 backdrop-blur-md shadow-2xl px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2 flex-wrap text-[13px]">
            {editedList.length > 0 && (
              <span className="font-bold text-slate-900 dark:text-slate-100">
                {editedList.length} alterado(s) → {selectedPdvsList.length} PDV(s)
              </span>
            )}
            {editedAlertsSummary.aboveBase > 0 && (
              <span className="px-2 py-0.5 rounded-md bg-amber-100 text-amber-800 text-xs font-bold">
                {editedAlertsSummary.aboveBase} acréscimo(s)
              </span>
            )}
            {editedAlertsSummary.belowCost > 0 && (
              <span className="px-2 py-0.5 rounded-md bg-rose-100 text-rose-700 text-xs font-bold">
                {editedAlertsSummary.belowCost} abaixo custo
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {editedList.length > 0 && (
              <>
                <button
                  type="button"
                  onClick={handleSimulateDirect}
                  disabled={simLoading}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 hover:bg-slate-50 text-[13px] font-semibold text-slate-700 dark:text-slate-200 cursor-pointer"
                >
                  {simLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Eye className="w-4 h-4" />}
                  Simular
                </button>
                <button
                  type="button"
                  onClick={() => setReplaceModalConfig({ open: true, source: 'direct', clearMarkups: false, clearNonItem: false })}
                  className="px-3 py-2 rounded-xl border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-800 text-[13px] font-bold cursor-pointer"
                >
                  Substituir Tudo
                </button>
                <button
                  type="button"
                  onClick={() =>
                    launchApplyJob({
                      action_type: 'APPLY_ITEMS',
                      itemsPayload: editedList.map((e) => ({ cod_item: e.item.cod_item, target_price: e.target_price })),
                      allow_markup: true,
                    })
                  }
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold cursor-pointer"
                >
                  <CheckCircle2 className="w-4 h-4" />
                  Aplicar
                </button>
              </>
            )}
            {checkedItemIds.size > 0 && (
              <button
                type="button"
                onClick={() => {
                  if (!confirm(`Remover regras vigentes dos ${checkedItemIds.size} itens marcados nos ${selectedPdvsList.length} PDVs?`)) return;
                  launchApplyJob({
                    action_type: 'REMOVE_ITEMS',
                    itemsPayload: Array.from(checkedItemIds).map((id) => ({ cod_item: id })),
                  });
                }}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-[13px] font-bold cursor-pointer"
              >
                <Trash2 className="w-4 h-4" />
                Remover ({checkedItemIds.size})
              </button>
            )}
          </div>
        </div>
      )}

      {/* ── Modal: Simulação Multi-PDV ──────────────────────────────────────── */}
      {showSimModal && simResult && (
        <div className="fixed inset-0 z-50 bg-black/40 backdrop-blur-xs flex items-center justify-center p-3">
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 w-full max-w-4xl max-h-[85vh] flex flex-col shadow-2xl overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <div>
                <h3 className="text-base font-bold text-slate-900 dark:text-slate-100">Simulação por PDV</h3>
                <p className="text-xs text-slate-500">
                  {simResult.summary.total_items} item(ns) × {simResult.summary.total_pdvs} PDV(s)
                </p>
              </div>
              <button type="button" onClick={() => setShowSimModal(false)} className="p-1.5 rounded-lg hover:bg-slate-100 cursor-pointer">
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="p-4 overflow-y-auto space-y-3 flex-1">
              {simResult.rows.map((r) => (
                <div key={r.cod_item} className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden">
                  <div className="px-3.5 py-2 bg-slate-50 dark:bg-slate-800/60 flex items-center justify-between gap-2 text-[13px]">
                    <span className="font-semibold truncate">{r.titulo}</span>
                    <span className="font-mono text-xs text-slate-500 shrink-0">Capa {fmtBRL(r.vlr_capa)}</span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left border-collapse text-[13px]">
                      <thead>
                        <tr className="border-b border-slate-100 dark:border-slate-800 text-xs font-semibold text-slate-400">
                          <th className="py-1.5 px-3">PDV</th>
                          <th className="py-1.5 px-3 text-right">Base PDV</th>
                          <th className="py-1.5 px-3 text-right">Regra Horus</th>
                          <th className="py-1.5 px-3 text-right">Preço Final</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800 font-mono">
                        {r.per_pdv.map((p) => (
                          <tr key={p.pdv_key}>
                            <td className="py-1.5 px-3 font-sans">#{p.cod_pdv} {p.desc_pdv}</td>
                            <td className="py-1.5 px-3 text-right">{fmtBRL(p.base_pdv)}</td>
                            <td className="py-1.5 px-3 text-right font-bold">
                              {p.requires_markup ? `+${fmtPct(p.calc_asc_pct, 4)} ASC` : `-${fmtPct(p.calc_desc_pct, 4)} DESC`}
                            </td>
                            <td className="py-1.5 px-3 text-right font-bold text-emerald-700">{fmtBRL(p.simulated_final)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ))}
            </div>
            <div className="px-5 py-3.5 border-t border-slate-100 dark:border-slate-800 flex justify-end gap-2">
              <button type="button" onClick={() => setShowSimModal(false)} className="px-4 py-2 rounded-xl border border-slate-200 text-[13px] font-semibold cursor-pointer">
                Fechar
              </button>
              <button
                type="button"
                onClick={() =>
                  launchApplyJob({
                    action_type: 'APPLY_ITEMS',
                    itemsPayload: editedList.map((e) => ({ cod_item: e.item.cod_item, target_price: e.target_price })),
                    allow_markup: true,
                  })
                }
                className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold cursor-pointer"
              >
                Confirmar &amp; Aplicar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── Modal: Inspeção PDV de 1 Item da Planilha ───────────────────────── */}
      {inspectItemRow && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-3">
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 w-full max-w-2xl max-h-[80vh] flex flex-col shadow-2xl overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <div className="min-w-0">
                <h3 className="text-sm font-bold truncate">{inspectItemRow.titulo}</h3>
                <p className="text-xs text-slate-500 font-mono">{inspectItemRow.isbn} · Capa {fmtBRL(inspectItemRow.vlr_capa)}</p>
              </div>
              <button type="button" onClick={() => setInspectItemRow(null)} className="p-1.5 rounded-lg hover:bg-slate-100 cursor-pointer">
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="p-4 overflow-y-auto">
              <table className="w-full text-left border-collapse text-[13px]">
                <thead>
                  <tr className="border-b border-slate-100 text-xs font-semibold text-slate-400">
                    <th className="py-2 px-2">PDV</th>
                    <th className="py-2 px-2 text-right">Base</th>
                    <th className="py-2 px-2 text-right">Regra</th>
                    <th className="py-2 px-2 text-right">Final</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800 font-mono">
                  {inspectItemRow.per_pdv.map((p) => (
                    <tr key={p.pdv_key}>
                      <td className="py-2 px-2 font-sans">#{p.cod_pdv} {p.desc_pdv}</td>
                      <td className="py-2 px-2 text-right">{fmtBRL(p.base_pdv)}</td>
                      <td className="py-2 px-2 text-right font-bold">
                        {p.requires_markup ? `+${fmtPct(p.calc_asc_pct, 4)}` : `-${fmtPct(p.calc_desc_pct, 4)}`}
                      </td>
                      <td className="py-2 px-2 text-right font-bold text-emerald-700">{fmtBRL(p.simulated_final)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ── Modal: Substituir Tudo nos PDVs ─────────────────────────────────── */}
      {replaceModalConfig.open && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-3">
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 w-full max-w-md p-5 space-y-4 shadow-2xl">
            <div className="space-y-1">
              <h3 className="text-base font-bold text-slate-900 dark:text-slate-100">
                Substituir tudo nos {selectedPdvsList.length} PDV(s)?
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Um backup completo será salvo automaticamente antes de limpar as regras atuais e gravar este lote.
              </p>
            </div>
            <div className="space-y-2 text-[13px]">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={replaceModalConfig.clearMarkups}
                  onChange={(e) => setReplaceModalConfig((p) => ({ ...p, clearMarkups: e.target.checked }))}
                  className="w-4 h-4 rounded accent-amber-600"
                />
                <span>Limpar também acréscimos de item</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={replaceModalConfig.clearNonItem}
                  onChange={(e) => setReplaceModalConfig((p) => ({ ...p, clearNonItem: e.target.checked }))}
                  className="w-4 h-4 rounded accent-rose-600"
                />
                <span className="text-rose-700 dark:text-rose-400 font-medium">Limpar também regras por Editora/Tipo</span>
              </label>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setReplaceModalConfig((p) => ({ ...p, open: false }))}
                className="px-4 py-2 rounded-xl border border-slate-200 text-[13px] font-semibold cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={() => {
                  const list =
                    replaceModalConfig.source === 'spreadsheet'
                      ? (sheetData?.matched || []).map((r) => ({ cod_item: r.cod_item, target_price: r.target_price }))
                      : editedList.map((e) => ({ cod_item: e.item.cod_item, target_price: e.target_price }));
                  launchApplyJob({
                    action_type: 'REPLACE_ALL_PDVS',
                    title: `Substituição Total (${list.length} itens em ${selectedPdvsList.length} PDVs)`,
                    itemsPayload: list,
                    allow_markup: true,
                    clear_markups_on_replace: replaceModalConfig.clearMarkups,
                    clear_non_item_on_replace: replaceModalConfig.clearNonItem,
                  });
                }}
                className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-[13px] font-bold cursor-pointer"
              >
                Backup &amp; Substituir
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
