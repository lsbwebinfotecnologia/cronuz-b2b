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
  ChevronUp,
  Eye,
  Loader2,
  Check,
  Percent,
  TrendingUp,
  X,
  Filter,
} from 'lucide-react';
import { toast } from 'sonner';
import { getToken } from '@/lib/auth';
import { CurrencyInput } from '@/components/CurrencyInput';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
const MAX_SHEET_BYTES = 10 * 1024 * 1024; // 10 MB (Regra Mandatória AGENTS.md)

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
  target_pdvs?: { cod_empresa: number; cod_filial: number; cod_pdv: number; desc_pdv: string }[];
}

// ── Format Helpers ────────────────────────────────────────────────────────────

function fmtBRL(v: number | null | undefined): string {
  const n = Number(v || 0);
  return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

function fmtPct(v: number | null | undefined, dec = 2): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
  return `${Number(v).toLocaleString('pt-BR', { minimumFractionDigits: dec, maximumFractionDigits: dec })}%`;
}

function fmtDateBR(iso?: string | null): string {
  if (!iso) return 'Sem vencimento';
  if (iso.startsWith('2055-12-31')) return '31/12/2055 (Sem data)';
  const parts = iso.slice(0, 10).split('-');
  if (parts.length === 3) return `${parts[2]}/${parts[1]}/${parts[0]}`;
  return iso;
}

