'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  BookOpen,
  Building2,
  Calculator,
  Calendar,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardCheck,
  Download,
  Eye,
  FileSpreadsheet,
  Filter,
  HelpCircle,
  History,
  Layers,
  Loader2,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  Warehouse,
  X,
  XCircle,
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
  nom_editora: string;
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

// Estado de seleção de escopo de estoque (SDE) por filial
interface BranchStockSelection {
  enabled: boolean;
  mode: 'ALL_VENDAVEL' | 'ALL_LOCALS' | 'CUSTOM';
  selectedLocais: number[];
}

function fmtCurrency(val: number): string {
  return new Intl.NumberFormat('pt-BR', {
    style: 'currency',
    currency: 'BRL',
  }).format(val || 0);
}

function fmtInt(val: number): string {
  return new Intl.NumberFormat('pt-BR').format(Math.round(val || 0));
}

function fmtDateBR(iso: string | null | undefined): string {
  if (!iso) return 'Sem registro';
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

function supplierKey(emp: number, fil: number, forn: number): string {
  return `${emp}-${fil}-${forn}`;
}

function itemRowKey(it: SupplierItemRow): string {
  return `${it.cod_empresa}-${it.cod_filial}-${it.cod_ctr}-${it.cod_item}`;
}

export default function HorusConsignacaoFornecedoresPage() {
  const [activeTab, setActiveTab] = useState<'MASSIVE' | 'SUPPLIER_DETAIL' | 'BATCHES'>('MASSIVE');

  // Contexto inicial (filiais, locais do Horus, glossário)
  const [loadingContext, setLoadingContext] = useState(true);
  const [contextError, setContextError] = useState<string | null>(null);
  const [contextWarning, setContextWarning] = useState<string | null>(null);
  const [branches, setBranches] = useState<BranchOption[]>([]);
  const [glossary, setGlossary] = useState<GlossaryEntry[]>([]);
  const [showGlossary, setShowGlossary] = useState(false);

  // Filtros de Escopo Multi-Filial / Multi-Local
  const [selectedContractBranches, setSelectedContractBranches] = useState<string[]>([]);
  const [stockSelections, setStockSelections] = useState<Record<string, BranchStockSelection>>({});
  const [showFiltersPanel, setShowFiltersPanel] = useState(true);

  // Filtros de Período de Vendas (QV) e Proteções
  const [salesPeriodMode, setSalesPeriodMode] = useState<'LAST_SETTLEMENT' | 'DAYS' | 'CUSTOM'>('LAST_SETTLEMENT');
  const [salesDays, setSalesDays] = useState<number>(30);
  const [dateFrom, setDateFrom] = useState<string>(() => {
    const d = new Date();
    d.setDate(d.getDate() - 30);
    return d.toISOString().slice(0, 10);
  });
  const [dateTo, setDateTo] = useState<string>(() => new Date().toISOString().slice(0, 10));
  const [includeEventsInScc, setIncludeEventsInScc] = useState<boolean>(true);
  const [onlyWithSpa, setOnlyWithSpa] = useState<boolean>(true);
  const [multiSupplierStrategy, setMultiSupplierStrategy] = useState<'FIFO_OLDEST_CONTRACT' | 'FLAG_MANUAL_REVIEW'>('FIFO_OLDEST_CONTRACT');
  const [supplierSearch, setSupplierSearch] = useState<string>('');

  // Dados do Levantamento Massivo
  const [loadingSurvey, setLoadingSurvey] = useState(false);
  const [surveyError, setSurveyError] = useState<string | null>(null);
  const [surveySummary, setSurveySummary] = useState<SurveySummary | null>(null);
  const [suppliers, setSuppliers] = useState<SupplierSummaryRow[]>([]);
  const [spaItemsBySupplier, setSpaItemsBySupplier] = useState<Record<string, SupplierItemRow[]>>({});
  const [selectedSupplierKeys, setSelectedSupplierKeys] = useState<Set<string>>(new Set());

  // Dados da Visão Analítica (Fornecedor selecionado)
  const [focusedSupplier, setFocusedSupplier] = useState<SupplierSummaryRow | null>(null);
  const [loadingItems, setLoadingItems] = useState(false);
  const [supplierItems, setSupplierItems] = useState<SupplierItemRow[]>([]);
  const [itemSearch, setItemSearch] = useState<string>('');
  const [onlyItemsWithSpa, setOnlyItemsWithSpa] = useState<boolean>(false);
  const [editedQtyMap, setEditedQtyMap] = useState<Record<string, number>>({});
  const qtyInputRefs = useRef<Record<string, HTMLInputElement | null>>({});

  // Drawer Raio-X do Cálculo SPA
  const [xrayItem, setXrayItem] = useState<SupplierItemRow | null>(null);
  const [loadingXray, setLoadingXray] = useState(false);
  const [xrayData, setXrayData] = useState<ItemXRayData | null>(null);

  // Geração / Validação de Acerto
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

  // Histórico de Lotes
  const [loadingBatches, setLoadingBatches] = useState(false);
  const [auditBatches, setAuditBatches] = useState<AuditBatchRow[]>([]);

  const glossaryMap = useMemo(() => {
    const map: Record<string, GlossaryEntry> = {};
    for (const g of glossary) map[g.code] = g;
    return map;
  }, [glossary]);

  const branchNameMap = useMemo(() => {
    const m: Record<string, string> = {};
    for (const b of branches) m[branchKey(b.cod_empresa, b.cod_filial)] = b.nome;
    return m;
  }, [branches]);

  // ── 1. Carregar Contexto (Filiais + Locais do Horus + Glossário) ──────────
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
      if (!res.ok) {
        throw new Error(data.detail || 'Não foi possível carregar as configurações do módulo.');
      }

      const loadedBranches: BranchOption[] = Array.isArray(data.branches) ? data.branches : [];
      setBranches(loadedBranches);
      setGlossary(Array.isArray(data.glossary) ? data.glossary : []);
      if (data.warning) setContextWarning(data.warning);

      // Selecionar a primeira filial por padrão para contratos e estoque SDE
      if (loadedBranches.length > 0) {
        const firstKey = branchKey(loadedBranches[0].cod_empresa, loadedBranches[0].cod_filial);
        setSelectedContractBranches([firstKey]);
        const initStock: Record<string, BranchStockSelection> = {};
        loadedBranches.forEach((b, idx) => {
          const bk = branchKey(b.cod_empresa, b.cod_filial);
          const hasConfigured = Array.isArray(b.configured_locais) && b.configured_locais.length > 0;
          initStock[bk] = {
            enabled: idx === 0,
            mode: hasConfigured ? 'CUSTOM' : 'ALL_VENDAVEL',
            selectedLocais: hasConfigured ? [...b.configured_locais] : [],
          };
        });
        setStockSelections(initStock);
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

  // ── Helper para montar o payload de filtros atual ─────────────────────────
  const buildFilterPayload = useCallback(() => {
    const contractPairs: Array<[number, number]> = [];
    for (const bk of selectedContractBranches) {
      const [e, f] = bk.split('-').map(Number);
      if (e > 0 && f > 0) contractPairs.push([e, f]);
    }
    if (contractPairs.length === 0 && branches.length > 0) {
      contractPairs.push([branches[0].cod_empresa, branches[0].cod_filial]);
    }

    const scopes: Array<{ cod_empresa: number; cod_filial: number; cod_locais: number[] }> = [];
    let onlyVendavelWhenAll = true;

    for (const b of branches) {
      const bk = branchKey(b.cod_empresa, b.cod_filial);
      const sel = stockSelections[bk];
      if (!sel || !sel.enabled) continue;
      if (sel.mode === 'CUSTOM' && sel.selectedLocais.length > 0) {
        scopes.push({
          cod_empresa: b.cod_empresa,
          cod_filial: b.cod_filial,
          cod_locais: sel.selectedLocais,
        });
      } else if (sel.mode === 'ALL_LOCALS') {
        onlyVendavelWhenAll = false;
        scopes.push({
          cod_empresa: b.cod_empresa,
          cod_filial: b.cod_filial,
          cod_locais: [],
        });
      } else {
        scopes.push({
          cod_empresa: b.cod_empresa,
          cod_filial: b.cod_filial,
          cod_locais: [],
        });
      }
    }

    const user = getUser();
    return {
      company_id: user?.company_id || undefined,
      contract_branches: contractPairs,
      stock_scopes: scopes,
      only_vendavel_when_all_locals: onlyVendavelWhenAll,
      include_events_in_scc: includeEventsInScc,
      sales_period_mode: salesPeriodMode,
      days: salesDays,
      date_from: salesPeriodMode === 'CUSTOM' ? dateFrom : undefined,
      date_to: salesPeriodMode === 'CUSTOM' ? dateTo : undefined,
      multi_supplier_strategy: multiSupplierStrategy,
    };
  }, [
    branches,
    dateFrom,
    dateTo,
    includeEventsInScc,
    multiSupplierStrategy,
    salesDays,
    salesPeriodMode,
    selectedContractBranches,
    stockSelections,
  ]);

  // ── 2. Executar Levantamento Massivo ──────────────────────────────────────
  const runMassiveSurvey = useCallback(async () => {
    setLoadingSurvey(true);
    setSurveyError(null);
    setSelectedSupplierKeys(new Set());
    try {
      const token = getToken();
      const body = {
        ...buildFilterPayload(),
        search: supplierSearch.trim() || undefined,
        only_with_spa: onlyWithSpa,
      };
      const res = await fetch(`${API_URL}/horus-supplier-consignment/massive-survey`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || 'Não foi possível executar o levantamento de consignação.');
      }
      setSurveySummary(data.summary || null);
      setSuppliers(Array.isArray(data.suppliers) ? data.suppliers : []);
      setSpaItemsBySupplier(data.spa_items_by_supplier || {});
      toast.success(
        `Levantamento concluído: ${data.summary?.suppliers_with_spa ?? 0} fornecedor(es) com sugestão de acerto.`
      );
    } catch (err: any) {
      const msg = err?.message || 'Erro ao consultar o levantamento massivo.';
      setSurveyError(msg);
      toast.error(msg);
    } finally {
      setLoadingSurvey(false);
    }
  }, [buildFilterPayload, onlyWithSpa, supplierSearch]);

  // ── 3. Abrir Grade Analítica do Fornecedor ────────────────────────────────
  const openSupplierDetail = useCallback(
    async (sup: SupplierSummaryRow) => {
      setFocusedSupplier(sup);
      setActiveTab('SUPPLIER_DETAIL');
      setLoadingItems(true);
      setSupplierItems([]);
      setItemSearch('');
      try {
        const token = getToken();
        const body = {
          ...buildFilterPayload(),
          cod_empresa: sup.cod_empresa,
          cod_filial: sup.cod_filial,
          cod_fornecedor: sup.cod_fornecedor,
          only_with_spa: false,
        };
        const res = await fetch(`${API_URL}/horus-supplier-consignment/supplier-items`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify(body),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || 'Não foi possível carregar os itens deste fornecedor.');
        }
        const loaded: SupplierItemRow[] = Array.isArray(data.items) ? data.items : [];
        setSupplierItems(loaded);
        const initQty: Record<string, number> = {};
        for (const it of loaded) {
          initQty[itemRowKey(it)] = it.spa;
        }
        setEditedQtyMap(initQty);
      } catch (err: any) {
        toast.error(err?.message || 'Erro ao carregar itens do fornecedor.');
      } finally {
        setLoadingItems(false);
      }
    },
    [buildFilterPayload]
  );

  // ── 4. Abrir Raio-X do Cálculo SPA (1 Item) ───────────────────────────────
  const openItemXRay = useCallback(
    async (it: SupplierItemRow) => {
      setXrayItem(it);
      setXrayData(null);
      setLoadingXray(true);
      try {
        const token = getToken();
        const fp = buildFilterPayload();
        const res = await fetch(`${API_URL}/horus-supplier-consignment/item-xray`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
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
        if (!res.ok) {
          throw new Error(data.detail || 'Não foi possível carregar o Raio-X deste item.');
        }
        setXrayData(data);
      } catch (err: any) {
        toast.error(err?.message || 'Erro ao abrir Raio-X do item.');
      } finally {
        setLoadingXray(false);
      }
    },
    [buildFilterPayload, includeEventsInScc]
  );

  // ── 5. Carregar Histórico de Lotes ────────────────────────────────────────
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
      if (res.ok) {
        setAuditBatches(Array.isArray(data.batches) ? data.batches : []);
      }
    } catch {
      // silencioso
    } finally {
      setLoadingBatches(false);
    }
  }, []);

  useEffect(() => {
    if (activeTab === 'BATCHES') {
      loadAuditBatches();
    }
  }, [activeTab, loadAuditBatches]);

  // ── 6. Preparar e Confirmar Geração de Acerto (Por Fornecedor ou Geral) ──
  const triggerSupplierSettlement = (sup: SupplierSummaryRow) => {
    const skey = supplierKey(sup.cod_empresa, sup.cod_filial, sup.cod_fornecedor);
    const items = (spaItemsBySupplier[skey] || []).filter((it) => it.spa > 0);
    if (items.length === 0) {
      toast.warning('Este fornecedor não possui itens com sugestão de acerto (SPA > 0).');
      return;
    }
    setConfirmModalPayload({
      title: `Gerar Acerto — ${sup.nom_fornecedor}`,
      subtitle: `Contrato(s): ${sup.contracts.map((c) => `#${c}`).join(', ')} • ${items.length} item(ns)`,
      mode: 'SINGLE_SUPPLIER',
      items: items.map((it) => ({ ...it, qtd_acertar: Math.min(it.spa, it.scf) })),
    });
  };

  const triggerBulkSettlement = () => {
    const targetKeys =
      selectedSupplierKeys.size > 0
        ? Array.from(selectedSupplierKeys)
        : suppliers.filter((s) => s.total_spa > 0).map((s) => supplierKey(s.cod_empresa, s.cod_filial, s.cod_fornecedor));

    const allItems: Array<SupplierItemRow & { qtd_acertar: number }> = [];
    for (const skey of targetKeys) {
      const supItems = spaItemsBySupplier[skey] || [];
      for (const it of supItems) {
        if (it.spa > 0) {
          allItems.push({ ...it, qtd_acertar: Math.min(it.spa, it.scf) });
        }
      }
    }
    if (allItems.length === 0) {
      toast.warning('Nenhum fornecedor selecionado possui itens com sugestão de acerto (SPA > 0).');
      return;
    }
    setConfirmModalPayload({
      title: `Gerar Acerto Geral (${targetKeys.length} fornecedor${targetKeys.length > 1 ? 'es' : ''})`,
      subtitle: `${allItems.length} item(ns) no lote geral com revalidação anti-negativação em tempo real no Horus`,
      mode: 'BULK_SUPPLIERS',
      items: allItems,
    });
  };

  const triggerFocusedSupplierSettlement = () => {
    if (!focusedSupplier) return;
    const chosen: Array<SupplierItemRow & { qtd_acertar: number }> = [];
    for (const it of supplierItems) {
      const q = editedQtyMap[itemRowKey(it)] ?? 0;
      if (q > 0) {
        chosen.push({ ...it, qtd_acertar: Math.min(q, it.scf) });
      }
    }
    if (chosen.length === 0) {
      toast.warning('Informe pelo menos 1 item com quantidade a acertar maior que zero.');
      return;
    }
    setConfirmModalPayload({
      title: `Gerar Acerto — ${focusedSupplier.nom_fornecedor}`,
      subtitle: `${chosen.length} item(ns) conferidos com trava automática contra negativação`,
      mode: 'SINGLE_SUPPLIER',
      items: chosen,
    });
  };

  const executeSettlementValidation = async () => {
    if (!confirmModalPayload) return;
    setSubmittingSettlement(true);
    try {
      const token = getToken();
      const fp = buildFilterPayload();
      const res = await fetch(`${API_URL}/horus-supplier-consignment/generate-settlement`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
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
      if (!res.ok) {
        throw new Error(data.detail || 'Não foi possível processar o lote de acerto no Horus.');
      }
      setConfirmModalPayload(null);
      setBatchResultModal(data);
      if (executionMode === 'COMMIT_HORUS' && (data.summary?.committed_count ?? 0) > 0) {
        toast.success(`Conferência gravada no Horus (Lote #${data.batch_id})!`);
        // Recarrega saldos atualizados para impedir reenvio duplicado
        if (activeTab === 'SUPPLIER_DETAIL' && focusedSupplier) {
          openSupplierDetail(focusedSupplier);
        } else {
          runMassiveSurvey();
        }
      } else {
        toast.success(`Lote #${data.batch_id} validado e auditado com sucesso!`);
      }
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao processar o acerto.');
    } finally {
      setSubmittingSettlement(false);
    }
  };

  const rollbackBatchInHorus = async (batch: AuditBatchRow) => {
    const confirmed = window.confirm(
      `Confirmar o estorno da conferência do Lote #${batch.id} (${batch.nom_fornecedor || 'Geral'}) no Horus?\n\n` +
        'Somente itens ainda não faturados no Horus serão revertidos.'
    );
    if (!confirmed) return;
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
      if (!res.ok) {
        throw new Error(data.detail || 'Não foi possível estornar o lote no Horus.');
      }
      toast.success(data.message || 'Estorno concluído com sucesso.');
      loadAuditBatches();
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao estornar o lote.');
    } finally {
      setRollingBackBatchId(null);
    }
  };

  const exportSurveyExcel = async (scope: 'MASSIVE' | 'SUPPLIER_DETAIL') => {
    setExportingExcel(true);
    try {
      const token = getToken();
      const fp = buildFilterPayload();
      const body: any = {
        ...fp,
        export_scope: scope,
        only_with_spa: scope === 'MASSIVE' ? onlyWithSpa : onlyItemsWithSpa,
      };
      if (scope === 'SUPPLIER_DETAIL' && focusedSupplier) {
        body.cod_empresa = focusedSupplier.cod_empresa;
        body.cod_filial = focusedSupplier.cod_filial;
        body.cod_fornecedor = focusedSupplier.cod_fornecedor;
      }
      const res = await fetch(`${API_URL}/horus-supplier-consignment/export-survey-excel`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.detail || 'Não foi possível gerar a planilha Excel.');
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download =
        scope === 'SUPPLIER_DETAIL' && focusedSupplier
          ? `consignacao_fornecedor_${focusedSupplier.cod_fornecedor}.xlsx`
          : 'levantamento_consignacao_fornecedores.xlsx';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      toast.success('Planilha Excel gerada com sucesso!');
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao exportar Excel.');
    } finally {
      setExportingExcel(false);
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
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.detail || 'Falha ao baixar planilha.');
      }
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
      toast.error(err?.message || 'Erro ao exportar planilha.');
    }
  };

  // ── Helpers de seleção de Filiais/Locais ──────────────────────────────────
  const toggleContractBranch = (bk: string) => {
    setSelectedContractBranches((prev) => {
      if (prev.includes(bk)) {
        if (prev.length === 1) return prev; // manter ao menos 1 filial selecionada
        return prev.filter((x) => x !== bk);
      }
      return [...prev, bk];
    });
  };

  const toggleAllStockBranches = (enableAll: boolean) => {
    setStockSelections((prev) => {
      const next = { ...prev };
      for (const b of branches) {
        const bk = branchKey(b.cod_empresa, b.cod_filial);
        next[bk] = {
          ...(next[bk] || { mode: 'ALL_VENDAVEL', selectedLocais: [] }),
          enabled: enableAll,
        };
      }
      if (!enableAll && branches.length > 0) {
        const firstBk = branchKey(branches[0].cod_empresa, branches[0].cod_filial);
        next[firstBk] = { ...next[firstBk], enabled: true };
      }
      return next;
    });
  };

  const toggleStockBranchEnabled = (bk: string) => {
    setStockSelections((prev) => {
      const cur = prev[bk] || { enabled: false, mode: 'ALL_VENDAVEL', selectedLocais: [] };
      const enabledCount = Object.values(prev).filter((v) => v.enabled).length;
      if (cur.enabled && enabledCount <= 1) {
        toast.info('Mantenha pelo menos uma filial ativa para calcular o SDE.');
        return prev;
      }
      return { ...prev, [bk]: { ...cur, enabled: !cur.enabled } };
    });
  };

  const setBranchStockMode = (bk: string, mode: 'ALL_VENDAVEL' | 'ALL_LOCALS' | 'CUSTOM') => {
    setStockSelections((prev) => {
      const cur = prev[bk] || { enabled: true, mode: 'ALL_VENDAVEL', selectedLocais: [] };
      return { ...prev, [bk]: { ...cur, enabled: true, mode } };
    });
  };

  const toggleBranchLocal = (bk: string, codLocal: number) => {
    setStockSelections((prev) => {
      const cur = prev[bk] || { enabled: true, mode: 'CUSTOM', selectedLocais: [] };
      const exists = cur.selectedLocais.includes(codLocal);
      const updated = exists
        ? cur.selectedLocais.filter((l) => l !== codLocal)
        : [...cur.selectedLocais, codLocal];
      return {
        ...prev,
        [bk]: {
          ...cur,
          enabled: true,
          mode: updated.length > 0 ? 'CUSTOM' : 'ALL_VENDAVEL',
          selectedLocais: updated,
        },
      };
    });
  };

  // ── Filtragem local na grade analítica + totais dinâmicos ─────────────────
  const filteredSupplierItems = useMemo(() => {
    let list = supplierItems;
    if (onlyItemsWithSpa) {
      list = list.filter((it) => it.spa > 0 || (editedQtyMap[itemRowKey(it)] ?? 0) > 0);
    }
    if (itemSearch.trim()) {
      const t = itemSearch.trim().toLowerCase();
      list = list.filter(
        (it) =>
          it.nom_item.toLowerCase().includes(t) ||
          it.isbn.toLowerCase().includes(t) ||
          it.nom_editora.toLowerCase().includes(t) ||
          String(it.cod_item).includes(t) ||
          String(it.cod_ctr).includes(t)
      );
    }
    return list;
  }, [editedQtyMap, itemSearch, onlyItemsWithSpa, supplierItems]);

  const detailTotals = useMemo(() => {
    let itemsSelected = 0;
    let totalQty = 0;
    let totalNet = 0;
    for (const it of supplierItems) {
      const q = editedQtyMap[itemRowKey(it)] ?? 0;
      if (q > 0) {
        itemsSelected += 1;
        totalQty += q;
        totalNet += q * it.vlr_liquido;
      }
    }
    return { itemsSelected, totalQty, totalNet };
  }, [editedQtyMap, supplierItems]);

  const handleQtyChange = (it: SupplierItemRow, rawVal: string) => {
    const key = itemRowKey(it);
    const cleaned = rawVal.replace(/\D/g, '');
    let num = cleaned ? parseInt(cleaned, 10) : 0;
    if (num > it.scf) {
      num = it.scf;
      toast.warning(`Quantidade limitada ao saldo máximo do contrato (${it.scf} un.) para não negativar.`);
    }
    setEditedQtyMap((prev) => ({ ...prev, [key]: num }));
  };

  const handleQtyKeyDown = (e: React.KeyboardEvent<HTMLInputElement>, idx: number) => {
    if (e.key === 'Enter' || e.key === 'ArrowDown') {
      e.preventDefault();
      const next = filteredSupplierItems[idx + 1];
      if (next) {
        const el = qtyInputRefs.current[itemRowKey(next)];
        el?.focus();
        el?.select();
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      const prev = filteredSupplierItems[idx - 1];
      if (prev) {
        const el = qtyInputRefs.current[itemRowKey(prev)];
        el?.focus();
        el?.select();
      }
    } else if (e.key === 'Escape') {
      setActiveTab('MASSIVE');
    }
  };

  // ── Render ────────────────────────────────────────────────────────────────

  if (loadingContext) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[60vh] gap-3 text-slate-600 dark:text-slate-300">
        <Loader2 className="w-8 h-8 animate-spin text-indigo-600" />
        <p className="text-sm font-medium">Carregando filiais e locais de estoque do Horus...</p>
      </div>
    );
  }

  if (contextError) {
    return (
      <div className="max-w-2xl mx-auto mt-10 p-6 rounded-2xl bg-white dark:bg-slate-900 border border-rose-200 dark:border-rose-900/50 shadow-sm">
        <div className="flex items-start gap-3">
          <AlertTriangle className="w-6 h-6 text-rose-600 shrink-0 mt-0.5" />
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              Não foi possível abrir o módulo de Consignação com Fornecedores
            </h2>
            <p className="text-sm text-slate-600 dark:text-slate-300 mt-1">{contextError}</p>
            <button
              onClick={loadContext}
              className="mt-4 inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-semibold transition"
            >
              <RefreshCw className="w-4 h-4" />
              Tentar Novamente
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4 pb-8">
      {/* ── Cabeçalho Superior ────────────────────────────────────────────── */}
      <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-4 shadow-sm">
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
          <div className="flex items-start gap-3">
            {activeTab === 'SUPPLIER_DETAIL' && (
              <button
                onClick={() => setActiveTab('MASSIVE')}
                className="p-2 rounded-xl border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 transition shrink-0"
                title="Voltar para o levantamento massivo (Esc)"
              >
                <ArrowLeft className="w-4 h-4" />
              </button>
            )}
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <ClipboardCheck className="w-5 h-5 text-emerald-600 shrink-0" />
                <h1 className="text-base md:text-lg font-bold text-slate-900 dark:text-white">
                  {activeTab === 'SUPPLIER_DETAIL' && focusedSupplier
                    ? `Levantamento Analítico — ${focusedSupplier.nom_fornecedor}`
                    : 'Acertos de Consignação com Fornecedores (Horus)'}
                </h1>
                <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
                  Cálculo SPA Multi-Filial
                </span>
              </div>
              <p className="text-[13px] text-slate-500 dark:text-slate-400 mt-0.5">
                {activeTab === 'SUPPLIER_DETAIL' && focusedSupplier
                  ? `Contratos: ${focusedSupplier.contracts.map((c) => `#${c}`).join(', ')} • Último acerto: ${fmtDateBR(focusedSupplier.last_settlement_date)} • Vendas (QV) desde ${fmtDateBR(focusedSupplier.qv_since)}`
                  : 'Levantamento massivo e analítico com proteção anti-negativação, visão de estoque por filiais/locais e vendas desde o último acerto.'}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => setShowGlossary((v) => !v)}
              className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border text-[13px] font-semibold transition ${
                showGlossary
                  ? 'bg-indigo-50 border-indigo-300 text-indigo-700 dark:bg-indigo-950/50 dark:border-indigo-700 dark:text-indigo-300'
                  : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800'
              }`}
            >
              <HelpCircle className="w-4 h-4" />
              Entenda as Siglas (SPA)
            </button>

            <button
              onClick={() => setActiveTab(activeTab === 'BATCHES' ? 'MASSIVE' : 'BATCHES')}
              className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border text-[13px] font-semibold transition ${
                activeTab === 'BATCHES'
                  ? 'bg-slate-900 text-white border-slate-900 dark:bg-slate-100 dark:text-slate-900'
                  : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800'
              }`}
            >
              <History className="w-4 h-4" />
              Lotes Auditados
            </button>

            {/* Ação Primária Única por Contexto (sem botões duplicados!) */}
            {activeTab === 'MASSIVE' && (
              <button
                onClick={runMassiveSurvey}
                disabled={loadingSurvey}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white text-[13px] font-bold shadow-sm transition"
              >
                {loadingSurvey ? <Loader2 className="w-4 h-4 animate-spin" /> : <Calculator className="w-4 h-4" />}
                {loadingSurvey ? 'Calculando...' : 'Calcular Levantamento Geral'}
              </button>
            )}

            {activeTab === 'SUPPLIER_DETAIL' && (
              <button
                onClick={triggerFocusedSupplierSettlement}
                disabled={detailTotals.itemsSelected === 0 || submittingSettlement}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-[13px] font-bold shadow-sm transition"
              >
                <ShieldCheck className="w-4 h-4" />
                Gerar Acerto ({fmtInt(detailTotals.totalQty)} un. • {fmtCurrency(detailTotals.totalNet)})
              </button>
            )}
          </div>
        </div>

        {contextWarning && (
          <div className="mt-3 p-3 rounded-xl bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 flex items-start gap-2 text-[13px] text-amber-800 dark:text-amber-300">
            <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
            <span>{contextWarning}</span>
          </div>
        )}

        {/* ── Glossário Interativo das Siglas (Cálculo SPA) ───────────────── */}
        {showGlossary && (
          <div className="mt-4 pt-4 border-t border-slate-200 dark:border-slate-800">
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-sm font-bold text-slate-800 dark:text-slate-100 flex items-center gap-2">
                <BookOpen className="w-4 h-4 text-indigo-600" />
                Significado de Cada Sigla e Inteligência do Cálculo SPA
              </h2>
              <span className="text-xs font-semibold text-emerald-700 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-950/40 px-2.5 py-1 rounded-lg">
                Regra: SDE usa Saldo Disponível direto dos locais (sem descontar reservado)
              </span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-2.5">
              {glossary.map((g) => (
                <div
                  key={g.code}
                  className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/80 dark:border-slate-700/60"
                >
                  <div className="flex items-center gap-2">
                    <span className="px-2 py-0.5 rounded-md bg-indigo-600 text-white font-mono text-xs font-bold">
                      {g.code}
                    </span>
                    <span className="text-[13px] font-bold text-slate-800 dark:text-slate-100">{g.label}</span>
                  </div>
                  <p className="text-xs text-slate-600 dark:text-slate-300 mt-1.5 leading-relaxed">
                    {g.description}
                  </p>
                  <p className="text-xs font-mono text-indigo-700 dark:text-indigo-300 mt-1.5 bg-white dark:bg-slate-900 px-2 py-1 rounded border border-slate-200 dark:border-slate-700">
                    {g.formula}
                  </p>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* ── Painel de Filtros Multi-Filial, Multi-Local e Período QV ──────── */}
      {activeTab !== 'BATCHES' && (
        <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
          <button
            type="button"
            onClick={() => setShowFiltersPanel((v) => !v)}
            className="w-full px-4 py-3 flex items-center justify-between text-left hover:bg-slate-50 dark:hover:bg-slate-800/50 transition"
          >
            <div className="flex items-center gap-2 flex-wrap">
              <Filter className="w-4 h-4 text-indigo-600" />
              <span className="text-sm font-bold text-slate-800 dark:text-slate-100">
                Parâmetros do Levantamento (Filiais, Locais de Estoque SDE & Período QV)
              </span>
              <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                {selectedContractBranches.length} filial(is) de contrato •{' '}
                {Object.values(stockSelections).filter((s) => s.enabled).length} filial(is) no SDE
              </span>
            </div>
            {showFiltersPanel ? (
              <ChevronUp className="w-4 h-4 text-slate-500" />
            ) : (
              <ChevronDown className="w-4 h-4 text-slate-500" />
            )}
          </button>

          {showFiltersPanel && (
            <div className="px-4 pb-4 pt-2 border-t border-slate-100 dark:border-slate-800 space-y-4">
              {/* Linha 1: Filiais dos Contratos + Período de Vendas QV */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
                {/* Filiais dos Contratos */}
                <div className="lg:col-span-5 p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-slate-200/80 dark:border-slate-700/60">
                  <div className="flex items-center justify-between mb-2">
                    <label className="text-xs font-bold uppercase tracking-wide text-slate-600 dark:text-slate-300 flex items-center gap-1.5">
                      <Building2 className="w-3.5 h-3.5 text-indigo-600" />
                      1. Filial(is) dos Contratos de Fornecedor
                    </label>
                    <button
                      type="button"
                      onClick={() =>
                        setSelectedContractBranches(
                          selectedContractBranches.length === branches.length
                            ? [branchKey(branches[0].cod_empresa, branches[0].cod_filial)]
                            : branches.map((b) => branchKey(b.cod_empresa, b.cod_filial))
                        )
                      }
                      className="text-xs font-semibold text-indigo-600 hover:underline"
                    >
                      {selectedContractBranches.length === branches.length ? 'Apenas 1ª' : 'Marcar Todas'}
                    </button>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {branches.map((b) => {
                      const bk = branchKey(b.cod_empresa, b.cod_filial);
                      const active = selectedContractBranches.includes(bk);
                      return (
                        <button
                          key={bk}
                          type="button"
                          onClick={() => toggleContractBranch(bk)}
                          className={`px-3 py-1.5 rounded-lg border text-[13px] font-semibold transition ${
                            active
                              ? 'bg-indigo-600 border-indigo-600 text-white shadow-xs'
                              : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:border-indigo-400'
                          }`}
                        >
                          {b.nome}
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Período de Vendas (QV) */}
                <div className="lg:col-span-7 p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-slate-200/80 dark:border-slate-700/60">
                  <label className="text-xs font-bold uppercase tracking-wide text-slate-600 dark:text-slate-300 flex items-center gap-1.5 mb-2">
                    <Calendar className="w-3.5 h-3.5 text-indigo-600" />
                    2. Período de Vendas (QV)
                  </label>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setSalesPeriodMode('LAST_SETTLEMENT')}
                      className={`px-3 py-1.5 rounded-lg border text-[13px] font-semibold transition ${
                        salesPeriodMode === 'LAST_SETTLEMENT'
                          ? 'bg-emerald-600 border-emerald-600 text-white'
                          : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200'
                      }`}
                    >
                      Conforme Último Acerto (por Fornecedor)
                    </button>
                    <button
                      type="button"
                      onClick={() => setSalesPeriodMode('DAYS')}
                      className={`px-3 py-1.5 rounded-lg border text-[13px] font-semibold transition ${
                        salesPeriodMode === 'DAYS'
                          ? 'bg-indigo-600 border-indigo-600 text-white'
                          : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200'
                      }`}
                    >
                      Últimos Dias
                    </button>
                    <button
                      type="button"
                      onClick={() => setSalesPeriodMode('CUSTOM')}
                      className={`px-3 py-1.5 rounded-lg border text-[13px] font-semibold transition ${
                        salesPeriodMode === 'CUSTOM'
                          ? 'bg-indigo-600 border-indigo-600 text-white'
                          : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200'
                      }`}
                    >
                      Intervalo de Datas
                    </button>

                    {salesPeriodMode === 'DAYS' && (
                      <select
                        value={salesDays}
                        onChange={(e) => setSalesDays(Number(e.target.value))}
                        className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-semibold text-slate-800 dark:text-slate-100"
                      >
                        <option value={15}>Últimos 15 dias</option>
                        <option value={30}>Últimos 30 dias</option>
                        <option value={60}>Últimos 60 dias</option>
                        <option value={90}>Últimos 90 dias</option>
                        <option value={180}>Últimos 180 dias</option>
                      </select>
                    )}

                    {salesPeriodMode === 'CUSTOM' && (
                      <div className="flex items-center gap-2">
                        <input
                          type="date"
                          value={dateFrom}
                          onChange={(e) => setDateFrom(e.target.value)}
                          className="px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px]"
                        />
                        <span className="text-xs font-semibold text-slate-500">até</span>
                        <input
                          type="date"
                          value={dateTo}
                          onChange={(e) => setDateTo(e.target.value)}
                          className="px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px]"
                        />
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* Linha 2: Seleção Multi-Filial e Multi-Local de Estoque para SDE */}
              <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-slate-200/80 dark:border-slate-700/60">
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 mb-3">
                  <div>
                    <label className="text-xs font-bold uppercase tracking-wide text-slate-600 dark:text-slate-300 flex items-center gap-1.5">
                      <Warehouse className="w-3.5 h-3.5 text-emerald-600" />
                      3. Estoque Disponível (SDE) — Escolha 1 ou Várias Filiais e seus Locais
                    </label>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                      O SDE soma o <strong>Saldo Disponível direto</strong> dos locais marcados abaixo (sem descontar saldo reservado).
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => toggleAllStockBranches(true)}
                      className="px-2.5 py-1 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-xs font-semibold text-indigo-600 hover:bg-indigo-50 transition"
                    >
                      Todas as Filiais
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleAllStockBranches(false)}
                      className="px-2.5 py-1 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 transition"
                    >
                      Somente 1ª Filial
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
                  {branches.map((b) => {
                    const bk = branchKey(b.cod_empresa, b.cod_filial);
                    const sel = stockSelections[bk] || { enabled: false, mode: 'ALL_VENDAVEL', selectedLocais: [] };
                    return (
                      <div
                        key={bk}
                        className={`p-3 rounded-xl border transition ${
                          sel.enabled
                            ? 'bg-white dark:bg-slate-900 border-emerald-300 dark:border-emerald-700 shadow-xs'
                            : 'bg-slate-100/60 dark:bg-slate-900/40 border-slate-200 dark:border-slate-800 opacity-75'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <label className="flex items-center gap-2 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={sel.enabled}
                              onChange={() => toggleStockBranchEnabled(bk)}
                              className="w-4 h-4 rounded text-emerald-600 focus:ring-emerald-500"
                            />
                            <span className="text-[13px] font-bold text-slate-800 dark:text-slate-100">
                              {b.nome}
                            </span>
                          </label>
                          <span className="text-xs font-mono text-slate-500">
                            E{b.cod_empresa}/F{b.cod_filial}
                          </span>
                        </div>

                        {sel.enabled && (
                          <div className="mt-2.5 space-y-2">
                            <div className="flex flex-wrap gap-1.5">
                              <button
                                type="button"
                                onClick={() => setBranchStockMode(bk, 'ALL_VENDAVEL')}
                                className={`px-2 py-1 rounded-md text-xs font-semibold border transition ${
                                  sel.mode === 'ALL_VENDAVEL'
                                    ? 'bg-emerald-600 border-emerald-600 text-white'
                                    : 'bg-slate-50 dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300'
                                }`}
                              >
                                Todos Vendáveis
                              </button>
                              <button
                                type="button"
                                onClick={() => setBranchStockMode(bk, 'ALL_LOCALS')}
                                className={`px-2 py-1 rounded-md text-xs font-semibold border transition ${
                                  sel.mode === 'ALL_LOCALS'
                                    ? 'bg-emerald-600 border-emerald-600 text-white'
                                    : 'bg-slate-50 dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300'
                                }`}
                              >
                                Todos os Locais
                              </button>
                              <button
                                type="button"
                                onClick={() => setBranchStockMode(bk, 'CUSTOM')}
                                className={`px-2 py-1 rounded-md text-xs font-semibold border transition ${
                                  sel.mode === 'CUSTOM'
                                    ? 'bg-indigo-600 border-indigo-600 text-white'
                                    : 'bg-slate-50 dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300'
                                }`}
                              >
                                Escolher Locais ({sel.selectedLocais.length})
                              </button>
                            </div>

                            {b.horus_locals.length > 0 && sel.mode === 'CUSTOM' && (
                              <div className="max-h-36 overflow-y-auto pr-1 space-y-1 pt-1 border-t border-slate-100 dark:border-slate-800">
                                {b.horus_locals.map((loc) => {
                                  const checked = sel.selectedLocais.includes(loc.cod_local);
                                  return (
                                    <label
                                      key={loc.cod_local}
                                      className="flex items-center justify-between gap-2 px-2 py-1 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer"
                                    >
                                      <span className="flex items-center gap-2 min-w-0">
                                        <input
                                          type="checkbox"
                                          checked={checked}
                                          onChange={() => toggleBranchLocal(bk, loc.cod_local)}
                                          className="w-3.5 h-3.5 rounded text-indigo-600"
                                        />
                                        <span className="text-xs font-medium text-slate-700 dark:text-slate-200 truncate">
                                          {loc.cod_local} — {loc.nom_local}
                                        </span>
                                      </span>
                                      <span
                                        className={`text-xs px-1.5 py-0.5 rounded font-semibold shrink-0 ${
                                          loc.is_vendavel
                                            ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300'
                                            : 'bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300'
                                        }`}
                                      >
                                        {loc.is_vendavel ? 'Vend.' : 'Arm.'}
                                      </span>
                                    </label>
                                  );
                                })}
                              </div>
                            )}

                            {b.horus_locals.length === 0 && sel.mode === 'CUSTOM' && (
                              <p className="text-xs text-slate-500">
                                Locais carregados via Horus indisponíveis para esta filial; usando saldo geral dos locais configurados.
                              </p>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Linha 3: Regras de Proteção */}
              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <div className="flex flex-wrap items-center gap-4">
                  <label className="flex items-center gap-2 cursor-pointer text-[13px] font-medium text-slate-700 dark:text-slate-200">
                    <input
                      type="checkbox"
                      checked={includeEventsInScc}
                      onChange={(e) => setIncludeEventsInScc(e.target.checked)}
                      className="w-4 h-4 rounded text-indigo-600"
                    />
                    Proteger mercadorias em Eventos/Exposição (somar SCE no SCC)
                  </label>

                  {activeTab === 'MASSIVE' && (
                    <label className="flex items-center gap-2 cursor-pointer text-[13px] font-medium text-slate-700 dark:text-slate-200">
                      <input
                        type="checkbox"
                        checked={onlyWithSpa}
                        onChange={(e) => setOnlyWithSpa(e.target.checked)}
                        className="w-4 h-4 rounded text-indigo-600"
                      />
                      Exibir apenas fornecedores com acerto sugerido (SPA &gt; 0)
                    </label>
                  )}
                </div>

                <div className="flex items-center gap-2">
                  <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                    Item em 2+ Fornecedores:
                  </span>
                  <select
                    value={multiSupplierStrategy}
                    onChange={(e) => setMultiSupplierStrategy(e.target.value as any)}
                    className="px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-semibold text-slate-800 dark:text-slate-100"
                  >
                    <option value="FIFO_OLDEST_CONTRACT">Alocar sem duplicar (Contrato mais antigo)</option>
                    <option value="FLAG_MANUAL_REVIEW">Mostrar SPA teórico e sinalizar revisão</option>
                  </select>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ── VISÃO 1: LEVANTAMENTO MASSIVO POR FORNECEDOR ──────────────────── */}
      {activeTab === 'MASSIVE' && (
        <div className="space-y-4">
          {surveyError && (
            <div className="p-4 rounded-2xl bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-800 flex items-start gap-3 text-sm text-rose-800 dark:text-rose-200">
              <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5 text-rose-600" />
              <span>{surveyError}</span>
            </div>
          )}

          {/* KPIs */}
          {surveySummary && (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs">
                <p className="text-xs font-bold uppercase text-slate-500">Fornecedores com Acerto</p>
                <p className="text-2xl font-bold text-slate-900 dark:text-white mt-1">
                  {fmtInt(surveySummary.suppliers_with_spa)}
                  <span className="text-xs font-medium text-slate-400 ml-1.5">
                    / {fmtInt(surveySummary.total_suppliers)} ativos
                  </span>
                </p>
              </div>
              <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs">
                <p className="text-xs font-bold uppercase text-slate-500">Itens c/ Sugestão (SPA &gt; 0)</p>
                <p className="text-2xl font-bold text-indigo-600 dark:text-indigo-400 mt-1">
                  {fmtInt(surveySummary.items_with_spa)}
                  <span className="text-xs font-medium text-slate-400 ml-1.5">
                    / {fmtInt(surveySummary.total_items)} itens
                  </span>
                </p>
              </div>
              <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs">
                <p className="text-xs font-bold uppercase text-slate-500">Exemplares Sugeridos (SPA)</p>
                <p className="text-2xl font-bold text-emerald-600 dark:text-emerald-400 mt-1">
                  {fmtInt(surveySummary.total_spa)}
                  <span className="text-xs font-medium text-slate-400 ml-1.5">
                    de {fmtInt(surveySummary.total_scf)} SCF
                  </span>
                </p>
              </div>
              <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs">
                <p className="text-xs font-bold uppercase text-slate-500">Valor Líquido Estimado</p>
                <p className="text-2xl font-bold text-slate-900 dark:text-white mt-1">
                  {fmtCurrency(surveySummary.total_value_spa)}
                </p>
              </div>
            </div>
          )}

          {/* Barra de Busca e Ação Geral */}
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="relative flex-1 max-w-md">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={supplierSearch}
                onChange={(e) => setSupplierSearch(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') runMassiveSurvey();
                }}
                placeholder="Filtrar fornecedor por nome, CNPJ, código ou contrato..."
                className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-[13px] text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {suppliers.length > 0 && (
                <button
                  type="button"
                  onClick={() => exportSurveyExcel('MASSIVE')}
                  disabled={exportingExcel}
                  className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-50 text-slate-700 dark:text-slate-200 text-[13px] font-semibold transition disabled:opacity-50"
                >
                  {exportingExcel ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
                  Exportar Excel
                </button>
              )}
              {suppliers.some((s) => s.total_spa > 0) && (
                <button
                  onClick={triggerBulkSettlement}
                  className="inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-[13px] font-bold shadow-xs transition"
                >
                  <Layers className="w-4 h-4" />
                  {selectedSupplierKeys.size > 0
                    ? `Gerar Acerto Geral (${selectedSupplierKeys.size} selecionados)`
                    : `Gerar Acerto Geral (${suppliers.filter((s) => s.total_spa > 0).length} fornecedores)`}
                </button>
              )}
            </div>
          </div>

          {/* Tabela Massiva de Fornecedores */}
          <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
            {!surveySummary && !loadingSurvey ? (
              <div className="p-12 text-center">
                <Calculator className="w-10 h-10 text-indigo-400 mx-auto mb-3" />
                <h3 className="text-base font-bold text-slate-800 dark:text-slate-100">
                  Configure os filtros acima e clique em &ldquo;Calcular Levantamento Geral&rdquo;
                </h3>
                <p className="text-[13px] text-slate-500 dark:text-slate-400 max-w-xl mx-auto mt-1">
                  O sistema consultará todos os contratos ativos de fornecedores no Horus, cruzará o estoque disponível (SDE) das filiais/locais selecionados e mostrará o resumo pronto para acerto.
                </p>
              </div>
            ) : loadingSurvey ? (
              <div className="p-12 flex flex-col items-center gap-3 text-slate-600 dark:text-slate-300">
                <Loader2 className="w-7 h-7 animate-spin text-indigo-600" />
                <p className="text-sm font-medium">Calculando saldos consignados, estoques por local e vendas no Horus...</p>
              </div>
            ) : suppliers.length === 0 ? (
              <div className="p-12 text-center text-slate-500 dark:text-slate-400">
                <CheckCircle2 className="w-10 h-10 text-emerald-500 mx-auto mb-2" />
                <p className="text-sm font-bold text-slate-800 dark:text-slate-100">
                  Nenhum fornecedor encontrado com os filtros atuais
                </p>
                <p className="text-[13px] mt-1">
                  Experimente desmarcar &ldquo;Exibir apenas fornecedores com acerto sugerido (SPA &gt; 0)&rdquo; ou revisar as filiais selecionadas.
                </p>
              </div>
            ) : (
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-700 text-xs font-bold uppercase text-slate-600 dark:text-slate-300">
                    <th className="py-3 px-3 w-10 text-center">
                      <input
                        type="checkbox"
                        checked={
                          suppliers.filter((s) => s.total_spa > 0).length > 0 &&
                          selectedSupplierKeys.size === suppliers.filter((s) => s.total_spa > 0).length
                        }
                        onChange={(e) => {
                          if (e.target.checked) {
                            setSelectedSupplierKeys(
                              new Set(
                                suppliers
                                  .filter((s) => s.total_spa > 0)
                                  .map((s) => supplierKey(s.cod_empresa, s.cod_filial, s.cod_fornecedor))
                              )
                            );
                          } else {
                            setSelectedSupplierKeys(new Set());
                          }
                        }}
                        className="w-4 h-4 rounded text-indigo-600"
                      />
                    </th>
                    <th className="py-3 px-3">Fornecedor / Contrato(s)</th>
                    <th className="py-3 px-3">Último Acerto</th>
                    <th className="py-3 px-3 text-right" title={glossaryMap.SCF?.description}>
                      SCF
                    </th>
                    <th className="py-3 px-3 text-right" title={glossaryMap.SDE?.description}>
                      SDE
                    </th>
                    <th className="py-3 px-3 text-right" title={glossaryMap.QV?.description}>
                      QV
                    </th>
                    <th className="py-3 px-3 text-right text-emerald-700 dark:text-emerald-400" title={glossaryMap.SPA?.description}>
                      SPA (Sugerido)
                    </th>
                    <th className="py-3 px-3 text-right">Valor Estimado</th>
                    <th className="py-3 px-3">Alertas</th>
                    <th className="py-3 px-3 text-right">Ações</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                  {suppliers.map((sup) => {
                    const skey = supplierKey(sup.cod_empresa, sup.cod_filial, sup.cod_fornecedor);
                    const checked = selectedSupplierKeys.has(skey);
                    const hasSpa = sup.total_spa > 0;
                    return (
                      <tr
                        key={skey}
                        onDoubleClick={() => openSupplierDetail(sup)}
                        className={`hover:bg-indigo-50/40 dark:hover:bg-indigo-950/20 transition cursor-pointer ${
                          hasSpa ? '' : 'opacity-75'
                        }`}
                      >
                        <td
                          className="py-3 px-3 text-center"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <input
                            type="checkbox"
                            disabled={!hasSpa}
                            checked={checked}
                            onChange={(e) => {
                              const next = new Set(selectedSupplierKeys);
                              if (e.target.checked) next.add(skey);
                              else next.delete(skey);
                              setSelectedSupplierKeys(next);
                            }}
                            className="w-4 h-4 rounded text-indigo-600 disabled:opacity-30"
                          />
                        </td>
                        <td className="py-3 px-3" onClick={() => openSupplierDetail(sup)}>
                          <div className="flex items-center gap-2">
                            <span
                              className={`w-2.5 h-2.5 rounded-full shrink-0 ${
                                hasSpa ? 'bg-emerald-500' : 'bg-slate-300 dark:bg-slate-600'
                              }`}
                              title={hasSpa ? 'Fornecedor sinalizado com sugestão de acerto' : 'Sem sugestão de acerto'}
                            />
                            <div>
                              <p className="font-bold text-slate-900 dark:text-white leading-snug">
                                {sup.cod_fornecedor} — {sup.nom_fornecedor}
                              </p>
                              <p className="text-xs text-slate-500 dark:text-slate-400 font-mono">
                                {branchNameMap[branchKey(sup.cod_empresa, sup.cod_filial)] || `E${sup.cod_empresa}/F${sup.cod_filial}`}{' '}
                                • Ctr: {sup.contracts.map((c) => `#${c}`).join(', ')} • {sup.items_with_spa}/{sup.total_items} itens
                              </p>
                            </div>
                          </div>
                        </td>
                        <td className="py-3 px-3 whitespace-nowrap">
                          <span className="text-[13px] font-medium text-slate-700 dark:text-slate-200">
                            {fmtDateBR(sup.last_settlement_date)}
                          </span>
                        </td>
                        <td className="py-3 px-3 text-right font-mono font-semibold text-slate-700 dark:text-slate-200">
                          {fmtInt(sup.total_scf)}
                        </td>
                        <td className="py-3 px-3 text-right font-mono text-slate-600 dark:text-slate-300">
                          {fmtInt(sup.total_sde)}
                        </td>
                        <td className="py-3 px-3 text-right font-mono text-slate-600 dark:text-slate-300">
                          {fmtInt(sup.total_qv)}
                        </td>
                        <td className="py-3 px-3 text-right font-mono font-bold text-emerald-700 dark:text-emerald-400">
                          {fmtInt(sup.total_spa)}
                        </td>
                        <td className="py-3 px-3 text-right font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">
                          {fmtCurrency(sup.total_value_spa)}
                        </td>
                        <td className="py-3 px-3">
                          <div className="flex flex-wrap gap-1">
                            {sup.pending_conference_items > 0 && (
                              <span
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
                                title="Existem itens com conferência gravada aguardando faturamento no Horus"
                              >
                                <ShieldAlert className="w-3 h-3" />
                                {sup.pending_conference_items} pend.
                              </span>
                            )}
                            {sup.multi_supplier_items > 0 && (
                              <span
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-indigo-100 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300"
                                title="Itens consignados em mais de um fornecedor (SGC > SCF)"
                              >
                                {sup.multi_supplier_items} shared
                              </span>
                            )}
                            {sup.pending_conference_items === 0 && sup.multi_supplier_items === 0 && (
                              <span className="text-xs text-slate-400">—</span>
                            )}
                          </div>
                        </td>
                        <td
                          className="py-3 px-3 text-right whitespace-nowrap"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              onClick={() => openSupplierDetail(sup)}
                              className="px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-50 text-xs font-semibold text-slate-700 dark:text-slate-200 transition"
                            >
                              Abrir Itens
                            </button>
                            {hasSpa && (
                              <button
                                onClick={() => triggerSupplierSettlement(sup)}
                                className="px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold transition"
                              >
                                Gerar Acerto
                              </button>
                            )}
                          </div>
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

      {/* ── VISÃO 2: GRADE ANALÍTICA ESTILO EXCEL DO FORNECEDOR ───────────── */}
      {activeTab === 'SUPPLIER_DETAIL' && (
        <div className="space-y-3">
          {/* Barra de Ferramentas da Planilha */}
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-3 flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3 flex-1">
              <div className="relative flex-1 min-w-[240px] max-w-md">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={itemSearch}
                  onChange={(e) => setItemSearch(e.target.value)}
                  placeholder="Buscar por ISBN, código Horus, título ou editora..."
                  className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-[13px]"
                />
              </div>
              <label className="flex items-center gap-2 text-[13px] font-semibold text-slate-700 dark:text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={onlyItemsWithSpa}
                  onChange={(e) => setOnlyItemsWithSpa(e.target.checked)}
                  className="w-4 h-4 rounded text-emerald-600"
                />
                Somente c/ Sugestão (SPA &gt; 0)
              </label>
            </div>

            <div className="flex items-center gap-2 flex-wrap">
              <button
                type="button"
                onClick={() => exportSurveyExcel('SUPPLIER_DETAIL')}
                disabled={exportingExcel || supplierItems.length === 0}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-40"
              >
                {exportingExcel ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}
                Exportar Excel
              </button>
              <button
                type="button"
                onClick={() => {
                  const next: Record<string, number> = {};
                  for (const it of supplierItems) next[itemRowKey(it)] = it.spa;
                  setEditedQtyMap(next);
                  toast.info('Quantidades restauradas para a sugestão SPA.');
                }}
                className="px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
              >
                Aplicar Sugestão SPA
              </button>
              <button
                type="button"
                onClick={() => {
                  const next: Record<string, number> = {};
                  for (const it of supplierItems) next[itemRowKey(it)] = 0;
                  setEditedQtyMap(next);
                  toast.info('Todas as quantidades foram zeradas.');
                }}
                className="px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
              >
                Zerar Qtds
              </button>
            </div>
          </div>

          {/* Planilha de Itens */}
          <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
            {loadingItems ? (
              <div className="p-12 flex flex-col items-center gap-3 text-slate-600 dark:text-slate-300">
                <Loader2 className="w-7 h-7 animate-spin text-indigo-600" />
                <p className="text-sm font-medium">Carregando itens e cálculo SPA detalhado do fornecedor...</p>
              </div>
            ) : filteredSupplierItems.length === 0 ? (
              <div className="p-10 text-center text-sm text-slate-500">
                Nenhum item encontrado para este filtro.
              </div>
            ) : (
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="bg-slate-50 dark:bg-slate-800/90 border-b border-slate-200 dark:border-slate-700 text-xs font-bold uppercase text-slate-600 dark:text-slate-300">
                    <th className="py-2.5 px-2.5 w-8 text-center" title="Linha sinalizada com sugestão de acerto">
                      ●
                    </th>
                    <th className="py-2.5 px-2.5">Ctr</th>
                    <th className="py-2.5 px-2.5">Código / ISBN</th>
                    <th className="py-2.5 px-2.5 min-w-[230px]">Título / Editora</th>
                    <th className="py-2.5 px-2 text-right" title={glossaryMap.SCF?.description}>
                      SCF
                    </th>
                    <th className="py-2.5 px-2 text-right" title={glossaryMap.SGC?.description}>
                      SGC
                    </th>
                    <th className="py-2.5 px-2 text-right" title={glossaryMap.SCC?.description}>
                      SCC
                    </th>
                    <th className="py-2.5 px-2 text-right" title={glossaryMap.SCE?.description}>
                      SCE
                    </th>
                    <th className="py-2.5 px-2 text-right" title={glossaryMap.SDE?.description}>
                      SDE
                    </th>
                    <th className="py-2.5 px-2 text-right" title={glossaryMap.SEP?.description}>
                      SEP
                    </th>
                    <th className="py-2.5 px-2 text-right" title={glossaryMap.SPAG?.description}>
                      SPAG
                    </th>
                    <th className="py-2.5 px-2 text-right text-emerald-700 dark:text-emerald-400" title={glossaryMap.SPA?.description}>
                      SPA
                    </th>
                    <th className="py-2.5 px-2 text-right" title={glossaryMap.QV?.description}>
                      QV
                    </th>
                    <th className="py-2.5 px-2.5 text-center bg-emerald-50/70 dark:bg-emerald-950/30 text-emerald-900 dark:text-emerald-200">
                      Acertar
                    </th>
                    <th className="py-2.5 px-2.5 text-right">Vlr. Líq.</th>
                    <th className="py-2.5 px-2.5 text-right">Total Acerto</th>
                    <th className="py-2.5 px-2 text-center">Raio-X</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                  {filteredSupplierItems.map((it, idx) => {
                    const rk = itemRowKey(it);
                    const qtyVal = editedQtyMap[rk] ?? 0;
                    const rowTotal = qtyVal * it.vlr_liquido;
                    return (
                      <tr
                        key={rk}
                        className={`hover:bg-slate-50 dark:hover:bg-slate-800/40 transition ${
                          it.spa > 0 ? 'bg-emerald-50/20 dark:bg-emerald-950/10' : ''
                        }`}
                      >
                        <td className="py-2 px-2.5 text-center">
                          <span
                            className={`inline-block w-2.5 h-2.5 rounded-full ${
                              it.spa > 0 ? 'bg-emerald-500' : 'bg-slate-300 dark:bg-slate-700'
                            }`}
                            title={it.spa > 0 ? 'Item com sugestão de acerto (SPA > 0)' : 'Sem sugestão de acerto'}
                          />
                        </td>
                        <td className="py-2 px-2.5 font-mono text-xs text-slate-500">#{it.cod_ctr}</td>
                        <td className="py-2 px-2.5 font-mono text-xs">
                          <p className="font-bold text-slate-800 dark:text-slate-100">{it.isbn || '—'}</p>
                          <p className="text-slate-500">Cód. {it.cod_item}</p>
                        </td>
                        <td className="py-2 px-2.5">
                          <p className="font-semibold text-slate-900 dark:text-white leading-snug line-clamp-2">
                            {it.nom_item}
                          </p>
                          <div className="flex items-center gap-1.5 flex-wrap mt-0.5">
                            {it.nom_editora && (
                              <span className="text-xs text-slate-500">{it.nom_editora}</span>
                            )}
                            {it.has_pending_conference && (
                              <span
                                className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 text-xs font-semibold"
                                title={it.alerts.join(' ')}
                              >
                                {it.pending_conference_qty} un. pend. faturar
                              </span>
                            )}
                            {it.is_multi_supplier && (
                              <span
                                className="px-1.5 py-0.5 rounded bg-indigo-100 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300 text-xs font-semibold"
                                title={it.alerts.join(' ')}
                              >
                                Multi-fornec.
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="py-2 px-2 text-right font-mono font-bold text-slate-800 dark:text-slate-100">
                          {fmtInt(it.scf)}
                        </td>
                        <td className="py-2 px-2 text-right font-mono text-slate-600 dark:text-slate-300">
                          {fmtInt(it.sgc)}
                        </td>
                        <td className="py-2 px-2 text-right font-mono text-slate-600 dark:text-slate-300">
                          {fmtInt(it.scc_clientes)}
                        </td>
                        <td className="py-2 px-2 text-right font-mono text-slate-600 dark:text-slate-300">
                          {fmtInt(it.sce_eventos)}
                        </td>
                        <td className="py-2 px-2 text-right font-mono">
                          <button
                            type="button"
                            onClick={() => openItemXRay(it)}
                            className="font-semibold text-indigo-600 dark:text-indigo-400 hover:underline"
                            title="Clique para ver o saldo por filial e local de estoque"
                          >
                            {fmtInt(it.sde)}
                          </button>
                          {Array.isArray(it.sde_by_location) && it.sde_by_location.length > 1 && (
                            <p className="text-xs text-slate-500 leading-tight mt-0.5 whitespace-nowrap">
                              {it.sde_by_location
                                .slice(0, 2)
                                .map((l) => `F${l.cod_filial}/L${l.cod_local}:${l.saldo}`)
                                .join(' • ')}
                              {it.sde_by_location.length > 2 ? ` +${it.sde_by_location.length - 2}` : ''}
                            </p>
                          )}
                        </td>
                        <td className="py-2 px-2 text-right font-mono text-slate-500">
                          {fmtInt(it.sep)}
                        </td>
                        <td className="py-2 px-2 text-right font-mono text-slate-600 dark:text-slate-300">
                          {fmtInt(it.spag)}
                        </td>
                        <td className="py-2 px-2 text-right font-mono font-bold text-emerald-700 dark:text-emerald-400">
                          {fmtInt(it.spa)}
                        </td>
                        <td className="py-2 px-2 text-right font-mono text-slate-600 dark:text-slate-300">
                          {fmtInt(it.qv)}
                        </td>
                        <td className="py-2 px-2.5 text-center bg-emerald-50/40 dark:bg-emerald-950/20">
                          <input
                            ref={(el) => {
                              qtyInputRefs.current[rk] = el;
                            }}
                            type="text"
                            inputMode="numeric"
                            value={String(qtyVal)}
                            onChange={(e) => handleQtyChange(it, e.target.value)}
                            onKeyDown={(e) => handleQtyKeyDown(e, idx)}
                            onFocus={(e) => e.target.select()}
                            disabled={it.has_pending_conference || it.scf <= 0}
                            title={
                              it.has_pending_conference
                                ? 'Bloqueado: existe conferência pendente de faturamento neste contrato'
                                : `Máximo permitido: ${it.scf} un. (Enter/↓ avança)`
                            }
                            className={`w-16 text-center font-mono font-bold py-1 px-1.5 rounded-lg border text-[13px] focus:outline-none focus:ring-2 focus:ring-emerald-500 ${
                              qtyVal > 0
                                ? 'bg-white dark:bg-slate-900 border-emerald-400 text-emerald-800 dark:text-emerald-300'
                                : 'bg-white dark:bg-slate-900 border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300'
                            } disabled:opacity-40`}
                          />
                        </td>
                        <td className="py-2 px-2.5 text-right font-mono text-slate-700 dark:text-slate-200 whitespace-nowrap">
                          {fmtCurrency(it.vlr_liquido)}
                        </td>
                        <td className="py-2 px-2.5 text-right font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">
                          {fmtCurrency(rowTotal)}
                        </td>
                        <td className="py-2 px-2 text-center">
                          <button
                            type="button"
                            onClick={() => openItemXRay(it)}
                            className="p-1.5 rounded-lg hover:bg-indigo-50 dark:hover:bg-indigo-950/40 text-indigo-600 dark:text-indigo-400 transition"
                            title="Abrir Raio-X do Cálculo SPA e Saldo por Filiais/Locais"
                          >
                            <Eye className="w-4 h-4" />
                          </button>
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

      {/* ── VISÃO 3: HISTÓRICO DE LOTES AUDITADOS ─────────────────────────── */}
      {activeTab === 'BATCHES' && (
        <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
          <div className="p-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                Histórico de Lotes de Acerto Validados
              </h2>
              <p className="text-[13px] text-slate-500">
                Cada lote registra a validação real-time contra o Horus e permite baixar a planilha oficial de conferência.
              </p>
            </div>
            <button
              onClick={loadAuditBatches}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-[13px] font-semibold"
            >
              <RefreshCw className={`w-4 h-4 ${loadingBatches ? 'animate-spin' : ''}`} />
              Atualizar
            </button>
          </div>
          <div className="overflow-x-auto">
            {loadingBatches ? (
              <div className="p-10 flex justify-center">
                <Loader2 className="w-6 h-6 animate-spin text-indigo-600" />
              </div>
            ) : auditBatches.length === 0 ? (
              <div className="p-10 text-center text-sm text-slate-500">
                Nenhum lote de acerto gerado ainda.
              </div>
            ) : (
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-xs font-bold uppercase text-slate-600 dark:text-slate-300">
                    <th className="py-3 px-4">Lote</th>
                    <th className="py-3 px-4">Data / Usuário</th>
                    <th className="py-3 px-4">Fornecedor / Escopo</th>
                    <th className="py-3 px-4 text-right">Itens Validados</th>
                    <th className="py-3 px-4 text-right">Qtd. Total</th>
                    <th className="py-3 px-4 text-right">Valor Líquido</th>
                    <th className="py-3 px-4">Status</th>
                    <th className="py-3 px-4 text-right">Planilha</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                  {auditBatches.map((b) => (
                    <tr key={b.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                      <td className="py-3 px-4 font-mono font-bold">#{b.id}</td>
                      <td className="py-3 px-4">
                        <p className="font-medium text-slate-800 dark:text-slate-100">{fmtDateTimeBR(b.created_at)}</p>
                        <p className="text-xs text-slate-500">{b.user_name || '—'}</p>
                      </td>
                      <td className="py-3 px-4">
                        <p className="font-semibold text-slate-900 dark:text-white">{b.nom_fornecedor || '—'}</p>
                        {b.error_summary && (
                          <p className="text-xs text-amber-700 dark:text-amber-400">{b.error_summary}</p>
                        )}
                      </td>
                      <td className="py-3 px-4 text-right font-mono">{fmtInt(b.total_items)}</td>
                      <td className="py-3 px-4 text-right font-mono font-bold text-emerald-700 dark:text-emerald-400">
                        {fmtInt(b.total_qty_spa)}
                      </td>
                      <td className="py-3 px-4 text-right font-mono font-bold">{fmtCurrency(b.total_value_net)}</td>
                      <td className="py-3 px-4">
                        <div className="flex flex-wrap items-center gap-1.5">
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
                              : b.status === 'PARTIAL_ROLLBACK'
                              ? 'Estorno Parcial'
                              : b.status === 'COMPLETED'
                              ? b.mode?.startsWith('HORUS_COMMIT_')
                                ? 'Gravado no Horus'
                                : 'Validado'
                              : b.status === 'PARTIAL'
                              ? b.mode?.startsWith('HORUS_COMMIT_')
                                ? 'Gravado (Parcial)'
                                : 'Parcial'
                              : 'Bloqueado'}
                          </span>
                        </div>
                      </td>
                      <td className="py-3 px-4 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          {b.can_rollback && (
                            <button
                              onClick={() => rollbackBatchInHorus(b)}
                              disabled={rollingBackBatchId === b.id}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 text-xs font-bold transition disabled:opacity-50"
                              title="Desfazer a conferência gravada no Horus (somente itens ainda não faturados)"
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
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-50 hover:bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 text-xs font-bold transition"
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
        </div>
      )}

      {/* ── DRAWER LATERAL: RAIO-X DO CÁLCULO SPA (1 ITEM) ────────────────── */}
      {xrayItem && (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/40 backdrop-blur-[1px]">
          <div className="w-full max-w-2xl bg-white dark:bg-slate-900 h-full overflow-y-auto shadow-2xl border-l border-slate-200 dark:border-slate-800 flex flex-col">
            <div className="p-4 border-b border-slate-200 dark:border-slate-800 flex items-start justify-between gap-3 sticky top-0 bg-white dark:bg-slate-900 z-10">
              <div>
                <span className="text-xs font-bold uppercase text-indigo-600">Raio-X do Cálculo SPA</span>
                <h3 className="text-base font-bold text-slate-900 dark:text-white mt-0.5">{xrayItem.nom_item}</h3>
                <p className="text-xs font-mono text-slate-500 mt-0.5">
                  ISBN: {xrayItem.isbn || '—'} • Cód. Horus: {xrayItem.cod_item} • Contrato #{xrayItem.cod_ctr}
                </p>
              </div>
              <button
                onClick={() => setXrayItem(null)}
                className="p-2 rounded-xl hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-500"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-4 space-y-5 flex-1">
              {/* Decomposição Passo a Passo (Cálculo SPA) */}
              <div className="p-4 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 space-y-3">
                <h4 className="text-sm font-bold text-slate-800 dark:text-slate-100">
                  Passo a Passo da Fórmula
                </h4>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center">
                  <div className="p-2.5 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700">
                    <p className="text-xs font-bold text-slate-500">SGC (Compra)</p>
                    <p className="text-lg font-mono font-bold text-slate-900 dark:text-white">{fmtInt(xrayItem.sgc)}</p>
                  </div>
                  <div className="p-2.5 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700">
                    <p className="text-xs font-bold text-slate-500">SCC + SCE</p>
                    <p className="text-lg font-mono font-bold text-slate-900 dark:text-white">
                      {fmtInt(xrayItem.scc_total)}
                    </p>
                    <p className="text-xs text-slate-500">
                      Cli {xrayItem.scc_clientes} / Ev {xrayItem.sce_eventos}
                    </p>
                  </div>
                  <div className="p-2.5 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700">
                    <p className="text-xs font-bold text-slate-500">SDE (Locais)</p>
                    <p className="text-lg font-mono font-bold text-indigo-600">{fmtInt(xrayItem.sde)}</p>
                  </div>
                  <div className="p-2.5 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-300 dark:border-emerald-700">
                    <p className="text-xs font-bold text-emerald-700 dark:text-emerald-300">SPA Sugerido</p>
                    <p className="text-lg font-mono font-bold text-emerald-700 dark:text-emerald-300">
                      {fmtInt(xrayItem.spa)}
                    </p>
                  </div>
                </div>
                <div className="text-[13px] font-mono bg-white dark:bg-slate-900 p-3 rounded-xl border border-slate-200 dark:border-slate-700 space-y-1 text-slate-700 dark:text-slate-200">
                  <p>
                    <strong>SPAG</strong> = SGC ({xrayItem.sgc}) − SCC/SCE ({xrayItem.scc_total}) − SDE ({xrayItem.sde}) ={' '}
                    <strong>{xrayItem.spag_raw}</strong> {xrayItem.spag_raw < 0 ? '→ travado em 0' : ''}
                  </p>
                  <p>
                    <strong>SPA</strong> = MIN(SPAG={xrayItem.spag}, SCF={xrayItem.scf}) ={' '}
                    <strong className="text-emerald-700 dark:text-emerald-400">{xrayItem.spa} un.</strong>
                  </p>
                  <p>
                    <strong>SEP (Estoque Próprio)</strong> = MAX(0, ({xrayItem.sde} + {xrayItem.scc_total}) − {xrayItem.sgc}) ={' '}
                    <strong>{xrayItem.sep} un.</strong>
                  </p>
                </div>
              </div>

              {loadingXray ? (
                <div className="py-8 flex justify-center">
                  <Loader2 className="w-6 h-6 animate-spin text-indigo-600" />
                </div>
              ) : xrayData ? (
                <>
                  {/* Saldo Físico em Todas as Filiais e Locais */}
                  <div>
                    <h4 className="text-sm font-bold text-slate-800 dark:text-slate-100 mb-2 flex items-center justify-between">
                      <span>Estoque em Todas as Filiais e Locais</span>
                      <span className="text-xs font-mono text-slate-500">
                        No SDE: {fmtInt(xrayData.sde_selected)} • Todas filiais: {fmtInt(xrayData.sde_all_branches)}
                      </span>
                    </h4>
                    <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-700">
                      <table className="w-full text-left border-collapse text-[13px]">
                        <thead>
                          <tr className="bg-slate-50 dark:bg-slate-800 text-xs font-bold uppercase text-slate-500">
                            <th className="py-2 px-3">Filial</th>
                            <th className="py-2 px-3">Local</th>
                            <th className="py-2 px-3">Tipo</th>
                            <th className="py-2 px-3 text-right">Saldo</th>
                            <th className="py-2 px-3 text-center">No SDE?</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                          {xrayData.stock_locations.length === 0 ? (
                            <tr>
                              <td colSpan={5} className="py-4 text-center text-xs text-slate-500">
                                Sem saldo físico registrado nas filiais configuradas.
                              </td>
                            </tr>
                          ) : (
                            xrayData.stock_locations.map((loc, i) => (
                              <tr key={i} className={loc.included_in_sde ? 'bg-emerald-50/30 dark:bg-emerald-950/15' : ''}>
                                <td className="py-2 px-3 font-medium">{loc.branch_name}</td>
                                <td className="py-2 px-3">
                                  {loc.cod_local} — {loc.nom_local}
                                </td>
                                <td className="py-2 px-3 text-xs">{loc.tipo_label}</td>
                                <td className="py-2 px-3 text-right font-mono font-bold">{fmtInt(loc.saldo)}</td>
                                <td className="py-2 px-3 text-center">
                                  {loc.included_in_sde ? (
                                    <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 text-xs font-bold">
                                      Sim
                                    </span>
                                  ) : (
                                    <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-500 text-xs font-semibold">
                                      Fora do filtro
                                    </span>
                                  )}
                                </td>
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {/* Contratos de Fornecedores (SGC) */}
                  <div>
                    <h4 className="text-sm font-bold text-slate-800 dark:text-slate-100 mb-2">
                      Contratos de Fornecedores Ativos ({xrayData.supplier_contracts.length})
                    </h4>
                    <div className="space-y-1.5">
                      {xrayData.supplier_contracts.map((c, i) => (
                        <div
                          key={i}
                          className={`p-2.5 rounded-xl border flex items-center justify-between text-[13px] ${
                            c.is_current_contract
                              ? 'bg-indigo-50/60 dark:bg-indigo-950/30 border-indigo-300 dark:border-indigo-700'
                              : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700'
                          }`}
                        >
                          <div>
                            <p className="font-bold text-slate-800 dark:text-slate-100">
                              #{c.cod_ctr} — {c.nom_parceiro}
                              {c.is_current_contract && (
                                <span className="ml-2 text-xs font-bold text-indigo-700">(Contrato Atual)</span>
                              )}
                            </p>
                            <p className="text-xs text-slate-500">
                              {c.branch_name} • Data: {fmtDateBR(c.dat_ctr)}
                            </p>
                          </div>
                          <span className="font-mono font-bold text-slate-900 dark:text-white">
                            SCF: {fmtInt(c.saldo)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Clientes e Eventos */}
                  {(xrayData.client_contracts.length > 0 || xrayData.event_contracts.length > 0) && (
                    <div>
                      <h4 className="text-sm font-bold text-slate-800 dark:text-slate-100 mb-2">
                        Consignação com Clientes ({xrayData.client_contracts.length}) & Eventos ({xrayData.event_contracts.length})
                      </h4>
                      <div className="space-y-1.5">
                        {xrayData.client_contracts.map((c, i) => (
                          <div
                            key={`cli-${i}`}
                            className="p-2.5 rounded-xl border border-slate-200 dark:border-slate-700 flex items-center justify-between text-[13px]"
                          >
                            <span>
                              <span className="px-1.5 py-0.5 rounded bg-blue-100 text-blue-800 text-xs font-bold mr-2">
                                Cliente
                              </span>
                              #{c.cod_ctr} — {c.nom_parceiro} ({c.branch_name})
                            </span>
                            <span className="font-mono font-bold">{fmtInt(c.saldo)}</span>
                          </div>
                        ))}
                        {xrayData.event_contracts.map((c, i) => (
                          <div
                            key={`ev-${i}`}
                            className="p-2.5 rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50/40 dark:bg-amber-950/20 flex items-center justify-between text-[13px]"
                          >
                            <span>
                              <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-xs font-bold mr-2">
                                Evento
                              </span>
                              #{c.cod_ctr} — {c.nom_parceiro} ({c.branch_name})
                            </span>
                            <span className="font-mono font-bold">{fmtInt(c.saldo)}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              ) : null}
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL DE CONFIRMAÇÃO ANTES DE GERAR ACERTO ────────────────────── */}
      {confirmModalPayload && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/50 backdrop-blur-[1px]">
          <div className="w-full max-w-lg bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-2xl overflow-hidden">
            <div className="p-5 border-b border-slate-200 dark:border-slate-800">
              <h3 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <ShieldCheck className="w-5 h-5 text-emerald-600" />
                {confirmModalPayload.title}
              </h3>
              <p className="text-[13px] text-slate-500 mt-1">{confirmModalPayload.subtitle}</p>
            </div>
            <div className="p-5 space-y-3 text-[13px] text-slate-700 dark:text-slate-200">
              <div className="grid grid-cols-2 gap-3">
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800">
                  <p className="text-xs font-bold uppercase text-slate-500">Total de Exemplares</p>
                  <p className="text-xl font-mono font-bold text-emerald-600 mt-0.5">
                    {fmtInt(confirmModalPayload.items.reduce((acc, it) => acc + it.qtd_acertar, 0))} un.
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800">
                  <p className="text-xs font-bold uppercase text-slate-500">Valor Líquido Estimado</p>
                  <p className="text-xl font-mono font-bold text-slate-900 dark:text-white mt-0.5">
                    {fmtCurrency(
                      confirmModalPayload.items.reduce((acc, it) => acc + it.qtd_acertar * it.vlr_liquido, 0)
                    )}
                  </p>
                </div>
              </div>

              <div className="space-y-2">
                <p className="text-xs font-bold uppercase text-slate-500">Modo de Execução</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <button
                    type="button"
                    onClick={() => setExecutionMode('VALIDATE_ONLY')}
                    className={`p-3 rounded-xl border text-left transition ${
                      executionMode === 'VALIDATE_ONLY'
                        ? 'bg-indigo-50 dark:bg-indigo-950/40 border-indigo-500 ring-1 ring-indigo-500'
                        : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 hover:border-slate-300'
                    }`}
                  >
                    <p className="text-[13px] font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
                      <FileSpreadsheet className="w-4 h-4 text-indigo-600" />
                      Validar & Planilha
                    </p>
                    <p className="text-xs text-slate-500 mt-1">
                      Revalida ao vivo no Horus e gera a planilha conferida sem alterar o contrato no ERP.
                    </p>
                  </button>
                  <button
                    type="button"
                    onClick={() => setExecutionMode('COMMIT_HORUS')}
                    className={`p-3 rounded-xl border text-left transition ${
                      executionMode === 'COMMIT_HORUS'
                        ? 'bg-emerald-50 dark:bg-emerald-950/40 border-emerald-600 ring-1 ring-emerald-600'
                        : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 hover:border-slate-300'
                    }`}
                  >
                    <p className="text-[13px] font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
                      <Send className="w-4 h-4 text-emerald-600" />
                      Gravar Conferência no Horus
                    </p>
                    <p className="text-xs text-slate-500 mt-1">
                      Grava atomicamente em ITENS_CONTRATO (com estorno reversível antes do faturamento).
                    </p>
                  </button>
                </div>
              </div>

              <label className="flex items-start gap-2 cursor-pointer text-xs text-slate-700 dark:text-slate-300 pt-1">
                <input
                  type="checkbox"
                  checked={autoCapToMax}
                  onChange={(e) => setAutoCapToMax(e.target.checked)}
                  className="w-4 h-4 rounded text-emerald-600 mt-0.5"
                />
                <span>
                  <strong>Proteção Anti-Negativação (Recomendado):</strong> se o saldo real do contrato tiver diminuído no Horus, ajustar automaticamente para o máximo disponível.
                </span>
              </label>

              <div className="p-3.5 rounded-xl bg-emerald-50 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-800 text-xs text-emerald-900 dark:text-emerald-200 space-y-1">
                <p className="font-bold">Regras de Segurança Aplicadas Automaticamente:</p>
                <p>• Trava de linha transacional (UPDLOCK) e revalidação ao vivo de cada contrato no Horus.</p>
                <p>• Bloqueio automático de contratos encerrados ou com conferência pendente de faturamento.</p>
                <p>• Auditoria completa antes/depois gravada no Cronuz com opção de estorno seguro.</p>
              </div>
            </div>
            <div className="p-4 bg-slate-50 dark:bg-slate-800/60 border-t border-slate-200 dark:border-slate-800 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmModalPayload(null)}
                disabled={submittingSettlement}
                className="px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-200"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={executeSettlementValidation}
                disabled={submittingSettlement}
                className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl disabled:opacity-60 text-white text-[13px] font-bold ${
                  executionMode === 'COMMIT_HORUS'
                    ? 'bg-emerald-600 hover:bg-emerald-700'
                    : 'bg-indigo-600 hover:bg-indigo-700'
                }`}
              >
                {submittingSettlement ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : executionMode === 'COMMIT_HORUS' ? (
                  <Send className="w-4 h-4" />
                ) : (
                  <CheckCircle2 className="w-4 h-4" />
                )}
                {submittingSettlement
                  ? executionMode === 'COMMIT_HORUS'
                    ? 'Gravando no Horus...'
                    : 'Validando no Horus...'
                  : executionMode === 'COMMIT_HORUS'
                  ? 'Confirmar e Gravar no Horus'
                  : 'Confirmar e Validar Lote'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL DE RESULTADO DO LOTE (LINGUAGEM DO USUÁRIO + EXCEL) ────── */}
      {batchResultModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/50 backdrop-blur-[1px]">
          <div className="w-full max-w-4xl max-h-[88vh] bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-2xl flex flex-col overflow-hidden">
            <div className="p-5 border-b border-slate-200 dark:border-slate-800 flex items-start justify-between gap-3">
              <div>
                <h3 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                  <FileSpreadsheet className="w-5 h-5 text-emerald-600" />
                  Resultado da Validação — Lote #{batchResultModal.batch_id}
                </h3>
                <p className="text-[13px] text-slate-600 dark:text-slate-300 mt-1">{batchResultModal.message}</p>
              </div>
              <button
                onClick={() => setBatchResultModal(null)}
                className="p-2 rounded-xl hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-500"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-4 grid grid-cols-2 sm:grid-cols-4 gap-3 border-b border-slate-100 dark:border-slate-800">
              <div className="p-3 rounded-xl bg-emerald-50 dark:bg-emerald-950/30">
                <p className="text-xs font-bold text-emerald-700">Validados</p>
                <p className="text-xl font-mono font-bold text-emerald-800 dark:text-emerald-300">
                  {fmtInt(batchResultModal.summary.approved_count)}
                </p>
              </div>
              <div className="p-3 rounded-xl bg-amber-50 dark:bg-amber-950/30">
                <p className="text-xs font-bold text-amber-700">Ajustados ao Teto</p>
                <p className="text-xl font-mono font-bold text-amber-800 dark:text-amber-300">
                  {fmtInt(batchResultModal.summary.adjusted_count)}
                </p>
              </div>
              <div className="p-3 rounded-xl bg-rose-50 dark:bg-rose-950/30">
                <p className="text-xs font-bold text-rose-700">Bloqueados</p>
                <p className="text-xl font-mono font-bold text-rose-800 dark:text-rose-300">
                  {fmtInt(batchResultModal.summary.blocked_count)}
                </p>
              </div>
              <div className="p-3 rounded-xl bg-slate-100 dark:bg-slate-800">
                <p className="text-xs font-bold text-slate-600 dark:text-slate-300">Valor Confirmado</p>
                <p className="text-lg font-mono font-bold text-slate-900 dark:text-white">
                  {fmtCurrency(batchResultModal.summary.total_value_approved)}
                </p>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-4">
              <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-700">
                <table className="w-full text-left border-collapse text-[13px]">
                  <thead>
                    <tr className="bg-slate-50 dark:bg-slate-800 text-xs font-bold uppercase text-slate-500">
                      <th className="py-2 px-3">Status</th>
                      <th className="py-2 px-3">Fornecedor / Ctr</th>
                      <th className="py-2 px-3">Item / ISBN</th>
                      <th className="py-2 px-3 text-right">Confirmado</th>
                      <th className="py-2 px-3">Retorno</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {batchResultModal.results.map((r, i) => (
                      <tr key={i}>
                        <td className="py-2 px-3 whitespace-nowrap">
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
                        <td className="py-2 px-3">
                          <p className="font-semibold text-slate-800 dark:text-slate-100">{r.nom_fornecedor}</p>
                          <p className="text-xs font-mono text-slate-500">Contrato #{r.cod_ctr}</p>
                        </td>
                        <td className="py-2 px-3">
                          <p className="font-medium text-slate-800 dark:text-slate-100">{r.nom_item}</p>
                          <p className="text-xs font-mono text-slate-500">{r.isbn || `Cód. ${r.cod_item}`}</p>
                        </td>
                        <td className="py-2 px-3 text-right font-mono font-bold">
                          {fmtInt(r.qtd_confirmada)} / {fmtInt(r.qtd_solicitada)}
                        </td>
                        <td className="py-2 px-3 text-xs text-slate-600 dark:text-slate-300">{r.mensagem}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="p-4 bg-slate-50 dark:bg-slate-800/60 border-t border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2">
              <button
                onClick={() => downloadBatchExcel(batchResultModal.batch_id)}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold"
              >
                <Download className="w-4 h-4" />
                Baixar Planilha Validada (.xlsx)
              </button>
              <button
                onClick={() => setBatchResultModal(null)}
                className="px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-[13px] font-semibold"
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