const ACTION_LABELS: Record<string, string> = {
  APPLY_ITEMS: 'Precificação Direta',
  APPLY_SPREADSHEET: 'Importação Planilha',
  APPLY_SCOPE_RULE: 'Regra Editora/Assunto/Tipo',
  REMOVE_ITEMS: 'Remoção de Políticas',
  REPLACE_ALL_PDVS: 'Substituição Total de PDV',
  RESTORE_BACKUP: 'Restauração de Backup',
};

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

  // Filial de Referência + Multi-PDVs selecionados + Vigência
  const [selectedBranchKey, setSelectedBranchKey] = useState<string>('');
  const [refPdvKey, setRefPdvKey] = useState<string>('');
  const [selectedPdvKeys, setSelectedPdvKeys] = useState<string[]>([]);
  const [pdvDrawerOpen, setPdvDrawerOpen] = useState<boolean>(true);
  const [expirationMode, setExpirationMode] = useState<'NO_EXPIRATION' | 'DATE'>('NO_EXPIRATION');
  const [expirationDate, setExpirationDate] = useState<string>('');

  // Active Background Job & Progress Bar
  const [activeJob, setActiveJob] = useState<PricingJobStatus | null>(null);
  const pollTimerRef = useRef<NodeJS.Timeout | null>(null);

  // ── Tab 1: Direct Grid State ────────────────────────────────────────────────
  const [searchQ, setSearchQ] = useState('');
  const [filterEditora, setFilterEditora] = useState<CatalogOption | null>(null);
  const [editoraQuery, setEditoraQuery] = useState('');
  const [editoraOptions, setEditoraOptions] = useState<CatalogOption[]>([]);
  const [showEditoraDrop, setShowEditoraDrop] = useState(false);
  const [filterGenero, setFilterGenero] = useState<string>('');
  const [filterTipo, setFilterTipo] = useState<string>('');
  const [onlyWithStock, setOnlyWithStock] = useState<boolean>(true);
  const [onlyWithPolicy, setOnlyWithPolicy] = useState<boolean>(false);
  const [page, setPage] = useState<number>(1);
  const [pageSize] = useState<number>(50);
  const [itemsTotal, setItemsTotal] = useState<number>(0);
  const [items, setItems] = useState<HorusPricingItem[]>([]);
  const [loadingItems, setLoadingItems] = useState<boolean>(false);

  // Inline edits map: cod_item -> { target_price: number; item: HorusPricingItem }
  const [editedPrices, setEditedPrices] = useState<Record<number, { target_price: number; item: HorusPricingItem }>>({});
  const [checkedItemIds, setCheckedItemIds] = useState<Set<number>>(new Set());

  // Simulation Modal
  const [simLoading, setSimLoading] = useState(false);
  const [simResult, setSimResult] = useState<{ summary: any; rows: SimItemRow[] } | null>(null);
  const [showSimModal, setShowSimModal] = useState(false);
  const [inspectItemRow, setInspectItemRow] = useState<SimItemRow | null>(null);

  // Replace-All Confirm Modal
  const [replaceModalConfig, setReplaceModalConfig] = useState<{
    open: boolean;
    source: 'direct' | 'spreadsheet';
    clearMarkups: boolean;
    clearNonItem: boolean;
  }>({ open: false, source: 'direct', clearMarkups: false, clearNonItem: false });

  // ── Tab 2: Spreadsheet State ────────────────────────────────────────────────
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

  // ── Tab 3: Scope Rules State (Editora / Assunto / Grupo / Tipo) ─────────────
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

  // ── Tab 4: Active Policies & History/Backups State ──────────────────────────
  const [historySubTab, setHistorySubTab] = useState<'batches' | 'policies'>('batches');
  const [batches, setBatches] = useState<PricingJobStatus[]>([]);
  const [loadingBatches, setLoadingBatches] = useState(false);
  const [policies, setPolicies] = useState<ActivePolicyRow[]>([]);
  const [loadingPolicies, setLoadingPolicies] = useState(false);
  const [policyKindFilter, setPolicyKindFilter] = useState<'ALL' | 'DESC' | 'ASC'>('ALL');
  const [policyScopeFilter, setPolicyScopeFilter] = useState<'ALL' | 'ITEM' | 'EDIT' | 'TIPO'>('ALL');
  const [policySearchQ, setPolicySearchQ] = useState('');
  const [checkedPolicyKeys, setCheckedPolicyKeys] = useState<Set<string>>(new Set());

  const authHeaders = useCallback(() => {
    const token = getToken();
    return { Authorization: `Bearer ${token}` };
  }, []);

  // ── Derived Data ────────────────────────────────────────────────────────────
  const pdvsByBranch = useMemo(() => {
    const map: Record<string, { label: string; cod_empresa: number; cod_filial: number; pdvs: HorusPricingPdv[] }> = {};
    for (const p of pdvs) {
      const bk = `${p.cod_empresa}:${p.cod_filial}`;
      if (!map[bk]) {
        map[bk] = {
          label: `${p.nom_filial} (Emp ${p.cod_empresa} / Fil ${p.cod_filial})`,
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

  const branchPdvs = useMemo(() => {
    if (!selectedBranchKey) return pdvs;
    return pdvsByBranch[selectedBranchKey]?.pdvs || [];
  }, [selectedBranchKey, pdvsByBranch, pdvs]);

  const refPdv = useMemo(() => pdvs.find((p) => p.key === refPdvKey) || branchPdvs[0] || pdvs[0] || null, [pdvs, refPdvKey, branchPdvs]);

  const selectedPdvsPayload = useMemo(() => {
    const set = new Set(selectedPdvKeys);
    return pdvs
      .filter((p) => set.has(p.key) && p.ready)
      .map((p) => ({ cod_empresa: p.cod_empresa, cod_filial: p.cod_filial, cod_pdv: p.cod_pdv }));
  }, [pdvs, selectedPdvKeys]);

  const editedList = useMemo(() => Object.values(editedPrices), [editedPrices]);

  const editedAlertsSummary = useMemo(() => {
    let aboveBase = 0;
    let belowCost = 0;
    for (const entry of editedList) {
      const { target_price, item } = entry;
      if (target_price <= 0) continue;
      const baseInherited = Number((item.vlr_capa * (1 + (item.inherited_asc_pct || 0) / 100)).toFixed(2));
      if (target_price > baseInherited) aboveBase++;
      if (item.custo_medio > 0 && target_price < item.custo_medio) belowCost++;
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
      if (!res.ok) {
        throw new Error(data?.detail || `Erro HTTP ${res.status} ao carregar módulo de precificação.`);
      }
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
          setRefPdvKey(firstBranchPdvs[0].key);
          setSelectedPdvKeys(firstBranchPdvs.map((p) => p.key));
        } else if (pList.length > 0) {
          const ready = pList.filter((p) => p.ready);
          if (ready.length > 0) {
            setRefPdvKey(ready[0].key);
            setSelectedPdvKeys([ready[0].key]);
          }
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

  // ── Job Progress Polling ────────────────────────────────────────────────────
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
    } catch {
      // ignora silenciosamente no refresh secundário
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
                toast.success(`Lote #${job.id} concluído e 100% validado no Horus!`);
              } else {
                toast.warning(`Lote #${job.id} concluído com alertas na validação — confira os detalhes.`);
              }
            } else {
              toast.error(job.error_message || `Falha no lote #${job.id}.`);
            }
          }
        } catch {
          // tenta no próximo tick
        }
      };
      poll();
      pollTimerRef.current = setInterval(poll, 1200);
    },
    [authHeaders, stopPolling, loadBatches]
  );

  useEffect(() => {
    return () => stopPolling();
  }, [stopPolling]);

  // ── PDV Selection Shortcuts ─────────────────────────────────────────────────
  const selectAllBranchPdvs = () => {
    const keys = branchPdvs.filter((p) => p.ready).map((p) => p.key);
    setSelectedPdvKeys(keys);
    if (keys.length > 0 && !keys.includes(refPdvKey)) setRefPdvKey(keys[0]);
    toast.success(`${keys.length} PDV(s) da filial selecionada marcados.`);
  };

  const selectAllGlobalPdvs = () => {
    const keys = pdvs.filter((p) => p.ready).map((p) => p.key);
    setSelectedPdvKeys(keys);
    toast.success(`Todos os ${keys.length} PDVs de todas as filiais marcados.`);
  };

  const togglePdvKey = (key: string) => {
    setSelectedPdvKeys((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]));
  };

  const handleBranchChange = (newBk: string) => {
    setSelectedBranchKey(newBk);
    const bPdvs = pdvsByBranch[newBk]?.pdvs.filter((p) => p.ready) || [];
    if (bPdvs.length > 0) {
      setRefPdvKey(bPdvs[0].key);
      setSelectedPdvKeys(bPdvs.map((p) => p.key));
    }
    setPage(1);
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
    }, 250);
    return () => clearTimeout(t);
  }, [editoraQuery, showEditoraDrop, authHeaders]);

  // ── Direct Items Query (Tab 1) ──────────────────────────────────────────────
  const fetchItems = useCallback(
    async (targetPage = page) => {
      if (!selectedBranchParts) return;
      setLoadingItems(true);
      try {
        const params = new URLSearchParams();
        params.set('cod_empresa', String(selectedBranchParts.cod_empresa));
        params.set('cod_filial', String(selectedBranchParts.cod_filial));
        if (refPdv) params.set('cod_pdv', String(refPdv.cod_pdv));
        if (searchQ.trim()) params.set('q', searchQ.trim());
        if (filterEditora) params.set('cod_editora', String(filterEditora.code));
        if (filterGenero) params.set('cod_genero', filterGenero);
        if (filterTipo) params.set('cod_tipo', filterTipo);
        if (onlyWithStock) params.set('only_with_stock', 'true');
        if (onlyWithPolicy) params.set('only_with_policy', 'true');
        params.set('page', String(targetPage));
        params.set('page_size', String(pageSize));

        const res = await fetch(`${API_URL}/horus-pdv-pricing/items?${params.toString()}`, {
          headers: authHeaders(),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data?.detail || 'Erro ao buscar itens no Horus.');
        setItems(data.items || []);
        setItemsTotal(data.total || 0);
        setPage(targetPage);
      } catch (err: any) {
        toast.error(err?.message || 'Erro ao carregar itens.');
      } finally {
        setLoadingItems(false);
      }
    },
    [selectedBranchParts, refPdv, searchQ, filterEditora, filterGenero, filterTipo, onlyWithStock, onlyWithPolicy, page, pageSize, authHeaders]
  );

  useEffect(() => {
    if (!loadingBootstrap && selectedBranchParts) {
      fetchItems(1);
    }
  }, [loadingBootstrap, selectedBranchKey, refPdvKey]);

  // ── Validate Expiration Helper ──────────────────────────────────────────────
  const validateCommonInputs = (): boolean => {
    if (selectedPdvsPayload.length === 0) {
      toast.error('Selecione ao menos um PDV de destino.');
      return false;
    }
    if (expirationMode === 'DATE' && !expirationDate.trim()) {
      toast.error('Informe a data de vencimento ou selecione "Sem data (até 31/12/2055)".');
      return false;
    }
    return true;
  };

  // ── Simulate Edited Items Across All Selected PDVs ──────────────────────────
  const handleSimulateDirect = async () => {
    if (!validateCommonInputs()) return;
    if (editedList.length === 0) {
      toast.error('Informe o novo preço final em ao menos um item na grade.');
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
      if (!res.ok) throw new Error(data?.detail || 'Erro ao simular precificação.');
      setSimResult(data);
      setShowSimModal(true);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao simular.');
    } finally {
      setSimLoading(false);
    }
  };

  // ── Apply Direct / Replace All / Remove Items ───────────────────────────────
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
      if (!res.ok) throw new Error(data?.detail || 'Erro ao iniciar lote de precificação.');
      toast.success(`Lote #${data.batch_id} iniciado — acompanhando backup, gravação e validação...`);
      setShowSimModal(false);
      setReplaceModalConfig((p) => ({ ...p, open: false }));
      startPollingJob(data.batch_id);
      if (opts.action_type === 'APPLY_ITEMS') {
        setEditedPrices({});
      }
      if (opts.action_type === 'REMOVE_ITEMS') {
        setCheckedItemIds(new Set());
      }
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao iniciar job.');
    }
  };

  // ── Tab 2: Spreadsheet Upload & Parse ───────────────────────────────────────
  const handleSheetFileSelect = async (file: File | null) => {
    if (!file) return;
    if (file.size > MAX_SHEET_BYTES) {
      toast.error('O arquivo excede o limite máximo permitido de 10 MB para planilhas.');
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
      toast.success(`Planilha lida: ${data.summary?.matched_items || 0} item(ns) localizado(s) no Horus.`);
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

  // ── Tab 3: Scope Search & Apply ─────────────────────────────────────────────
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
    }, 250);
    return () => clearTimeout(timer);
  }, [activeTab, scopeType, scopeQuery, generos, tipos, authHeaders]);

  const handleApplyScopeRule = async () => {
    if (!validateCommonInputs()) return;
    if (selectedScopeEntities.length === 0) {
      toast.error('Selecione ao menos uma Editora, Assunto, Grupo ou Tipo.');
      return;
    }
    if (scopeOperation !== 'REMOVE' && scopeValue <= 0) {
      toast.error('Informe um valor ou percentual maior que zero.');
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
      if (!res.ok) throw new Error(data?.detail || 'Erro ao aplicar regra por escopo.');
      toast.success(`Lote #${data.batch_id} iniciado — acompanhando progresso e validação...`);
      startPollingJob(data.batch_id);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao aplicar regra.');
    } finally {
      setSubmittingScope(false);
    }
  };

  // ── Tab 4: Active Policies & Backups / Restore ──────────────────────────────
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
      if (!res.ok) throw new Error(data?.detail || 'Erro ao carregar políticas do PDV.');
      setPolicies(data.policies || []);
      setCheckedPolicyKeys(new Set());
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao buscar políticas.');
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
    if (toRemove.length === 0) {
      toast.error('Marque ao menos uma política na tabela para remover.');
      return;
    }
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
      if (!res.ok) throw new Error(data?.detail || 'Erro ao remover políticas.');
      toast.success(`Remoção iniciada (Lote #${data.batch_id}) com backup prévio.`);
      startPollingJob(data.batch_id);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao iniciar remoção.');
    }
  };

  const handleRestoreBackup = async (batchId: number) => {
    if (!confirm(`Deseja restaurar no Horus exatamente o backup salvo antes do Lote #${batchId}?\n\nUm novo backup do estado atual também será gravado antes da reversão.`)) {
      return;
    }
    try {
      const res = await fetch(`${API_URL}/horus-pdv-pricing/batches/${batchId}/restore`, {
        method: 'POST',
        headers: authHeaders(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || 'Erro ao restaurar backup.');
      toast.success(`Restauração do Lote #${batchId} iniciada (Lote #${data.batch_id})!`);
      startPollingJob(data.batch_id);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao restaurar backup.');
    }
  };

  // ── Render ──────────────────────────────────────────────────────────────────
  const totalPages = Math.max(1, Math.ceil(itemsTotal / pageSize));

  if (loadingBootstrap) {
    return (
      <div className="p-4 md:p-6 flex flex-col items-center justify-center min-h-[60vh] gap-3">
        <Loader2 className="w-8 h-8 animate-spin text-indigo-600" />
        <p className="text-sm font-medium text-slate-600 dark:text-slate-300">
          Conectando ao Horus Direct e carregando filiais e PDVs...
        </p>
      </div>
    );
  }

  if (bootstrapError) {
    return (
      <div className="p-4 md:p-6 max-w-2xl mx-auto mt-8">
        <div className="rounded-2xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/30 p-5 space-y-3">
          <div className="flex items-center gap-2 text-rose-700 dark:text-rose-300 font-bold text-base">
            <AlertTriangle className="w-5 h-5 shrink-0" />
            <span>Não foi possível inicializar a Precificação de PDV</span>
          </div>
          <p className="text-sm text-rose-800 dark:text-rose-200">{bootstrapError}</p>
          <button
            type="button"
            onClick={loadBootstrap}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-[13px] font-semibold cursor-pointer"
          >
            <RefreshCw className="w-4 h-4" />
            Tentar novamente
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-3 md:p-6 space-y-4 max-w-[1600px] mx-auto">
      {/* ── Cabeçalho Principal ─────────────────────────────────────────────── */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-2xl bg-indigo-600 text-white shadow-sm shrink-0">
            <Tag className="w-5 h-5" />
          </div>
          <div>
            <h1 className="text-base md:text-lg font-bold text-slate-900 dark:text-slate-100 leading-tight">
              Precificação Direta de PDV (Horus Direct)
            </h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Cálculo automático de desconto/acréscimo obedecendo o preço final por PDV, com backup e validação no Horus.
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={loadBootstrap}
          className="inline-flex items-center justify-center gap-2 px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-[13px] font-semibold text-slate-700 dark:text-slate-200 cursor-pointer shrink-0"
        >
          <RefreshCw className="w-4 h-4" />
          Atualizar PDVs
        </button>
      </div>

      {/* ── Barra de Progresso & Validação Pós-Execução (Tempo Real) ────────── */}
      {activeJob && (
        <div
          className={`rounded-2xl border p-4 shadow-sm transition-all ${
            activeJob.status === 'FAILED'
              ? 'border-rose-300 bg-rose-50/80 dark:border-rose-800 dark:bg-rose-950/30'
              : activeJob.status === 'COMPLETED'
              ? 'border-emerald-300 bg-emerald-50/80 dark:border-emerald-800 dark:bg-emerald-950/30'
              : 'border-indigo-300 bg-indigo-50/70 dark:border-indigo-800 dark:bg-indigo-950/30'
          }`}
        >
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-2">
            <div className="flex items-center gap-2.5 min-w-0">
              {activeJob.status === 'COMPLETED' ? (
                <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
              ) : activeJob.status === 'FAILED' ? (
                <XCircle className="w-5 h-5 text-rose-600 shrink-0" />
              ) : (
                <Loader2 className="w-5 h-5 text-indigo-600 animate-spin shrink-0" />
              )}
              <div className="min-w-0">
                <p className="text-sm font-bold text-slate-900 dark:text-slate-100 truncate">
                  Lote #{activeJob.id} — {activeJob.title}
                </p>
                <p className="text-xs text-slate-600 dark:text-slate-300">
                  {activeJob.progress_stage || activeJob.status}
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0 flex-wrap">
              <span className="px-2.5 py-1 rounded-lg bg-white/90 dark:bg-slate-900 text-xs font-bold font-mono text-slate-800 dark:text-slate-200 border border-slate-200 dark:border-slate-700">
                {activeJob.progress_pct}% ({activeJob.processed_operations}/{activeJob.total_operations})
              </span>
              {activeJob.has_backup && (
                <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-800 text-white text-xs font-semibold">
                  <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
                  Backup: {activeJob.backup_counts?.desc_rows || 0}D / {activeJob.backup_counts?.asc_rows || 0}A
                </span>
              )}
              {(activeJob.status === 'COMPLETED' || activeJob.status === 'FAILED') && (
                <button
                  type="button"
                  onClick={() => setActiveJob(null)}
                  className="p-1.5 rounded-lg hover:bg-black/10 text-slate-600 dark:text-slate-300 cursor-pointer"
                  title="Fechar aviso"
                >
                  <X className="w-4 h-4" />
                </button>
              )}
            </div>
          </div>

          <div className="w-full h-2.5 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
            <div
              className={`h-full transition-all duration-300 rounded-full ${
                activeJob.status === 'FAILED'
                  ? 'bg-rose-600'
                  : activeJob.status === 'COMPLETED'
                  ? 'bg-emerald-600'
                  : 'bg-indigo-600'
              }`}
              style={{ width: `${Math.max(4, activeJob.progress_pct)}%` }}
            />
          </div>

          {activeJob.status === 'COMPLETED' && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                {activeJob.validation_report?.verified ? (
                  <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 text-white font-bold">
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    100% Validado no Horus ({activeJob.validation_report.matched_ops}/{activeJob.validation_report.checked_ops})
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-amber-600 text-white font-bold">
                    <AlertTriangle className="w-3.5 h-3.5" />
                    Validação: {activeJob.validation_report?.matched_ops || 0}/{activeJob.validation_report?.checked_ops || 0} conferidos
                  </span>
                )}
                {activeJob.summary?.discounts_written > 0 && (
                  <span className="px-2 py-1 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 font-semibold text-slate-700 dark:text-slate-200">
                    Descontos gravados: {activeJob.summary.discounts_written}
                  </span>
                )}
                {activeJob.summary?.markups_written > 0 && (
                  <span className="px-2 py-1 rounded-lg bg-amber-100 dark:bg-amber-900/40 border border-amber-300 dark:border-amber-800 font-semibold text-amber-800 dark:text-amber-200">
                    Acréscimos gravados: {activeJob.summary.markups_written}
                  </span>
                )}
                {activeJob.summary?.removed_count > 0 && (
                  <span className="px-2 py-1 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 font-semibold text-slate-700 dark:text-slate-200">
                    Removidos: {activeJob.summary.removed_count}
                  </span>
                )}
              </div>
              {activeJob.has_backup && activeJob.action_type !== 'RESTORE_BACKUP' && (
                <button
                  type="button"
                  onClick={() => handleRestoreBackup(activeJob.id)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white font-semibold cursor-pointer"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  Desfazer (Restaurar Backup)
                </button>
              )}
            </div>
          )}

          {activeJob.error_message && (
            <p className="mt-2 text-xs font-medium text-rose-700 dark:text-rose-300">
              {activeJob.error_message}
            </p>
          )}
        </div>
      )}

      {/* ── Painel Persistente: Filial, PDVs de Destino & Vigência ──────────── */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm overflow-hidden">
        <div className="p-3.5 md:p-4 border-b border-slate-100 dark:border-slate-800 grid grid-cols-1 lg:grid-cols-12 gap-3 items-end">
          {/* Filial de Referência */}
          <div className="lg:col-span-4">
            <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1">
              <Building2 className="w-3.5 h-3.5 inline mr-1 text-indigo-600" />
              Filial de Referência (Custo, Saldo e Consulta)
            </label>
            <select
              value={selectedBranchKey}
              onChange={(e) => handleBranchChange(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] font-medium text-slate-800 dark:text-slate-100 focus:ring-2 focus:ring-indigo-500 outline-none"
            >
              {branches.map((b) => {
                const bk = `${b.cod_empresa}:${b.cod_filial}`;
                const cnt = pdvsByBranch[bk]?.pdvs.length || 0;
                return (
                  <option key={bk} value={bk}>
                    {b.nome} (Emp {b.cod_empresa} / Fil {b.cod_filial} — {cnt} PDVs)
                  </option>
                );
              })}
            </select>
          </div>

          {/* PDV de Referência para exibição na grade */}
          <div className="lg:col-span-3">
            <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1">
              <MonitorSmartphone className="w-3.5 h-3.5 inline mr-1 text-indigo-600" />
              PDV de Referência (Preços na Grade)
            </label>
            <select
              value={refPdvKey}
              onChange={(e) => setRefPdvKey(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] font-medium text-slate-800 dark:text-slate-100 focus:ring-2 focus:ring-indigo-500 outline-none"
            >
              {branchPdvs.map((p) => (
                <option key={p.key} value={p.key}>
                  #{p.cod_pdv} {p.desc_pdv} {p.active_asc_count > 0 ? `(+Acrésc)` : ''}
                </option>
              ))}
            </select>
          </div>

          {/* Vigência da Política */}
          <div className="lg:col-span-5">
            <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1">
              <Calendar className="w-3.5 h-3.5 inline mr-1 text-indigo-600" />
              Vigência da Precificação no Horus
            </label>
            <div className="flex flex-col sm:flex-row gap-2">
              <div className="inline-flex rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 p-1 shrink-0">
                <button
                  type="button"
                  onClick={() => setExpirationMode('NO_EXPIRATION')}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                    expirationMode === 'NO_EXPIRATION'
                      ? 'bg-indigo-600 text-white shadow-sm'
                      : 'text-slate-600 dark:text-slate-300 hover:bg-slate-200/60 dark:hover:bg-slate-700'
                  }`}
                >
                  Sem data (até 2055)
                </button>
                <button
                  type="button"
                  onClick={() => setExpirationMode('DATE')}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                    expirationMode === 'DATE'
                      ? 'bg-indigo-600 text-white shadow-sm'
                      : 'text-slate-600 dark:text-slate-300 hover:bg-slate-200/60 dark:hover:bg-slate-700'
                  }`}
                >
                  Com vencimento
                </button>
              </div>
              {expirationMode === 'DATE' && (
                <input
                  type="date"
                  value={expirationDate}
                  onChange={(e) => setExpirationDate(e.target.value)}
                  className="flex-1 px-3 py-1.5 rounded-xl border border-indigo-300 dark:border-indigo-700 bg-white dark:bg-slate-800 text-[13px] font-semibold text-slate-800 dark:text-slate-100 outline-none focus:ring-2 focus:ring-indigo-500"
                />
              )}
            </div>
          </div>
        </div>

        {/* Barra de Controle de PDVs de Destino */}
        <div className="px-3.5 md:px-4 py-2.5 bg-slate-50/80 dark:bg-slate-950/40 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 flex-wrap">
            <button
              type="button"
              onClick={() => setPdvDrawerOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 text-[13px] font-bold text-slate-800 dark:text-slate-100 cursor-pointer"
            >
              {pdvDrawerOpen ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
              PDVs de Destino Selecionados:
              <span className="px-2 py-0.5 rounded-lg bg-indigo-600 text-white text-xs font-bold">
                {selectedPdvsPayload.length} de {pdvs.filter((p) => p.ready).length}
              </span>
            </button>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <button
              type="button"
              onClick={selectAllBranchPdvs}
              className="px-3 py-1.5 rounded-lg bg-indigo-50 hover:bg-indigo-100 dark:bg-indigo-950/50 dark:hover:bg-indigo-900/60 text-indigo-700 dark:text-indigo-300 text-xs font-bold border border-indigo-200 dark:border-indigo-800 cursor-pointer"
            >
              Replicar: Todos os PDVs da Filial
            </button>
            <button
              type="button"
              onClick={selectAllGlobalPdvs}
              className="px-3 py-1.5 rounded-lg bg-emerald-50 hover:bg-emerald-100 dark:bg-emerald-950/50 dark:hover:bg-emerald-900/60 text-emerald-700 dark:text-emerald-300 text-xs font-bold border border-emerald-200 dark:border-emerald-800 cursor-pointer"
            >
              Replicar: Todas as Filiais (Todos PDVs)
            </button>
            <button
              type="button"
              onClick={() => setSelectedPdvKeys([])}
              className="px-3 py-1.5 rounded-lg bg-white hover:bg-slate-100 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 text-xs font-semibold border border-slate-200 dark:border-slate-700 cursor-pointer"
            >
              Limpar
            </button>
          </div>
        </div>

        {/* Grade Retrátil de PDVs agrupados por Filial */}
        {pdvDrawerOpen && (
          <div className="p-3.5 md:p-4 border-t border-slate-100 dark:border-slate-800 max-h-[260px] overflow-y-auto space-y-3">
            {Object.entries(pdvsByBranch).map(([bk, group]) => {
              const readyPdvs = group.pdvs.filter((p) => p.ready);
              const allChecked = readyPdvs.length > 0 && readyPdvs.every((p) => selectedPdvKeys.includes(p.key));
              const toggleGroup = () => {
                if (allChecked) {
                  const rm = new Set(readyPdvs.map((p) => p.key));
                  setSelectedPdvKeys((prev) => prev.filter((k) => !rm.has(k)));
                } else {
                  setSelectedPdvKeys((prev) => Array.from(new Set([...prev, ...readyPdvs.map((p) => p.key)])));
                }
              };
              return (
                <div key={bk} className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <button
                      type="button"
                      onClick={toggleGroup}
                      className="inline-flex items-center gap-2 text-xs font-bold text-slate-700 dark:text-slate-200 hover:text-indigo-600 cursor-pointer"
                    >
                      <span
                        className={`w-4 h-4 rounded flex items-center justify-center border ${
                          allChecked
                            ? 'bg-indigo-600 border-indigo-600 text-white'
                            : 'border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800'
                        }`}
                      >
                        {allChecked && <Check className="w-3 h-3" />}
                      </span>
                      {group.label}
                    </button>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-2 pl-1">
                    {group.pdvs.map((p) => {
                      const checked = selectedPdvKeys.includes(p.key);
                      return (
                        <label
                          key={p.key}
                          className={`flex items-center justify-between gap-2 px-3 py-2 rounded-xl border text-[13px] transition-colors cursor-pointer ${
                            !p.ready
                              ? 'opacity-50 cursor-not-allowed border-slate-200 bg-slate-100 dark:border-slate-800 dark:bg-slate-900'
                              : checked
                              ? 'border-indigo-400 bg-indigo-50/70 dark:border-indigo-600 dark:bg-indigo-950/40'
                              : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800/50'
                          }`}
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            <input
                              type="checkbox"
                              disabled={!p.ready}
                              checked={checked}
                              onChange={() => togglePdvKey(p.key)}
                              className="w-4 h-4 rounded accent-indigo-600 shrink-0"
                            />
                            <div className="min-w-0">
                              <p className="font-semibold text-slate-800 dark:text-slate-100 truncate">
                                #{p.cod_pdv} {p.desc_pdv}
                              </p>
                              <p className="text-xs text-slate-500 dark:text-slate-400 truncate">
                                Local {p.cod_local ?? 'N/D'} {p.nom_local ? `• ${p.nom_local}` : ''}
                              </p>
                            </div>
                          </div>
                          <div className="flex items-center gap-1 shrink-0">
                            {p.active_desc_count > 0 && (
                              <span
                                title={`${p.active_desc_count} descontos ativos`}
                                className="px-1.5 py-0.5 rounded bg-emerald-100 dark:bg-emerald-900/50 text-emerald-700 dark:text-emerald-300 text-xs font-bold font-mono"
                              >
                                -{p.active_desc_count}
                              </span>
                            )}
                            {p.active_asc_count > 0 && (
                              <span
                                title={`${p.active_asc_count} acréscimos ativos em NF_SERIEPARAM_ASC`}
                                className="px-1.5 py-0.5 rounded bg-amber-100 dark:bg-amber-900/50 text-amber-800 dark:text-amber-300 text-xs font-bold font-mono"
                              >
                                +{p.active_asc_count}
                              </span>
                            )}
                          </div>
                        </label>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* ── Abas de Operação ────────────────────────────────────────────────── */}
      <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
        {[
          { id: 'direct', label: 'Precificação Direta (Grade)', icon: Tag },
          { id: 'spreadsheet', label: 'Planilha (Lote Excel/CSV)', icon: FileSpreadsheet },
          { id: 'scope', label: 'Por Editora / Assunto / Tipo', icon: Layers },
          { id: 'history', label: 'Políticas Ativas & Backups', icon: History },
        ].map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id as any)}
              className={`inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-[13px] font-bold whitespace-nowrap transition-all cursor-pointer ${
                active
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800'
              }`}
            >
              <Icon className="w-4 h-4" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* ABA 1: PRECIFICAÇÃO DIRETA (GRADE EXCEL)                              */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {activeTab === 'direct' && (
        <div className="space-y-3">
          {/* Filtros */}
          <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 md:p-4 shadow-sm space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-3">
              <div className="lg:col-span-4">
                <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1">
                  Buscar (ISBN, vários ISBNs, Cód. Item ou Título)
                </label>
                <div className="relative">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={searchQ}
                    onChange={(e) => setSearchQ(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && fetchItems(1)}
                    placeholder="Ex: 9786555116274 ou título..."
                    className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] text-slate-800 dark:text-slate-100 outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
              </div>

              {/* Editora Search */}
              <div className="lg:col-span-3 relative">
                <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1">
                  Editora
                </label>
                <div className="relative">
                  <input
                    type="text"
                    value={filterEditora ? `${filterEditora.code} - ${filterEditora.name}` : editoraQuery}
                    onFocus={() => setShowEditoraDrop(true)}
                    onChange={(e) => {
                      setFilterEditora(null);
                      setEditoraQuery(e.target.value);
                      setShowEditoraDrop(true);
                    }}
                    placeholder="Filtrar editora..."
                    className="w-full px-3 py-2 pr-8 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] text-slate-800 dark:text-slate-100 outline-none focus:ring-2 focus:ring-indigo-500"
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
                      <div className="px-3 py-2 text-xs text-slate-500">Digite para buscar editoras...</div>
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
                          className="w-full text-left px-3 py-2 text-[13px] hover:bg-indigo-50 dark:hover:bg-indigo-950/40 text-slate-800 dark:text-slate-100 cursor-pointer"
                        >
                          <span className="font-mono text-xs text-slate-400 mr-1.5">#{ed.code}</span>
                          {ed.name}
                        </button>
                      ))
                    )}
                    <button
                      type="button"
                      onClick={() => setShowEditoraDrop(false)}
                      className="w-full text-center py-1.5 text-xs font-semibold text-slate-500 border-t border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer"
                    >
                      Fechar
                    </button>
                  </div>
                )}
              </div>

              {/* Assunto / Gênero */}
              <div className="lg:col-span-3">
                <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1">
                  Assunto / Gênero
                </label>
                <select
                  value={filterGenero}
                  onChange={(e) => setFilterGenero(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] text-slate-800 dark:text-slate-100 outline-none focus:ring-2 focus:ring-indigo-500"
                >
                  <option value="">Todos os assuntos</option>
                  {generos.map((g) => (
                    <option key={g.code} value={String(g.code)}>
                      {g.name}
                    </option>
                  ))}
                </select>
              </div>

              {/* Botão Filtrar */}
              <div className="lg:col-span-2 flex items-end">
                <button
                  type="button"
                  onClick={() => fetchItems(1)}
                  disabled={loadingItems}
                  className="w-full inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold shadow-sm cursor-pointer disabled:opacity-60"
                >
                  {loadingItems ? <Loader2 className="w-4 h-4 animate-spin" /> : <Filter className="w-4 h-4" />}
                  Filtrar Itens
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1 border-t border-slate-100 dark:border-slate-800">
              <div className="flex flex-wrap items-center gap-4 text-[13px]">
                <label className="inline-flex items-center gap-2 cursor-pointer text-slate-700 dark:text-slate-200 font-medium">
                  <input
                    type="checkbox"
                    checked={onlyWithStock}
                    onChange={(e) => setOnlyWithStock(e.target.checked)}
                    className="w-4 h-4 rounded accent-indigo-600"
                  />
                  Apenas com saldo na filial
                </label>
                <label className="inline-flex items-center gap-2 cursor-pointer text-slate-700 dark:text-slate-200 font-medium">
                  <input
                    type="checkbox"
                    checked={onlyWithPolicy}
                    onChange={(e) => setOnlyWithPolicy(e.target.checked)}
                    className="w-4 h-4 rounded accent-indigo-600"
                  />
                  Apenas com política ativa no PDV ref.
                </label>
              </div>
              <div className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                {itemsTotal.toLocaleString('pt-BR')} itens encontrados • Página {page} de {totalPages}
              </div>
            </div>
          </div>

          {/* Barra de Ações dos Itens Editados / Selecionados */}
          {(editedList.length > 0 || checkedItemIds.size > 0) && (
            <div className="rounded-2xl border border-indigo-200 dark:border-indigo-800 bg-indigo-50/70 dark:bg-indigo-950/40 p-3.5 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2 text-[13px]">
                {editedList.length > 0 && (
                  <span className="px-3 py-1 rounded-xl bg-indigo-600 text-white font-bold">
                    {editedList.length} item(ns) com novo preço pronto(s)
                  </span>
                )}
                {editedAlertsSummary.aboveBase > 0 && (
                  <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-xl bg-amber-100 dark:bg-amber-900/50 text-amber-800 dark:text-amber-200 text-xs font-bold border border-amber-300 dark:border-amber-700">
                    <AlertTriangle className="w-3.5 h-3.5" />
                    {editedAlertsSummary.aboveBase} acima da capa/base (gravará Acréscimo)
                  </span>
                )}
                {editedAlertsSummary.belowCost > 0 && (
                  <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-xl bg-rose-100 dark:bg-rose-900/50 text-rose-700 dark:text-rose-200 text-xs font-bold border border-rose-300 dark:border-rose-700">
                    <AlertTriangle className="w-3.5 h-3.5" />
                    {editedAlertsSummary.belowCost} abaixo do custo médio
                  </span>
                )}
                {checkedItemIds.size > 0 && (
                  <span className="px-2.5 py-1 rounded-xl bg-slate-800 text-white text-xs font-bold">
                    {checkedItemIds.size} marcado(s)
                  </span>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {editedList.length > 0 && (
                  <>
                    <button
                      type="button"
                      onClick={handleSimulateDirect}
                      disabled={simLoading}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white dark:bg-slate-900 border border-indigo-300 dark:border-indigo-700 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-50 text-[13px] font-bold cursor-pointer"
                    >
                      {simLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Eye className="w-4 h-4" />}
                      Simular nos {selectedPdvsPayload.length} PDVs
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
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-[13px] font-bold shadow-sm cursor-pointer"
                    >
                      <CheckCircle2 className="w-4 h-4" />
                      Aplicar nos PDVs
                    </button>
                    <button
                      type="button"
                      onClick={() => setReplaceModalConfig({ open: true, source: 'direct', clearMarkups: false, clearNonItem: false })}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-[13px] font-bold cursor-pointer"
                    >
                      <Trash2 className="w-4 h-4" />
                      Apagar Tudo &amp; Subir Estes
                    </button>
                  </>
                )}
                {checkedItemIds.size > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      if (!confirm(`Remover descontos e acréscimos vigentes dos ${checkedItemIds.size} itens marcados nos ${selectedPdvsPayload.length} PDVs selecionados? (Backup será salvo antes)`)) {
                        return;
                      }
                      launchApplyJob({
                        action_type: 'REMOVE_ITEMS',
                        itemsPayload: Array.from(checkedItemIds).map((id) => ({ cod_item: id })),
                      });
                    }}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-[13px] font-bold cursor-pointer"
                  >
                    <Trash2 className="w-4 h-4" />
                    Remover Políticas ({checkedItemIds.size})
                  </button>
                )}
              </div>
            </div>
          )}

          {/* Tabela Excel de Itens */}
          <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-700 text-xs font-bold text-slate-600 dark:text-slate-300 uppercase tracking-wide">
                  <th className="py-2.5 px-3 w-10">
                    <input
                      type="checkbox"
                      checked={items.length > 0 && items.every((i) => checkedItemIds.has(i.cod_item))}
                      onChange={(e) => {
                        if (e.target.checked) {
                          setCheckedItemIds(new Set(items.map((i) => i.cod_item)));
                        } else {
                          setCheckedItemIds(new Set());
                        }
                      }}
                      className="w-4 h-4 rounded accent-indigo-600"
                    />
                  </th>
                  <th className="py-2.5 px-3">ISBN / Item</th>
                  <th className="py-2.5 px-3">Título / Editora / Assunto</th>
                  <th className="py-2.5 px-3 text-right">Saldo</th>
                  <th className="py-2.5 px-3 text-right">Capa</th>
                  <th className="py-2.5 px-3 text-right">Custo</th>
                  <th className="py-2.5 px-3 text-right">Política PDV Ref.</th>
                  <th className="py-2.5 px-3 text-right">Preço Atual</th>
                  <th className="py-2.5 px-3 w-44">Novo Preço Final</th>
                  <th className="py-2.5 px-3 text-right">Cálculo / Margem</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                {loadingItems ? (
                  <tr>
                    <td colSpan={10} className="py-12 text-center text-slate-500">
                      <Loader2 className="w-6 h-6 animate-spin inline mr-2 text-indigo-600" />
                      Consultando Horus SQL Direct...
                    </td>
                  </tr>
                ) : items.length === 0 ? (
                  <tr>
                    <td colSpan={10} className="py-12 text-center text-slate-500">
                      Nenhum item encontrado com os filtros atuais.
                    </td>
                  </tr>
                ) : (
                  items.map((it) => {
                    const edited = editedPrices[it.cod_item];
                    const newPrice = edited?.target_price ?? 0;
                    const baseInherited = Number((it.vlr_capa * (1 + (it.inherited_asc_pct || 0) / 100)).toFixed(2));
                    const isEdited = newPrice > 0;
                    const isAboveBase = isEdited && newPrice > baseInherited;
                    const isBelowCost = isEdited && it.custo_medio > 0 && newPrice < it.custo_medio;
                    const calcDescPct = isEdited && !isAboveBase && baseInherited > 0
                      ? Number((((baseInherited - newPrice) / baseInherited) * 100).toFixed(4))
                      : 0;
                    const calcAscPct = isEdited && isAboveBase && it.vlr_capa > 0
                      ? Number((((newPrice / it.vlr_capa) - 1) * 100).toFixed(4))
                      : 0;
                    const projMargin = isEdited && it.custo_medio > 0
                      ? Number((((newPrice - it.custo_medio) / newPrice) * 100).toFixed(1))
                      : null;

                    return (
                      <tr
                        key={it.cod_item}
                        className={`transition-colors ${
                          isEdited
                            ? isAboveBase
                              ? 'bg-amber-50/70 dark:bg-amber-950/20'
                              : isBelowCost
                              ? 'bg-rose-50/60 dark:bg-rose-950/20'
                              : 'bg-indigo-50/50 dark:bg-indigo-950/20'
                            : 'hover:bg-slate-50/80 dark:hover:bg-slate-800/40'
                        }`}
                      >
                        <td className="py-2.5 px-3">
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
                        <td className="py-2.5 px-3 font-mono whitespace-nowrap">
                          <div className="font-semibold text-slate-900 dark:text-slate-100">{it.isbn || '—'}</div>
                          <div className="text-xs text-slate-500">#{it.cod_item}</div>
                        </td>
                        <td className="py-2.5 px-3 max-w-[280px]">
                          <div className="font-semibold text-slate-900 dark:text-slate-100 truncate" title={it.titulo}>
                            {it.titulo}
                          </div>
                          <div className="text-xs text-slate-500 dark:text-slate-400 truncate">
                            {it.nom_editora || 'Sem editora'}
                            {it.nom_genero ? ` • ${it.nom_genero}` : ''}
                          </div>
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono font-semibold text-slate-700 dark:text-slate-200">
                          {it.saldo_filial}
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono font-semibold text-slate-900 dark:text-slate-100">
                          {fmtBRL(it.vlr_capa)}
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono text-slate-600 dark:text-slate-300">
                          {it.custo_medio > 0 ? fmtBRL(it.custo_medio) : '—'}
                        </td>
                        <td className="py-2.5 px-3 text-right whitespace-nowrap">
                          <div className="flex flex-col items-end gap-0.5">
                            {it.active_asc_pct > 0 && (
                              <span className="px-1.5 py-0.5 rounded bg-amber-100 dark:bg-amber-900/50 text-amber-800 dark:text-amber-200 text-xs font-bold font-mono">
                                +{fmtPct(it.active_asc_pct, 2)} ({it.active_asc_scope})
                              </span>
                            )}
                            {it.active_desc_pct > 0 && (
                              <span className="px-1.5 py-0.5 rounded bg-emerald-100 dark:bg-emerald-900/50 text-emerald-700 dark:text-emerald-200 text-xs font-bold font-mono">
                                -{fmtPct(it.active_desc_pct, 2)} ({it.active_desc_scope})
                              </span>
                            )}
                            {it.active_asc_pct === 0 && it.active_desc_pct === 0 && (
                              <span className="text-xs text-slate-400">Sem regra</span>
                            )}
                          </div>
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono">
                          <div className="font-bold text-slate-900 dark:text-slate-100">{fmtBRL(it.preco_atual_pdv)}</div>
                          {it.margem_atual_pct !== null && (
                            <div className="text-xs text-slate-500">Mg {fmtPct(it.margem_atual_pct, 1)}</div>
                          )}
                        </td>
                        <td className="py-2.5 px-3">
                          <div className="flex items-center gap-1">
                            <CurrencyInput
                              value={newPrice}
                              allowEmpty
                              prefixStr="R$ "
                              placeholder="R$ 0,00"
                              onChangeValue={(val) => {
                                setEditedPrices((prev) => {
                                  const next = { ...prev };
                                  if (val <= 0) {
                                    delete next[it.cod_item];
                                  } else {
                                    next[it.cod_item] = { target_price: val, item: it };
                                  }
                                  return next;
                                });
                              }}
                              className="w-32 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] font-mono font-bold text-right text-slate-900 dark:text-slate-100 focus:ring-2 focus:ring-indigo-500 outline-none"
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
                                title="Limpar edição"
                              >
                                <X className="w-4 h-4" />
                              </button>
                            )}
                          </div>
                        </td>
                        <td className="py-2.5 px-3 text-right whitespace-nowrap">
                          {isEdited ? (
                            <div className="flex flex-col items-end gap-0.5">
                              {isAboveBase ? (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-amber-600 text-white text-xs font-bold font-mono">
                                  <TrendingUp className="w-3 h-3" />
                                  +{fmtPct(calcAscPct, 2)} Acrésc.
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-indigo-600 text-white text-xs font-bold font-mono">
                                  -{fmtPct(calcDescPct, 4)} Desc.
                                </span>
                              )}
                              {projMargin !== null && (
                                <span
                                  className={`text-xs font-bold font-mono ${
                                    isBelowCost ? 'text-rose-600 dark:text-rose-400' : 'text-emerald-700 dark:text-emerald-400'
                                  }`}
                                >
                                  Mg {fmtPct(projMargin, 1)} {isBelowCost ? '⚠ Abaixo custo' : ''}
                                </span>
                              )}
                            </div>
                          ) : (
                            <span className="text-xs text-slate-400">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          {/* Paginação */}
          {totalPages > 1 && (
            <div className="flex items-center justify-between px-2 text-[13px]">
              <button
                type="button"
                disabled={page <= 1 || loadingItems}
                onClick={() => fetchItems(page - 1)}
                className="px-3.5 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 font-semibold text-slate-700 dark:text-slate-200 disabled:opacity-40 cursor-pointer"
              >
                Anterior
              </button>
              <span className="text-xs font-bold text-slate-600 dark:text-slate-300">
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
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* ABA 2: IMPORTAÇÃO POR PLANILHA (LOTE EXCEL / CSV)                     */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {activeTab === 'spreadsheet' && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 md:p-5 shadow-sm space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h2 className="text-sm md:text-base font-bold text-slate-900 dark:text-slate-100">
                  Importar Planilha de Precificação (.xlsx ou .csv — até 10 MB)
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Colunas aceitas: <code className="font-mono">ISBN</code> (ou <code className="font-mono">COD_ITEM</code>) e <code className="font-mono">PRECO_FINAL</code> (ou <code className="font-mono">DESCONTO_PCT</code> / <code className="font-mono">ACRESCIMO</code>). O sistema ajusta automaticamente o desconto de cada PDV com acréscimo para obedecer o preço final.
                </p>
              </div>
              <button
                type="button"
                onClick={handleDownloadTemplate}
                className="inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 hover:bg-slate-100 text-[13px] font-bold text-slate-700 dark:text-slate-200 cursor-pointer shrink-0"
              >
                <Download className="w-4 h-4" />
                Baixar Modelo (.xlsx)
              </button>
            </div>

            <label className="flex flex-col items-center justify-center gap-2 p-6 rounded-2xl border-2 border-dashed border-indigo-300 dark:border-indigo-700 bg-indigo-50/40 dark:bg-indigo-950/20 hover:bg-indigo-50/70 transition-colors cursor-pointer">
              {parsingSheet ? (
                <>
                  <Loader2 className="w-8 h-8 text-indigo-600 animate-spin" />
                  <p className="text-sm font-bold text-indigo-700 dark:text-indigo-300">
                    Cruzando ISBNs e simulando regras nos {selectedPdvsPayload.length} PDVs selecionados...
                  </p>
                </>
              ) : (
                <>
                  <Upload className="w-8 h-8 text-indigo-600" />
                  <p className="text-sm font-bold text-slate-800 dark:text-slate-100">
                    {sheetFile ? `Arquivo selecionado: ${sheetFile.name}` : 'Clique para selecionar a planilha (.xlsx ou .csv)'}
                  </p>
                  <p className="text-xs text-slate-500">Limite máximo de 10 MB • até 25.000 linhas por lote</p>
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
              {/* KPIs da Planilha */}
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5">
                  <p className="text-xs font-bold text-slate-500">Itens Localizados</p>
                  <p className="text-lg font-bold text-emerald-600 font-mono">{sheetData.summary.matched_items}</p>
                </div>
                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5">
                  <p className="text-xs font-bold text-slate-500">Não Localizados</p>
                  <p className="text-lg font-bold text-rose-600 font-mono">{sheetData.summary.unmatched_items}</p>
                </div>
                <div className="rounded-2xl border border-amber-200 dark:border-amber-800 bg-amber-50/50 dark:bg-amber-950/20 p-3.5">
                  <p className="text-xs font-bold text-amber-800 dark:text-amber-300">Acima Capa/Base (Acrésc.)</p>
                  <p className="text-lg font-bold text-amber-700 dark:text-amber-300 font-mono">{sheetData.summary.items_above_base_alert}</p>
                </div>
                <div className="rounded-2xl border border-rose-200 dark:border-rose-800 bg-rose-50/50 dark:bg-rose-950/20 p-3.5">
                  <p className="text-xs font-bold text-rose-700 dark:text-rose-300">Abaixo do Custo</p>
                  <p className="text-lg font-bold text-rose-700 dark:text-rose-300 font-mono">{sheetData.summary.items_below_cost_alert}</p>
                </div>
                <div className="rounded-2xl border border-indigo-200 dark:border-indigo-800 bg-indigo-50/50 dark:bg-indigo-950/20 p-3.5">
                  <p className="text-xs font-bold text-indigo-700 dark:text-indigo-300">PDVs c/ Ajuste de Acrésc.</p>
                  <p className="text-lg font-bold text-indigo-700 dark:text-indigo-300 font-mono">{sheetData.summary.items_with_pdv_discount_diff}</p>
                </div>
              </div>

              {/* Barra de Confirmação e Ação da Planilha */}
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
                <div className="space-y-1">
                  <p className="text-sm font-bold text-slate-900 dark:text-slate-100">
                    Pronto para aplicar em {selectedPdvsPayload.length} PDV(s) • Vigência: {expirationMode === 'DATE' ? fmtDateBR(expirationDate) : '31/12/2055 (Sem data)'}
                  </p>
                  {sheetData.summary.items_above_base_alert > 0 && (
                    <label className="inline-flex items-center gap-2 text-xs font-semibold text-amber-800 dark:text-amber-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={sheetAllowMarkup}
                        onChange={(e) => setSheetAllowMarkup(e.target.checked)}
                        className="w-4 h-4 rounded accent-amber-600"
                      />
                      Autorizar gravação de Acréscimo (NF_SERIEPARAM_ASC) para os {sheetData.summary.items_above_base_alert} item(ns) acima da capa/base
                    </label>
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
                        itemsPayload: sheetData.matched.map((r) => ({
                          cod_item: r.cod_item,
                          target_price: r.target_price,
                        })),
                        allow_markup: sheetAllowMarkup,
                      })
                    }
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-[13px] font-bold shadow-sm cursor-pointer disabled:opacity-50"
                  >
                    <CheckCircle2 className="w-4 h-4" />
                    Atualizar / Subir Planilha
                  </button>
                  <button
                    type="button"
                    disabled={sheetData.matched.length === 0}
                    onClick={() => setReplaceModalConfig({ open: true, source: 'spreadsheet', clearMarkups: false, clearNonItem: false })}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-[13px] font-bold shadow-sm cursor-pointer disabled:opacity-50"
                  >
                    <Trash2 className="w-4 h-4" />
                    Apagar Tudo nos PDVs &amp; Subir
                  </button>
                  <button
                    type="button"
                    disabled={sheetData.matched.length === 0}
                    onClick={() => {
                      if (!confirm(`Remover políticas vigentes dos ${sheetData.matched.length} itens desta planilha nos ${selectedPdvsPayload.length} PDVs selecionados?`)) return;
                      launchApplyJob({
                        action_type: 'REMOVE_ITEMS',
                        title: `Remoção via Planilha ${sheetData.filename} (${sheetData.matched.length} itens)`,
                        itemsPayload: sheetData.matched.map((r) => ({ cod_item: r.cod_item })),
                      });
                    }}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-[13px] font-bold cursor-pointer disabled:opacity-50"
                  >
                    <Trash2 className="w-4 h-4" />
                    Remover Itens da Planilha
                  </button>
                </div>
              </div>

              {/* Tabela de Conferência da Planilha */}
              <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
                <table className="w-full border-collapse text-left">
                  <thead>
                    <tr className="bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-700 text-xs font-bold text-slate-600 dark:text-slate-300 uppercase">
                      <th className="py-2.5 px-3">ISBN / Item</th>
                      <th className="py-2.5 px-3">Título / Editora</th>
                      <th className="py-2.5 px-3 text-right">Capa</th>
                      <th className="py-2.5 px-3 text-right">Custo</th>
                      <th className="py-2.5 px-3 text-right">Preço Alvo</th>
                      <th className="py-2.5 px-3 text-right">Cálculo (PDV Ref.)</th>
                      <th className="py-2.5 px-3">Alertas / Detalhe PDVs</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                    {sheetData.matched.slice(0, 200).map((row) => {
                      const first = row.per_pdv[0];
                      return (
                        <tr key={row.cod_item} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                          <td className="py-2.5 px-3 font-mono whitespace-nowrap">
                            <div className="font-semibold text-slate-900 dark:text-slate-100">{row.isbn}</div>
                            <div className="text-xs text-slate-500">#{row.cod_item}</div>
                          </td>
                          <td className="py-2.5 px-3 max-w-[260px]">
                            <div className="font-semibold text-slate-900 dark:text-slate-100 truncate">{row.titulo}</div>
                            <div className="text-xs text-slate-500 truncate">{row.nom_editora}</div>
                          </td>
                          <td className="py-2.5 px-3 text-right font-mono">{fmtBRL(row.vlr_capa)}</td>
                          <td className="py-2.5 px-3 text-right font-mono text-slate-600 dark:text-slate-300">
                            {row.custo_medio ? fmtBRL(row.custo_medio) : '—'}
                          </td>
                          <td className="py-2.5 px-3 text-right font-mono font-bold text-indigo-700 dark:text-indigo-300">
                            {fmtBRL(first?.target_price)}
                          </td>
                          <td className="py-2.5 px-3 text-right font-mono whitespace-nowrap">
                            {first?.requires_markup ? (
                              <span className="px-2 py-0.5 rounded bg-amber-600 text-white text-xs font-bold">
                                +{fmtPct(first.calc_asc_pct, 4)} Acrésc.
                              </span>
                            ) : (
                              <span className="px-2 py-0.5 rounded bg-emerald-600 text-white text-xs font-bold">
                                -{fmtPct(first?.calc_desc_pct, 4)} Desc.
                              </span>
                            )}
                          </td>
                          <td className="py-2.5 px-3">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              {row.above_base_alert && (
                                <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-800 text-xs font-bold">
                                  Acima da base
                                </span>
                              )}
                              {row.below_cost_alert && (
                                <span className="px-2 py-0.5 rounded bg-rose-100 text-rose-700 text-xs font-bold">
                                  Abaixo do custo
                                </span>
                              )}
                              {row.has_pdv_diff && (
                                <span className="px-2 py-0.5 rounded bg-indigo-100 text-indigo-700 text-xs font-bold">
                                  % varia por PDV
                                </span>
                              )}
                              <button
                                type="button"
                                onClick={() => setInspectItemRow(row)}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 text-xs font-semibold text-slate-700 dark:text-slate-200 cursor-pointer"
                              >
                                <Eye className="w-3.5 h-3.5" />
                                Ver {row.per_pdv.length} PDVs
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                {sheetData.matched.length > 200 && (
                  <div className="p-3 text-center text-xs font-semibold text-slate-500 border-t border-slate-100 dark:border-slate-800">
                    Exibindo os primeiros 200 de {sheetData.matched.length} itens — todos serão processados ao confirmar.
                  </div>
                )}
              </div>

              {sheetData.unmatched.length > 0 && (
                <div className="rounded-2xl border border-rose-200 dark:border-rose-900 bg-rose-50/60 dark:bg-rose-950/20 p-4 space-y-2">
                  <p className="text-xs font-bold text-rose-800 dark:text-rose-300">
                    ISBNs / Códigos não encontrados no Horus ({sheetData.unmatched.length}):
                  </p>
                  <div className="flex flex-wrap gap-1.5 max-h-32 overflow-y-auto">
                    {sheetData.unmatched.map((u, i) => (
                      <span key={i} className="px-2 py-0.5 rounded bg-white dark:bg-slate-900 border border-rose-200 dark:border-rose-800 text-xs font-mono text-rose-700 dark:text-rose-300">
                        L{u.line}: {u.isbn}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* ABA 3: REGRAS POR EDITORA / ASSUNTO (GÊNERO) / GRUPO / TIPO           */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {activeTab === 'scope' && (
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 md:p-5 shadow-sm space-y-5">
          <div>
            <h2 className="text-sm md:text-base font-bold text-slate-900 dark:text-slate-100">
              Precificação em Massa por Editora, Assunto (Gênero), Grupo ou Tipo
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Aplique descontos, acréscimos, preço fixo ou remova políticas rapidamente para uma ou mais Editoras, Assuntos, Grupos ou Tipos nos {selectedPdvsPayload.length} PDV(s) selecionados.
            </p>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            {/* Coluna Esquerda: Seleção de Escopo */}
            <div className="lg:col-span-7 space-y-3">
              <div className="flex flex-wrap gap-2">
                {[
                  { id: 'EDIT', label: 'Por Editora' },
                  { id: 'GENERO', label: 'Por Assunto / Gênero' },
                  { id: 'GRUPO', label: 'Por Grupo' },
                  { id: 'TIPO', label: 'Por Tipo' },
                ].map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => {
                      setScopeType(opt.id as any);
                      setSelectedScopeEntities([]);
                      setScopeQuery('');
                    }}
                    className={`px-3.5 py-2 rounded-xl text-[13px] font-bold border cursor-pointer transition-colors ${
                      scopeType === opt.id
                        ? 'bg-indigo-600 text-white border-indigo-600'
                        : 'bg-slate-50 dark:bg-slate-800 text-slate-700 dark:text-slate-200 border-slate-200 dark:border-slate-700 hover:bg-slate-100'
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
                  placeholder={`Pesquisar ${scopeType === 'EDIT' ? 'editora' : scopeType === 'GENERO' ? 'assunto/gênero' : scopeType === 'GRUPO' ? 'grupo' : 'tipo'}...`}
                  className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>

              {/* Selecionados */}
              {selectedScopeEntities.length > 0 && (
                <div className="flex flex-wrap gap-1.5 p-2.5 rounded-xl bg-indigo-50/70 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-800">
                  {selectedScopeEntities.map((s) => (
                    <span
                      key={s.code}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-indigo-600 text-white text-xs font-bold"
                    >
                      #{s.code} {s.name}
                      <button
                        type="button"
                        onClick={() => setSelectedScopeEntities((prev) => prev.filter((x) => x.code !== s.code))}
                        className="hover:text-rose-200 cursor-pointer"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    </span>
                  ))}
                </div>
              )}

              {/* Lista de opções */}
              <div className="max-h-64 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-800 divide-y divide-slate-100 dark:divide-slate-800">
                {loadingScopeOptions ? (
                  <div className="p-6 text-center text-xs text-slate-500">
                    <Loader2 className="w-4 h-4 animate-spin inline mr-1.5" /> Buscando no Horus...
                  </div>
                ) : scopeSearchOptions.length === 0 ? (
                  <div className="p-6 text-center text-xs text-slate-500">Nenhum registro encontrado.</div>
                ) : (
                  scopeSearchOptions.map((opt) => {
                    const checked = selectedScopeEntities.some((x) => x.code === opt.code);
                    return (
                      <label
                        key={opt.code}
                        className="flex items-center gap-2.5 px-3 py-2 text-[13px] hover:bg-slate-50 dark:hover:bg-slate-800/50 cursor-pointer"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => {
                            if (checked) {
                              setSelectedScopeEntities((prev) => prev.filter((x) => x.code !== opt.code));
                            } else {
                              setSelectedScopeEntities((prev) => [...prev, opt]);
                            }
                          }}
                          className="w-4 h-4 rounded accent-indigo-600"
                        />
                        <span className="font-mono text-xs text-slate-400">#{opt.code}</span>
                        <span className="font-medium text-slate-800 dark:text-slate-100">{opt.name}</span>
                      </label>
                    );
                  })
                )}
              </div>
            </div>

            {/* Coluna Direita: Configuração da Operação */}
            <div className="lg:col-span-5 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40 p-4 space-y-4">
              <div>
                <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1.5">
                  Ação a Executar
                </label>
                <div className="grid grid-cols-2 gap-2">
                  {[
                    { id: 'DISCOUNT_PCT', label: 'Desconto (%)' },
                    { id: 'MARKUP_PCT', label: 'Acréscimo (%)' },
                    { id: 'FIXED_PRICE', label: 'Preço Fixo (R$)' },
                    { id: 'REMOVE', label: 'Remover Regras' },
                  ].map((op) => (
                    <button
                      key={op.id}
                      type="button"
                      onClick={() => {
                        setScopeOperation(op.id as any);
                        setScopeValue(0);
                      }}
                      className={`px-3 py-2 rounded-xl text-[13px] font-bold border cursor-pointer ${
                        scopeOperation === op.id
                          ? op.id === 'REMOVE'
                            ? 'bg-rose-600 text-white border-rose-600'
                            : op.id === 'MARKUP_PCT'
                            ? 'bg-amber-600 text-white border-amber-600'
                            : 'bg-indigo-600 text-white border-indigo-600'
                          : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 border-slate-200 dark:border-slate-700'
                      }`}
                    >
                      {op.label}
                    </button>
                  ))}
                </div>
              </div>

              {scopeOperation !== 'REMOVE' && (
                <div>
                  <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1">
                    {scopeOperation === 'FIXED_PRICE'
                      ? 'Preço Final Fixo (R$) nos PDVs'
                      : scopeOperation === 'DISCOUNT_PCT'
                      ? 'Percentual de Desconto (%)'
                      : 'Percentual de Acréscimo (%)'}
                  </label>
                  <CurrencyInput
                    value={scopeValue}
                    onChangeValue={setScopeValue}
                    prefixStr={scopeOperation === 'FIXED_PRICE' ? 'R$ ' : ''}
                    suffixStr={scopeOperation === 'FIXED_PRICE' ? '' : '%'}
                    max={scopeOperation === 'DISCOUNT_PCT' ? 99.99 : undefined}
                    className="w-full px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-sm font-mono font-bold text-slate-900 dark:text-slate-100 outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
              )}

              {(scopeType === 'EDIT' || scopeType === 'TIPO') && scopeOperation !== 'FIXED_PRICE' ? (
                <div className="space-y-1.5">
                  <label className="block text-xs font-bold text-slate-600 dark:text-slate-300">
                    Modo de Gravação no Horus
                  </label>
                  <div className="grid grid-cols-1 gap-2">
                    <label className="flex items-start gap-2 p-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 cursor-pointer">
                      <input
                        type="radio"
                        checked={scopeApplyMode === 'NATIVE_POLICY'}
                        onChange={() => setScopeApplyMode('NATIVE_POLICY')}
                        className="mt-1 accent-indigo-600"
                      />
                      <div className="text-xs">
                        <p className="font-bold text-slate-800 dark:text-slate-100">
                          Política Nativa ({scopeType === 'EDIT' ? "STA='EDIT'" : "STA='TIPO'"}) — Recomendado
                        </p>
                        <p className="text-slate-500">Grava 1 linha direta por {scopeType === 'EDIT' ? 'editora' : 'tipo'} no PDV (instantâneo e abrange futuros itens).</p>
                      </div>
                    </label>
                    <label className="flex items-start gap-2 p-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 cursor-pointer">
                      <input
                        type="radio"
                        checked={scopeApplyMode === 'EXPAND_ITEMS'}
                        onChange={() => setScopeApplyMode('EXPAND_ITEMS')}
                        className="mt-1 accent-indigo-600"
                      />
                      <div className="text-xs">
                        <p className="font-bold text-slate-800 dark:text-slate-100">
                          Expandir por Item (STA=&apos;ITEM&apos;)
                        </p>
                        <p className="text-slate-500">Gera regra individual por item (sobrescreve regras genéricas e ajusta acréscimos de cada PDV).</p>
                      </div>
                    </label>
                  </div>
                </div>
              ) : (
                <div className="p-3 rounded-xl bg-indigo-50 dark:bg-indigo-950/40 border border-indigo-200 dark:border-indigo-800 text-xs text-indigo-800 dark:text-indigo-200">
                  Este escopo será expandido automaticamente para os itens correspondentes (<strong>STA=&apos;ITEM&apos;</strong>) em cada PDV selecionado, com backup automático prévio.
                </div>
              )}

              {(scopeType === 'GENERO' || scopeType === 'GRUPO' || scopeOperation === 'FIXED_PRICE' || scopeApplyMode === 'EXPAND_ITEMS') && (
                <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 dark:text-slate-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={scopeOnlyStock}
                    onChange={(e) => setScopeOnlyStock(e.target.checked)}
                    className="w-4 h-4 rounded accent-indigo-600"
                  />
                  Apenas itens com saldo na filial de referência
                </label>
              )}

              <button
                type="button"
                disabled={submittingScope || selectedScopeEntities.length === 0}
                onClick={handleApplyScopeRule}
                className={`w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl text-[13px] font-bold text-white shadow-sm cursor-pointer disabled:opacity-50 ${
                  scopeOperation === 'REMOVE'
                    ? 'bg-rose-600 hover:bg-rose-700'
                    : 'bg-indigo-600 hover:bg-indigo-700'
                }`}
              >
                {submittingScope ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
                {scopeOperation === 'REMOVE'
                  ? `Remover nos ${selectedPdvsPayload.length} PDV(s)`
                  : `Aplicar nos ${selectedPdvsPayload.length} PDV(s) com Backup`}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* ABA 4: POLÍTICAS ATIVAS & HISTÓRICO / BACKUPS (ROLLBACK 1-CLIQUE)     */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {activeTab === 'history' && (
        <div className="space-y-4">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setHistorySubTab('batches')}
              className={`px-4 py-2 rounded-xl text-[13px] font-bold cursor-pointer ${
                historySubTab === 'batches'
                  ? 'bg-slate-900 dark:bg-indigo-600 text-white'
                  : 'bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 text-slate-700 dark:text-slate-200'
              }`}
            >
              <ShieldCheck className="w-4 h-4 inline mr-1.5" />
              Histórico de Execuções &amp; Backups
            </button>
            <button
              type="button"
              onClick={() => setHistorySubTab('policies')}
              className={`px-4 py-2 rounded-xl text-[13px] font-bold cursor-pointer ${
                historySubTab === 'policies'
                  ? 'bg-slate-900 dark:bg-indigo-600 text-white'
                  : 'bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 text-slate-700 dark:text-slate-200'
              }`}
            >
              <Percent className="w-4 h-4 inline mr-1.5" />
              Políticas Vigentes no PDV Ref.
            </button>
          </div>

          {historySubTab === 'batches' && (
            <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-700 text-xs font-bold text-slate-600 dark:text-slate-300 uppercase">
                    <th className="py-2.5 px-3">Lote / Data (BRT)</th>
                    <th className="py-2.5 px-3">Ação / Descrição</th>
                    <th className="py-2.5 px-3">Usuário</th>
                    <th className="py-2.5 px-3 text-right">PDVs / Ops</th>
                    <th className="py-2.5 px-3">Status &amp; Validação Horus</th>
                    <th className="py-2.5 px-3">Backup Salvo</th>
                    <th className="py-2.5 px-3 text-right">Reverter</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                  {loadingBatches ? (
                    <tr>
                      <td colSpan={7} className="py-10 text-center text-slate-500">
                        <Loader2 className="w-5 h-5 animate-spin inline mr-2" /> Carregando histórico...
                      </td>
                    </tr>
                  ) : batches.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="py-10 text-center text-slate-500">
                        Nenhum lote executado ainda.
                      </td>
                    </tr>
                  ) : (
                    batches.map((b) => (
                      <tr key={b.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                        <td className="py-2.5 px-3 whitespace-nowrap font-mono">
                          <div className="font-bold text-slate-900 dark:text-slate-100">#{b.id}</div>
                          <div className="text-xs text-slate-500">{b.created_at}</div>
                        </td>
                        <td className="py-2.5 px-3 max-w-[300px]">
                          <span className="inline-block px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-xs font-bold text-slate-700 dark:text-slate-200 mb-0.5">
                            {ACTION_LABELS[b.action_type] || b.action_type}
                          </span>
                          <div className="font-semibold text-slate-900 dark:text-slate-100 truncate" title={b.title}>
                            {b.title}
                          </div>
                          {b.expiration_date && (
                            <div className="text-xs text-slate-500">Vigência: {fmtDateBR(b.expiration_date)}</div>
                          )}
                        </td>
                        <td className="py-2.5 px-3 text-slate-700 dark:text-slate-300">{b.created_by_name || '—'}</td>
                        <td className="py-2.5 px-3 text-right font-mono">
                          <div className="font-bold">{b.total_pdvs} PDV(s)</div>
                          <div className="text-xs text-slate-500">
                            {b.processed_operations}/{b.total_operations} ops
                          </div>
                        </td>
                        <td className="py-2.5 px-3">
                          {b.status === 'COMPLETED' ? (
                            <div className="space-y-0.5">
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-100 dark:bg-emerald-900/50 text-emerald-800 dark:text-emerald-200 text-xs font-bold">
                                <CheckCircle2 className="w-3.5 h-3.5" />
                                {b.validation_report?.verified
                                  ? `Validado (${b.validation_report.matched_ops}/${b.validation_report.checked_ops})`
                                  : 'Concluído'}
                              </span>
                            </div>
                          ) : b.status === 'FAILED' ? (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-100 text-rose-700 text-xs font-bold">
                              <XCircle className="w-3.5 h-3.5" /> Falhou
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-indigo-100 text-indigo-700 text-xs font-bold">
                              <Loader2 className="w-3.5 h-3.5 animate-spin" /> {b.progress_pct}%
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 px-3 whitespace-nowrap text-xs font-mono">
                          {b.has_backup ? (
                            <div>
                              <span className="font-bold text-slate-800 dark:text-slate-100">
                                {b.backup_counts?.desc_rows || 0} desc • {b.backup_counts?.asc_rows || 0} acrésc
                              </span>
                              <div className="text-slate-500">{b.backup_mode}</div>
                            </div>
                          ) : (
                            <span className="text-slate-400">—</span>
                          )}
                        </td>
                        <td className="py-2.5 px-3 text-right whitespace-nowrap">
                          {b.has_backup && (
                            <button
                              type="button"
                              onClick={() => handleRestoreBackup(b.id)}
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-indigo-600 text-white text-xs font-bold transition-colors cursor-pointer"
                            >
                              <RotateCcw className="w-3.5 h-3.5" />
                              Restaurar Backup
                            </button>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}

          {historySubTab === 'policies' && (
            <div className="space-y-3">
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 flex flex-wrap items-end gap-3">
                <div className="flex-1 min-w-[200px]">
                  <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1">
                    Buscar política no PDV #{refPdv?.cod_pdv} ({refPdv?.desc_pdv})
                  </label>
                  <input
                    type="text"
                    value={policySearchQ}
                    onChange={(e) => setPolicySearchQ(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && loadPolicies()}
                    placeholder="ISBN, título, editora ou código..."
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1">Tipo</label>
                  <select
                    value={policyKindFilter}
                    onChange={(e) => setPolicyKindFilter(e.target.value as any)}
                    className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px]"
                  >
                    <option value="ALL">Descontos e Acréscimos</option>
                    <option value="DESC">Apenas Descontos</option>
                    <option value="ASC">Apenas Acréscimos</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1">Escopo</label>
                  <select
                    value={policyScopeFilter}
                    onChange={(e) => setPolicyScopeFilter(e.target.value as any)}
                    className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px]"
                  >
                    <option value="ALL">Todos</option>
                    <option value="ITEM">ITEM</option>
                    <option value="EDIT">EDITORA</option>
                    <option value="TIPO">TIPO</option>
                  </select>
                </div>
                <button
                  type="button"
                  onClick={loadPolicies}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold cursor-pointer"
                >
                  <Search className="w-4 h-4" />
                  Consultar
                </button>
                {checkedPolicyKeys.size > 0 && (
                  <button
                    type="button"
                    onClick={handleRemoveCheckedPolicies}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-[13px] font-bold cursor-pointer"
                  >
                    <Trash2 className="w-4 h-4" />
                    Remover {checkedPolicyKeys.size} nos {selectedPdvsPayload.length} PDVs
                  </button>
                )}
              </div>

              <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
                <table className="w-full border-collapse text-left">
                  <thead>
                    <tr className="bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-700 text-xs font-bold text-slate-600 dark:text-slate-300 uppercase">
                      <th className="py-2.5 px-3 w-10">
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
                      <th className="py-2.5 px-3">Tipo / Escopo</th>
                      <th className="py-2.5 px-3">Código / ISBN</th>
                      <th className="py-2.5 px-3">Descrição</th>
                      <th className="py-2.5 px-3 text-right">Capa</th>
                      <th className="py-2.5 px-3 text-right">Percentual</th>
                      <th className="py-2.5 px-3">Vigência</th>
                      <th className="py-2.5 px-3">Última Atualização</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                    {loadingPolicies ? (
                      <tr>
                        <td colSpan={8} className="py-10 text-center text-slate-500">
                          <Loader2 className="w-5 h-5 animate-spin inline mr-2" /> Carregando políticas do Horus...
                        </td>
                      </tr>
                    ) : policies.length === 0 ? (
                      <tr>
                        <td colSpan={8} className="py-10 text-center text-slate-500">
                          Nenhuma política ativa encontrada para os filtros selecionados.
                        </td>
                      </tr>
                    ) : (
                      policies.map((p) => {
                        const pk = `${p.table}:${p.sta}:${p.codigo}`;
                        return (
                          <tr key={pk} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                            <td className="py-2.5 px-3">
                              <input
                                type="checkbox"
                                checked={checkedPolicyKeys.has(pk)}
                                onChange={(e) => {
                                  setCheckedPolicyKeys((prev) => {
                                    const next = new Set(prev);
                                    if (e.target.checked) next.add(pk);
                                    else next.delete(pk);
                                    return next;
                                  });
                                }}
                                className="w-4 h-4 rounded accent-indigo-600"
                              />
                            </td>
                            <td className="py-2.5 px-3 whitespace-nowrap">
                              <span
                                className={`px-2 py-0.5 rounded text-xs font-bold mr-1 ${
                                  p.table === 'ASC'
                                    ? 'bg-amber-100 text-amber-800'
                                    : 'bg-emerald-100 text-emerald-800'
                                }`}
                              >
                                {p.table === 'ASC' ? 'ACRÉSC' : 'DESC'}
                              </span>
                              <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-xs font-bold font-mono text-slate-700 dark:text-slate-200">
                                {p.sta}
                              </span>
                            </td>
                            <td className="py-2.5 px-3 font-mono whitespace-nowrap">
                              <div className="font-semibold">{p.isbn || `#${p.codigo}`}</div>
                              {p.isbn && <div className="text-xs text-slate-500">#{p.codigo}</div>}
                            </td>
                            <td className="py-2.5 px-3 max-w-[280px] truncate font-medium">{p.label}</td>
                            <td className="py-2.5 px-3 text-right font-mono">{p.vlr_capa ? fmtBRL(p.vlr_capa) : '—'}</td>
                            <td className="py-2.5 px-3 text-right font-mono font-bold">
                              {p.table === 'ASC' ? `+${fmtPct(p.pct, 4)}` : `-${fmtPct(p.pct, 4)}`}
                            </td>
                            <td className="py-2.5 px-3 whitespace-nowrap text-xs">{fmtDateBR(p.dat_venc)}</td>
                            <td className="py-2.5 px-3 whitespace-nowrap text-xs text-slate-500">
                              {p.dat_ult_atl || '—'} {p.nom_usu ? `• ${p.nom_usu}` : ''}
                            </td>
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

      {/* ── Modal: Simulação Multi-PDV ──────────────────────────────────────── */}
      {showSimModal && simResult && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-3 md:p-6">
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 w-full max-w-5xl max-h-[88vh] flex flex-col shadow-2xl overflow-hidden">
            <div className="p-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
              <div>
                <h3 className="text-base font-bold text-slate-900 dark:text-slate-100">
                  Simulação por PDV — Conferência de Descontos &amp; Acréscimos
                </h3>
                <p className="text-xs text-slate-500">
                  {simResult.summary.total_items} item(ns) × {simResult.summary.total_pdvs} PDV(s) = {simResult.summary.total_operations} operações
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowSimModal(false)}
                className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="p-4 overflow-y-auto space-y-3 flex-1">
              {simResult.rows.map((r) => (
                <div key={r.cod_item} className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden">
                  <div className="px-3.5 py-2 bg-slate-50 dark:bg-slate-800/70 flex flex-wrap items-center justify-between gap-2 text-[13px]">
                    <div>
                      <span className="font-mono font-bold mr-2">{r.isbn}</span>
                      <span className="font-semibold text-slate-900 dark:text-slate-100">{r.titulo}</span>
                    </div>
                    <div className="flex items-center gap-2 font-mono text-xs">
                      <span>Capa: <strong>{fmtBRL(r.vlr_capa)}</strong></span>
                      <span>Custo: <strong>{fmtBRL(r.custo_medio)}</strong></span>
                    </div>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="border-b border-slate-100 dark:border-slate-800 text-xs font-bold text-slate-500">
                          <th className="py-1.5 px-3">PDV</th>
                          <th className="py-1.5 px-3 text-right">Acrésc. Herdado</th>
                          <th className="py-1.5 px-3 text-right">Base PDV</th>
                          <th className="py-1.5 px-3 text-right">Gravar no Horus</th>
                          <th className="py-1.5 px-3 text-right">Preço Final</th>
                          <th className="py-1.5 px-3 text-right">Margem</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px] font-mono">
                        {r.per_pdv.map((p) => (
                          <tr key={p.pdv_key}>
                            <td className="py-1.5 px-3 font-sans font-medium">
                              #{p.cod_pdv} {p.desc_pdv} <span className="text-xs text-slate-400">({p.nom_filial})</span>
                            </td>
                            <td className="py-1.5 px-3 text-right">
                              {p.inherited_asc_pct ? `+${fmtPct(p.inherited_asc_pct, 2)} (${p.inherited_asc_scope})` : '0%'}
                            </td>
                            <td className="py-1.5 px-3 text-right">{fmtBRL(p.base_pdv)}</td>
                            <td className="py-1.5 px-3 text-right font-bold">
                              {p.requires_markup ? (
                                <span className="text-amber-700 dark:text-amber-300">+{fmtPct(p.calc_asc_pct, 4)} (ASC)</span>
                              ) : (
                                <span className="text-indigo-700 dark:text-indigo-300">-{fmtPct(p.calc_desc_pct, 4)} (DESC)</span>
                              )}
                            </td>
                            <td className="py-1.5 px-3 text-right font-bold text-emerald-700 dark:text-emerald-300">
                              {fmtBRL(p.simulated_final)}
                            </td>
                            <td className={`py-1.5 px-3 text-right font-bold ${p.below_cost_alert ? 'text-rose-600' : 'text-slate-700 dark:text-slate-200'}`}>
                              {p.margin_pct !== null && p.margin_pct !== undefined ? fmtPct(p.margin_pct, 1) : '—'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ))}
            </div>
            <div className="p-4 border-t border-slate-200 dark:border-slate-800 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowSimModal(false)}
                className="px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-[13px] font-bold text-slate-700 dark:text-slate-200 cursor-pointer"
              >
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
                className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-[13px] font-bold cursor-pointer"
              >
                <CheckCircle2 className="w-4 h-4" />
                Confirmar &amp; Aplicar com Backup
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── Modal: Inspeção PDV a PDV de 1 Item da Planilha ─────────────────── */}
      {inspectItemRow && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-3">
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 w-full max-w-3xl max-h-[82vh] flex flex-col shadow-2xl overflow-hidden">
            <div className="p-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">
                  {inspectItemRow.isbn} — {inspectItemRow.titulo}
                </h3>
                <p className="text-xs text-slate-500">
                  Capa {fmtBRL(inspectItemRow.vlr_capa)} • Custo {fmtBRL(inspectItemRow.custo_medio)}
                </p>
              </div>
              <button type="button" onClick={() => setInspectItemRow(null)} className="p-1.5 rounded-lg hover:bg-slate-100 cursor-pointer">
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="p-4 overflow-y-auto">
              <table className="w-full text-left border-collapse text-[13px]">
                <thead>
                  <tr className="border-b border-slate-200 dark:border-slate-700 text-xs font-bold text-slate-500">
                    <th className="py-2 px-2">PDV</th>
                    <th className="py-2 px-2 text-right">Acrésc. Herdado</th>
                    <th className="py-2 px-2 text-right">Base PDV</th>
                    <th className="py-2 px-2 text-right">Regra Calculada</th>
                    <th className="py-2 px-2 text-right">Preço Final</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800 font-mono">
                  {inspectItemRow.per_pdv.map((p) => (
                    <tr key={p.pdv_key}>
                      <td className="py-2 px-2 font-sans font-medium">#{p.cod_pdv} {p.desc_pdv}</td>
                      <td className="py-2 px-2 text-right">{p.inherited_asc_pct ? `+${fmtPct(p.inherited_asc_pct, 2)}` : '0%'}</td>
                      <td className="py-2 px-2 text-right">{fmtBRL(p.base_pdv)}</td>
                      <td className="py-2 px-2 text-right font-bold">
                        {p.requires_markup ? `+${fmtPct(p.calc_asc_pct, 4)} ASC` : `-${fmtPct(p.calc_desc_pct, 4)} DESC`}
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

      {/* ── Modal: Confirmação de "Apagar Tudo nos PDVs & Subir Estes" ─────── */}
      {replaceModalConfig.open && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-3">
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-amber-300 dark:border-amber-800 w-full max-w-lg p-5 space-y-4 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="p-2 rounded-xl bg-amber-100 text-amber-700 shrink-0">
                <AlertTriangle className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900 dark:text-slate-100">
                  Apagar Tudo nos PDVs Selecionados e Subir Este Lote?
                </h3>
                <p className="text-xs text-slate-600 dark:text-slate-300 mt-1">
                  Antes de limpar os <strong>{selectedPdvsPayload.length} PDV(s)</strong>, o Cronuz fará automaticamente um <strong>backup completo</strong> de todos os descontos e acréscimos atuais no PostgreSQL para permitir reversão em 1 clique.
                </p>
              </div>
            </div>

            <div className="space-y-2 rounded-xl bg-slate-50 dark:bg-slate-800/60 p-3 text-[13px]">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={replaceModalConfig.clearMarkups}
                  onChange={(e) => setReplaceModalConfig((p) => ({ ...p, clearMarkups: e.target.checked }))}
                  className="w-4 h-4 rounded accent-amber-600"
                />
                <span>Limpar também acréscimos de item (NF_SERIEPARAM_ASC)</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={replaceModalConfig.clearNonItem}
                  onChange={(e) => setReplaceModalConfig((p) => ({ ...p, clearNonItem: e.target.checked }))}
                  className="w-4 h-4 rounded accent-rose-600"
                />
                <span className="text-rose-700 dark:text-rose-300 font-semibold">
                  Limpar também regras por Editora / Tipo (EDIT / TIPO) destes PDVs
                </span>
              </label>
            </div>

            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setReplaceModalConfig((p) => ({ ...p, open: false }))}
                className="px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-[13px] font-bold cursor-pointer"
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
                    title: `Substituição Total (${list.length} itens em ${selectedPdvsPayload.length} PDVs)`,
                    itemsPayload: list,
                    allow_markup: true,
                    clear_markups_on_replace: replaceModalConfig.clearMarkups,
                    clear_non_item_on_replace: replaceModalConfig.clearNonItem,
                  });
                }}
                className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-[13px] font-bold cursor-pointer"
              >
                Confirmar Backup &amp; Substituir Tudo
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
