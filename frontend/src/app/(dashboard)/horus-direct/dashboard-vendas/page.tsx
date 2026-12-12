'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  BarChart3,
  BookOpen,
  Building2,
  CheckCircle2,
  ChevronRight,
  ClipboardList,
  Clock,
  Copy,
  FileSpreadsheet,
  Filter,
  Flame,
  Layers,
  Loader2,
  MessageCircle,
  Package,
  Percent,
  RefreshCw,
  Search,
  ShoppingBag,
  SlidersHorizontal,
  Store,
  Tag,
  Target,
  TrendingUp,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import * as XLSX from 'xlsx';
import { getToken, getUser } from '@/lib/auth';
import { DailySalesChart } from './DailySalesChart';
import { GoalsModal } from './GoalsModal';
import { ConsignmentDashboardTab } from './ConsignmentDashboardTab';
import {
  buildWhatsAppChargeMessage,
  buildWhatsAppUrl,
  FiltersMetaResponse,
  fmtBRL,
  fmtCompactBRL,
  fmtDateBR,
  fmtDec,
  fmtInt,
  fmtPct,
  fmtTimeShort,
  GoalMetrics,
  ItemRankingRow,
  LocalRankingRow,
  SalesDashboardOverview,
} from './types';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

type PeriodPreset = 'today' | 'yesterday' | '7d' | 'mtd' | 'prev_month' | 'custom';
type ActiveTab = 'overview' | 'locals' | 'genres' | 'publishers' | 'items' | 'consignment';
type LocalSortKey = 'sales_desc' | 'qty_desc' | 'goal_asc' | 'goal_desc' | 'discount_desc' | 'margin_desc' | 'today_desc';

function toIsoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function computePresetDates(preset: PeriodPreset, todayIso: string): { from: string; to: string } {
  const [y, m, d] = todayIso.split('-').map(Number);
  const base = new Date(y, (m || 1) - 1, d || 1);

  if (preset === 'today') {
    return { from: todayIso, to: todayIso };
  }
  if (preset === 'yesterday') {
    const prev = new Date(base);
    prev.setDate(prev.getDate() - 1);
    const iso = toIsoDate(prev);
    return { from: iso, to: iso };
  }
  if (preset === '7d') {
    const start = new Date(base);
    start.setDate(start.getDate() - 6);
    return { from: toIsoDate(start), to: todayIso };
  }
  if (preset === 'prev_month') {
    const firstPrev = new Date(base.getFullYear(), base.getMonth() - 1, 1);
    const lastPrev = new Date(base.getFullYear(), base.getMonth(), 0);
    return { from: toIsoDate(firstPrev), to: toIsoDate(lastPrev) };
  }
  // mtd (default)
  const firstCurr = new Date(base.getFullYear(), base.getMonth(), 1);
  return { from: toIsoDate(firstCurr), to: todayIso };
}

function getGoalStatusBadge(status: GoalMetrics['status']) {
  switch (status) {
    case 'ON_TRACK':
      return {
        label: 'No Ritmo',
        cls: 'bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/30',
        barCls: 'bg-emerald-500',
      };
    case 'ATTENTION':
      return {
        label: 'Atenção',
        cls: 'bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/30',
        barCls: 'bg-amber-500',
      };
    case 'CRITICAL':
      return {
        label: 'Crítico',
        cls: 'bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30',
        barCls: 'bg-rose-500',
      };
    default:
      return {
        label: 'Sem Meta',
        cls: 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700',
        barCls: 'bg-indigo-500',
      };
  }
}

function getRuptureBadge(status: ItemRankingRow['ruptura_status']) {
  switch (status) {
    case 'RUPTURA':
      return {
        label: 'RUPTURA',
        cls: 'bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-500/20 dark:text-rose-300 dark:border-rose-500/30',
      };
    case 'CRITICO':
      return {
        label: 'CRÍTICO',
        cls: 'bg-orange-100 text-orange-800 border-orange-200 dark:bg-orange-500/20 dark:text-orange-300 dark:border-orange-500/30',
      };
    case 'ATENCAO':
      return {
        label: 'ATENÇÃO',
        cls: 'bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-500/20 dark:text-amber-300 dark:border-amber-500/30',
      };
    default:
      return {
        label: 'OK',
        cls: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/30',
      };
  }
}

function DeltaPill({
  value,
  suffix = '%',
  invertGood = false,
}: {
  value: number | null | undefined;
  suffix?: string;
  invertGood?: boolean;
}) {
  if (value === null || value === undefined || Number.isNaN(value)) return null;
  const isPositive = value >= 0;
  const isGood = invertGood ? !isPositive : isPositive;
  return (
    <span
      className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-md text-xs font-bold ${
        isGood
          ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
          : 'bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300'
      }`}
    >
      {isPositive ? <ArrowUpRight className="w-3.5 h-3.5" /> : <ArrowDownRight className="w-3.5 h-3.5" />}
      {Math.abs(value).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
      {suffix}
    </span>
  );
}

export default function HorusSalesDashboardPage() {
  const todayDefault = useMemo(() => toIsoDate(new Date()), []);
  const mtdDefault = useMemo(() => computePresetDates('mtd', todayDefault), [todayDefault]);

  // Suporte Master multi-seller
  const [isMaster, setIsMaster] = useState(false);
  const [masterCompanies, setMasterCompanies] = useState<{ id: number; name: string }[]>([]);
  const [selectedCompanyId, setSelectedCompanyId] = useState<number | null>(null);

  // Metadados de filtros
  const [meta, setMeta] = useState<FiltersMetaResponse | null>(null);
  const [loadingMeta, setLoadingMeta] = useState(true);

  // Estado dos Filtros (por padrão: Mês Atual + todos os locais/editoras/itens)
  const [preset, setPreset] = useState<PeriodPreset>('mtd');
  const [dateFrom, setDateFrom] = useState<string>(mtdDefault.from);
  const [dateTo, setDateTo] = useState<string>(mtdDefault.to);
  const [compareMode, setCompareMode] = useState<'prev_period' | 'prev_year' | 'none'>('prev_period');
  const [selectedBranchIds, setSelectedBranchIds] = useState<number[]>([]);
  const [selectedLocalKeys, setSelectedLocalKeys] = useState<string[]>([]);
  const [selectedEditora, setSelectedEditora] = useState<string>('');
  const [selectedGenero, setSelectedGenero] = useState<string>('');
  const [sortBy, setSortBy] = useState<'value' | 'quantity'>('value');
  const [itemQuery, setItemQuery] = useState<string>('');
  const [itemQueryDraft, setItemQueryDraft] = useState<string>('');
  const [includeReturns, setIncludeReturns] = useState<boolean>(true);
  const [filtersOpen, setFiltersOpen] = useState<boolean>(false);

  // Dados da Dashboard
  const [data, setData] = useState<SalesDashboardOverview | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Navegação & controles de UI
  const [activeTab, setActiveTab] = useState<ActiveTab>('overview');
  const [localSort, setLocalSort] = useState<LocalSortKey>('sales_desc');
  const [genreSearch, setGenreSearch] = useState<string>('');
  const [pubSearch, setPubSearch] = useState<string>('');
  const [itemSearchLocal, setItemSearchLocal] = useState<string>('');
  const [onlyRuptureItems, setOnlyRuptureItems] = useState<boolean>(false);
  const [goalsModalOpen, setGoalsModalOpen] = useState<boolean>(false);

  // Detecta perfil Master vs Seller
  useEffect(() => {
    const u = getUser();
    const masterFlag = u?.type === 'MASTER';
    setIsMaster(masterFlag);
    if (masterFlag) {
      const token = getToken();
      fetch(`${API_URL}/companies?skip=0&limit=200`, {
        headers: { Authorization: `Bearer ${token}` },
      })
        .then((r) => (r.ok ? r.json() : []))
        .then((list) => {
          const arr = Array.isArray(list) ? list : list?.items || [];
          const horusList = arr
            .filter((c: any) => c.module_horus_sql)
            .map((c: any) => ({ id: c.id, name: c.name || c.trade_name || `Empresa #${c.id}` }));
          setMasterCompanies(horusList);
          if (horusList.length > 0) {
            setSelectedCompanyId((prev) => prev || horusList[0].id);
          } else {
            setLoadingMeta(false);
            setLoading(false);
          }
        })
        .catch(() => {
          setLoadingMeta(false);
          setLoading(false);
        });
    }
  }, []);

  // Carrega metadados de filtros (filiais, locais, editoras)
  const fetchMeta = useCallback(async () => {
    if (isMaster && !selectedCompanyId) return;
    setLoadingMeta(true);
    try {
      const token = getToken();
      const qs = new URLSearchParams();
      if (isMaster && selectedCompanyId) qs.set('company_id', String(selectedCompanyId));
      const res = await fetch(`${API_URL}/horus-direct/sales-dashboard/filters-meta?${qs.toString()}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      const json = await res.json();
      if (!res.ok) {
        throw new Error(json?.detail || 'Erro ao carregar filtros do Horus Direct.');
      }
      setMeta(json);
      if (json.today && preset === 'mtd') {
        const synced = computePresetDates('mtd', json.today);
        setDateFrom(synced.from);
        setDateTo(synced.to);
      }
    } catch (err: any) {
      setErrorMsg(err?.message || 'Erro ao carregar metadados do Horus Direct.');
    } finally {
      setLoadingMeta(false);
    }
  }, [isMaster, selectedCompanyId]);

  useEffect(() => {
    if (!isMaster || selectedCompanyId) {
      fetchMeta();
    }
  }, [isMaster, selectedCompanyId, fetchMeta]);

  // Carrega dados principais da Dashboard
  const fetchOverview = useCallback(
    async (forceRefresh = false) => {
      if (isMaster && !selectedCompanyId) return;
      setLoading(true);
      setErrorMsg(null);
      try {
        const token = getToken();
        const qs = new URLSearchParams({
          date_from: dateFrom,
          date_to: dateTo,
          compare_mode: compareMode,
          include_returns: String(includeReturns),
          sort_by: sortBy,
          top_items_limit: '60',
          top_publishers_limit: '60',
          top_genres_limit: '60',
        });
        if (isMaster && selectedCompanyId) qs.set('company_id', String(selectedCompanyId));
        if (selectedBranchIds.length > 0) qs.set('branch_ids', selectedBranchIds.join(','));
        if (selectedLocalKeys.length > 0) qs.set('local_keys', selectedLocalKeys.join(','));
        if (selectedEditora.trim()) qs.set('editora', selectedEditora.trim());
        if (selectedGenero.trim()) qs.set('genero', selectedGenero.trim());
        if (itemQuery.trim()) qs.set('item_query', itemQuery.trim());
        if (forceRefresh) qs.set('force_refresh', 'true');

        const res = await fetch(`${API_URL}/horus-direct/sales-dashboard/overview?${qs.toString()}`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        const json = await res.json();
        if (!res.ok) {
          throw new Error(json?.detail || 'Não foi possível consultar as vendas no Horus Direct.');
        }
        setData(json);
      } catch (err: any) {
        const msg = err?.message || 'Erro de conexão com o Horus Direct.';
        setErrorMsg(msg);
        toast.error(msg);
      } finally {
        setLoading(false);
      }
    },
    [
      isMaster,
      selectedCompanyId,
      dateFrom,
      dateTo,
      compareMode,
      includeReturns,
      selectedBranchIds,
      selectedLocalKeys,
      selectedEditora,
      selectedGenero,
      sortBy,
      itemQuery,
    ]
  );

  useEffect(() => {
    if (!isMaster || selectedCompanyId) {
      fetchOverview(false);
    }
  }, [fetchOverview, isMaster, selectedCompanyId]);

  const handleSelectPreset = (p: PeriodPreset) => {
    setPreset(p);
    if (p !== 'custom') {
      const refToday = meta?.today || todayDefault;
      const range = computePresetDates(p, refToday);
      setDateFrom(range.from);
      setDateTo(range.to);
    }
  };

  const toggleLocalKey = (key: string) => {
    setSelectedLocalKeys((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
    );
  };

  const toggleBranchId = (id: number) => {
    setSelectedBranchIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const clearAllFilters = () => {
    setSelectedBranchIds([]);
    setSelectedLocalKeys([]);
    setSelectedEditora('');
    setSelectedGenero('');
    setItemQuery('');
    setItemQueryDraft('');
    setIncludeReturns(true);
  };

  const activeFiltersCount =
    selectedBranchIds.length +
    selectedLocalKeys.length +
    (selectedEditora ? 1 : 0) +
    (selectedGenero ? 1 : 0) +
    (itemQuery ? 1 : 0) +
    (!includeReturns ? 1 : 0);

  const handleGlobalSortChange = (next: 'value' | 'quantity') => {
    setSortBy(next);
    setLocalSort(next === 'quantity' ? 'qty_desc' : 'sales_desc');
  };

  // Ordenação do ranking de locais
  const sortedLocals = useMemo(() => {
    const list = [...(data?.by_local || [])];
    list.sort((a, b) => {
      switch (localSort) {
        case 'qty_desc':
          return (b.qtd_liquida ?? b.qtd_vendida) - (a.qtd_liquida ?? a.qtd_vendida) || b.venda_liquida_real - a.venda_liquida_real;
        case 'goal_asc': {
          const av = a.goal.attainment_pct ?? 9999;
          const bv = b.goal.attainment_pct ?? 9999;
          return av - bv;
        }
        case 'goal_desc': {
          const av = a.goal.attainment_pct ?? -1;
          const bv = b.goal.attainment_pct ?? -1;
          return bv - av;
        }
        case 'discount_desc':
          return b.desconto_pct - a.desconto_pct;
        case 'margin_desc':
          return (b.margem_estimada_pct ?? -999) - (a.margem_estimada_pct ?? -999);
        case 'today_desc':
          return b.today_venda_liquida_real - a.today_venda_liquida_real;
        default:
          return b.venda_liquida_real - a.venda_liquida_real;
      }
    });
    return list;
  }, [data?.by_local, localSort]);

  const filteredGenres = useMemo(() => {
    const q = genreSearch.trim().toLowerCase();
    const list = data?.by_genre || [];
    if (!q) return list;
    return list.filter((g) => g.genero.toLowerCase().includes(q));
  }, [data?.by_genre, genreSearch]);

  const filteredPublishers = useMemo(() => {
    const q = pubSearch.trim().toLowerCase();
    const list = data?.by_publisher || [];
    if (!q) return list;
    return list.filter((p) => p.editora.toLowerCase().includes(q));
  }, [data?.by_publisher, pubSearch]);

  const filteredItems = useMemo(() => {
    const q = itemSearchLocal.trim().toLowerCase();
    let list = data?.by_item || [];
    if (onlyRuptureItems) {
      list = list.filter((i) => i.ruptura_status === 'RUPTURA' || i.ruptura_status === 'CRITICO');
    }
    if (q) {
      list = list.filter(
        (i) =>
          i.titulo.toLowerCase().includes(q) ||
          i.isbn.toLowerCase().includes(q) ||
          i.editora.toLowerCase().includes(q) ||
          (i.genero || '').toLowerCase().includes(q)
      );
    }
    return list;
  }, [data?.by_item, itemSearchLocal, onlyRuptureItems]);

  const ruptureCount = useMemo(
    () =>
      (data?.by_item || []).filter(
        (i) => i.ruptura_status === 'RUPTURA' || i.ruptura_status === 'CRITICO'
      ).length,
    [data?.by_item]
  );

  // Exportação Excel (3 abas)
  const handleExportExcel = () => {
    if (!data) return;
    const wb = XLSX.utils.book_new();

    const lojasSheet = XLSX.utils.json_to_sheet(
      data.by_local.map((l, idx) => ({
        '#': idx + 1,
        'Local de Estoque': l.local_estoque,
        Filial: l.filial_nome,
        'Venda Líquida Real (R$)': l.venda_liquida_real,
        'Share (%)': l.share_pct,
        'Meta Mensal (R$)': l.goal.goal_monthly,
        'Atingimento (%)': l.goal.attainment_pct ?? 0,
        'Ritmo Ideal (%)': l.goal.ideal_pacing_pct,
        'Venda Hoje (R$)': l.today_venda_liquida_real,
        Cupons: l.qtd_cupons,
        Exemplares: l.qtd_vendida,
        'Ticket Médio (R$)': l.ticket_medio,
        'PA (Livros/Cupom)': l.pa,
        'Desconto Médio (%)': l.desconto_pct,
        'Devoluções (R$)': l.valor_devolvido,
        'Custo Médio Total (R$)': l.custo_total,
        'Margem Estimada (%)': l.margem_estimada_pct ?? '',
        Responsável: l.responsible_name || '',
      }))
    );
    XLSX.utils.book_append_sheet(wb, lojasSheet, 'Lojas');

    const assuntosSheet = XLSX.utils.json_to_sheet(
      (data.by_genre || []).map((g, idx) => ({
        '#': idx + 1,
        'Assunto / Gênero': g.genero,
        'Venda Líquida Real (R$)': g.venda_liquida_real,
        'Share Valor (%)': g.share_pct,
        'Exemplares Líquidos': g.qtd_liquida,
        'Share Qtd (%)': g.share_qtd_pct ?? '',
        SKUs: g.qtd_skus,
        'Preço Médio (R$)': g.preco_medio,
        'Desconto Médio (%)': g.desconto_pct,
        'Margem Estimada (%)': g.margem_estimada_pct ?? '',
      }))
    );
    XLSX.utils.book_append_sheet(wb, assuntosSheet, 'Assuntos');

    const editorasSheet = XLSX.utils.json_to_sheet(
      data.by_publisher.map((p, idx) => ({
        '#': idx + 1,
        Editora: p.editora,
        'Venda Líquida Real (R$)': p.venda_liquida_real,
        'Share (%)': p.share_pct,
        'Exemplares Líquidos': p.qtd_liquida,
        SKUs: p.qtd_skus,
        'Preço Médio (R$)': p.preco_medio,
        'Desconto Médio (%)': p.desconto_pct,
        'Custo Total (R$)': p.custo_total,
        'Margem Estimada (%)': p.margem_estimada_pct ?? '',
      }))
    );
    XLSX.utils.book_append_sheet(wb, editorasSheet, 'Editoras');

    const itensSheet = XLSX.utils.json_to_sheet(
      data.by_item.map((i, idx) => ({
        '#': idx + 1,
        ISBN: i.isbn,
        Título: i.titulo,
        Editora: i.editora,
        'Assunto / Gênero': i.genero || '',
        'Qtd Líquida': i.qtd_liquida,
        'Venda Líquida Real (R$)': i.venda_liquida_real,
        'Preço Médio (R$)': i.preco_medio,
        'Desconto (%)': i.desconto_pct,
        'Custo Unit. (R$)': i.custo_unitario,
        'Margem (%)': i.margem_estimada_pct ?? '',
        'Estoque Atual': i.estoque_atual,
        'Cobertura (dias)': i.cobertura_dias ?? '',
        'Status Estoque': i.ruptura_status,
      }))
    );
    XLSX.utils.book_append_sheet(wb, itensSheet, 'Top Itens');

    XLSX.writeFile(wb, `Dashboard_Vendas_Horus_${dateFrom}_a_${dateTo}.xlsx`);
    toast.success('Planilha exportada com sucesso!');
  };

  const handleCopyCharge = (row: LocalRankingRow) => {
    const msg = buildWhatsAppChargeMessage(row, dateFrom, dateTo);
    navigator.clipboard?.writeText(msg);
    toast.success(`Resumo de "${row.local_estoque}" copiado para a área de transferência!`);
  };

  const handleOpenWhatsApp = (row: LocalRankingRow) => {
    const msg = buildWhatsAppChargeMessage(row, dateFrom, dateTo);
    const url = buildWhatsAppUrl(row.responsible_whatsapp, msg);
    window.open(url, '_blank', 'noopener,noreferrer');
  };

  const handleAlertClick = (type: string) => {
    if (type === 'STOCK_RUPTURE') {
      setOnlyRuptureItems(true);
      setActiveTab('items');
    } else if (type === 'GOAL_CRITICAL') {
      setLocalSort('goal_asc');
      setActiveTab('locals');
    } else if (type === 'HIGH_DISCOUNT') {
      setLocalSort('discount_desc');
      setActiveTab('locals');
    } else if (type === 'NO_SALES_TODAY') {
      setLocalSort('today_desc');
      setActiveTab('locals');
    }
  };

  const localNameByKey = useMemo(() => {
    const map: Record<string, string> = {};
    (meta?.locais || []).forEach((l) => {
      map[l.key] = l.nom_local;
    });
    (data?.by_local || []).forEach((l) => {
      map[l.key] = l.local_estoque;
    });
    return map;
  }, [meta?.locais, data?.by_local]);

  const goalSummary = data?.goal_summary;
  const goalBadge = getGoalStatusBadge(goalSummary?.status || 'NO_GOAL');
  const displayAttainmentPct = goalSummary
    ? goalSummary.is_mtd_or_full_month
      ? goalSummary.attainment_pct
      : goalSummary.period_attainment_pct
    : null;
  const displayTargetGoal = goalSummary
    ? goalSummary.is_mtd_or_full_month
      ? goalSummary.goal_monthly
      : goalSummary.goal_period_target
    : 0;

  return (
    <div className="min-h-screen bg-slate-50/70 dark:bg-slate-950 p-3 md:p-6 space-y-4 md:space-y-5 pb-16">
      {/* ── CABEÇALHO EXECUTIVO (Ações primárias em ponto único) ── */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2 flex-wrap">
            <h1 className="text-lg md:text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
              Dashboard de Vendas
            </h1>
            <span className="px-2 py-0.5 rounded-md bg-indigo-100 dark:bg-indigo-500/20 text-indigo-700 dark:text-indigo-300 text-xs font-bold">
              Horus Direct
            </span>
            {data?.today_pulse && (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-emerald-100 dark:bg-emerald-500/20 text-emerald-800 dark:text-emerald-300 text-xs font-bold border border-emerald-200 dark:border-emerald-500/30">
                <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
                Hoje: {fmtBRL(data.today_pulse.venda_liquida_real)} ({fmtInt(data.today_pulse.qtd_cupons)} cupons
                {data.today_pulse.ultima_venda_em
                  ? ` · últ. ${fmtTimeShort(data.today_pulse.ultima_venda_em)}`
                  : ''}
                )
              </span>
            )}
          </div>
          <p className="text-xs md:text-[13px] text-slate-500 dark:text-slate-400">
            Visão consolidada multi-loja em tempo real · Ranking por Local de Estoque, Assuntos (Gênero), Editoras, Itens e Metas.
            {data?.meta && (
              <span className="ml-2 text-slate-400 dark:text-slate-500">
                ({data.meta.from_cache ? `cache ${data.meta.cache_age_seconds}s` : `${data.meta.elapsed_ms}ms`})
              </span>
            )}
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {isMaster && masterCompanies.length > 0 && (
            <select
              value={selectedCompanyId || ''}
              onChange={(e) => {
                setSelectedCompanyId(Number(e.target.value));
                clearAllFilters();
              }}
              className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-semibold text-slate-800 dark:text-slate-100"
            >
              {masterCompanies.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          )}

          <button
            type="button"
            onClick={() => setGoalsModalOpen(true)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-semibold shadow-sm transition-colors cursor-pointer"
          >
            <Target className="w-4 h-4" />
            Metas do Mês
          </button>

          <button
            type="button"
            onClick={handleExportExcel}
            disabled={!data || loading}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-[13px] font-semibold text-slate-700 dark:text-slate-200 transition-colors cursor-pointer disabled:opacity-50"
          >
            <FileSpreadsheet className="w-4 h-4 text-emerald-600" />
            <span className="hidden sm:inline">Excel</span>
          </button>

          <button
            type="button"
            onClick={() => fetchOverview(true)}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-[13px] font-semibold text-slate-700 dark:text-slate-200 transition-colors cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin text-indigo-600' : ''}`} />
            <span className="hidden sm:inline">Atualizar</span>
          </button>
        </div>
      </div>

      {/* ── BARRA DE PERÍODO 1-TOQUE + GAVETA DE FILTROS ── */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 md:p-4 shadow-sm space-y-3">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
          {/* Atalhos de Período roláveis no celular */}
          <div className="flex items-center gap-1.5 overflow-x-auto pb-1 md:pb-0 no-scrollbar">
            {(
              [
                { id: 'today', label: 'Hoje' },
                { id: 'yesterday', label: 'Ontem' },
                { id: '7d', label: '7 dias' },
                { id: 'mtd', label: 'Mês Atual' },
                { id: 'prev_month', label: 'Mês Anterior' },
                { id: 'custom', label: 'Período' },
              ] as { id: PeriodPreset; label: string }[]
            ).map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => handleSelectPreset(p.id)}
                className={`px-3 py-1.5 rounded-xl text-[13px] font-semibold whitespace-nowrap transition-colors cursor-pointer ${
                  preset === p.id
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200/80 dark:hover:bg-slate-700'
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {/* Alternador Global de Ordenação: Valor (R$) vs Quantidade (Ex.) */}
            <div
              className="inline-flex items-center rounded-xl bg-slate-100 dark:bg-slate-800 p-0.5 border border-slate-200 dark:border-slate-700"
              role="group"
              aria-label="Ordenar rankings por"
            >
              <button
                type="button"
                onClick={() => handleGlobalSortChange('value')}
                className={`px-3 py-1 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                  sortBy === 'value'
                    ? 'bg-white dark:bg-slate-700 text-indigo-700 dark:text-indigo-300 shadow-xs'
                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                R$ Valor
              </button>
              <button
                type="button"
                onClick={() => handleGlobalSortChange('quantity')}
                className={`px-3 py-1 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                  sortBy === 'quantity'
                    ? 'bg-white dark:bg-slate-700 text-indigo-700 dark:text-indigo-300 shadow-xs'
                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                Qtd Unidades
              </button>
            </div>

            {/* Comparativo */}
            <select
              value={compareMode}
              onChange={(e) => setCompareMode(e.target.value as any)}
              className="px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-[13px] font-semibold text-slate-700 dark:text-slate-200"
              aria-label="Modo de comparação"
            >
              <option value="prev_period">vs. Período Anterior</option>
              <option value="prev_year">vs. Ano Anterior (YoY)</option>
              <option value="none">Sem Comparativo</option>
            </select>

            <button
              type="button"
              onClick={() => setFiltersOpen((v) => !v)}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-[13px] font-semibold transition-colors cursor-pointer ${
                filtersOpen || activeFiltersCount > 0
                  ? 'border-indigo-300 bg-indigo-50 text-indigo-700 dark:border-indigo-500/40 dark:bg-indigo-500/15 dark:text-indigo-300'
                  : 'border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-700 dark:text-slate-200'
              }`}
            >
              <SlidersHorizontal className="w-4 h-4" />
              Filtros
              {activeFiltersCount > 0 && (
                <span className="px-1.5 py-0.2 rounded-full bg-indigo-600 text-white text-xs font-bold">
                  {activeFiltersCount}
                </span>
              )}
            </button>
          </div>
        </div>

        {/* Datas personalizadas */}
        {preset === 'custom' && (
          <div className="flex flex-wrap items-center gap-2.5 pt-2 border-t border-slate-100 dark:border-slate-800">
            <div className="flex items-center gap-2">
              <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">De:</label>
              <input
                type="date"
                value={dateFrom}
                onChange={(e) => setDateFrom(e.target.value)}
                className="px-3 py-1.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] font-medium text-slate-900 dark:text-white"
              />
            </div>
            <div className="flex items-center gap-2">
              <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">Até:</label>
              <input
                type="date"
                value={dateTo}
                onChange={(e) => setDateTo(e.target.value)}
                className="px-3 py-1.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] font-medium text-slate-900 dark:text-white"
              />
            </div>
          </div>
        )}

        {/* Gaveta Expansível de Filtros */}
        {filtersOpen && (
          <div className="pt-3 border-t border-slate-100 dark:border-slate-800 space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {/* Filtro de Assunto / Gênero */}
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">
                  Assunto / Gênero
                </label>
                <select
                  value={selectedGenero}
                  onChange={(e) => setSelectedGenero(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] text-slate-900 dark:text-white"
                >
                  <option value="">Todos os Assuntos</option>
                  {(meta?.generos || []).map((g) => (
                    <option key={g} value={g}>
                      {g}
                    </option>
                  ))}
                </select>
              </div>

              {/* Filtro de Editora */}
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">
                  Editora
                </label>
                <select
                  value={selectedEditora}
                  onChange={(e) => setSelectedEditora(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] text-slate-900 dark:text-white"
                >
                  <option value="">Todas as Editoras</option>
                  {(meta?.editoras || []).map((ed) => (
                    <option key={ed} value={ed}>
                      {ed}
                    </option>
                  ))}
                </select>
              </div>

              {/* Filtro de Item / ISBN */}
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">
                  Item / ISBN / Título
                </label>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    setItemQuery(itemQueryDraft.trim());
                  }}
                  className="flex gap-1.5"
                >
                  <div className="relative flex-1">
                    <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={itemQueryDraft}
                      onChange={(e) => setItemQueryDraft(e.target.value)}
                      placeholder="Buscar ISBN ou título..."
                      className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] text-slate-900 dark:text-white"
                    />
                  </div>
                  <button
                    type="submit"
                    className="px-3 py-2 rounded-xl bg-slate-900 dark:bg-indigo-600 text-white text-xs font-semibold cursor-pointer"
                  >
                    Filtrar
                  </button>
                </form>
              </div>

              {/* Opção Devoluções */}
              <div className="flex flex-col justify-end">
                <label className="inline-flex items-center gap-2.5 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/60 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={includeReturns}
                    onChange={(e) => setIncludeReturns(e.target.checked)}
                    className="w-4 h-4 rounded accent-indigo-600"
                  />
                  <span className="text-[13px] font-medium text-slate-700 dark:text-slate-200">
                    Abater devoluções (Venda Líquida Real)
                  </span>
                </label>
              </div>
            </div>

            {/* Filiais */}
            {meta && meta.branches.length > 1 && (
              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <span className="text-xs font-semibold text-slate-600 dark:text-slate-300 flex items-center gap-1.5">
                    <Building2 className="w-3.5 h-3.5" /> Filiais ({selectedBranchIds.length || 'Todas'})
                  </span>
                  {selectedBranchIds.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setSelectedBranchIds([])}
                      className="text-xs font-semibold text-indigo-600 hover:underline cursor-pointer"
                    >
                      Selecionar todas
                    </button>
                  )}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {meta.branches.map((b) => {
                    const active = selectedBranchIds.includes(b.id);
                    return (
                      <button
                        key={b.id}
                        type="button"
                        onClick={() => toggleBranchId(b.id)}
                        className={`px-3 py-1.5 rounded-xl text-xs font-semibold border transition-colors cursor-pointer ${
                          active
                            ? 'bg-indigo-600 text-white border-indigo-600'
                            : 'bg-slate-50 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-indigo-300'
                        }`}
                      >
                        {b.nome}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Locais de Estoque (Lojas) */}
            {meta && meta.locais.length > 0 && (
              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <span className="text-xs font-semibold text-slate-600 dark:text-slate-300 flex items-center gap-1.5">
                    <Store className="w-3.5 h-3.5" /> Locais de Estoque / Lojas (
                    {selectedLocalKeys.length || 'Todos'})
                  </span>
                  {selectedLocalKeys.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setSelectedLocalKeys([])}
                      className="text-xs font-semibold text-indigo-600 hover:underline cursor-pointer"
                    >
                      Selecionar todos
                    </button>
                  )}
                </div>
                <div className="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto">
                  {meta.locais.map((l) => {
                    const active = selectedLocalKeys.includes(l.key);
                    return (
                      <button
                        key={l.key}
                        type="button"
                        onClick={() => toggleLocalKey(l.key)}
                        className={`px-3 py-1.5 rounded-xl text-xs font-semibold border transition-colors cursor-pointer ${
                          active
                            ? 'bg-indigo-600 text-white border-indigo-600'
                            : 'bg-slate-50 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-indigo-300'
                        }`}
                      >
                        {l.nom_local}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Chips de Cross-Filter Ativos */}
        {activeFiltersCount > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 pt-2 border-t border-slate-100 dark:border-slate-800">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 mr-1 flex items-center gap-1">
              <Filter className="w-3.5 h-3.5" /> Filtros ativos:
            </span>
            {selectedLocalKeys.map((k) => (
              <button
                key={k}
                type="button"
                onClick={() => toggleLocalKey(k)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-indigo-100 dark:bg-indigo-500/20 text-indigo-800 dark:text-indigo-200 text-xs font-semibold cursor-pointer"
              >
                Loja: {localNameByKey[k] || k}
                <X className="w-3.5 h-3.5" />
              </button>
            ))}
            {selectedGenero && (
              <button
                type="button"
                onClick={() => setSelectedGenero('')}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-teal-100 dark:bg-teal-500/20 text-teal-800 dark:text-teal-200 text-xs font-semibold cursor-pointer"
              >
                Assunto: {selectedGenero}
                <X className="w-3.5 h-3.5" />
              </button>
            )}
            {selectedEditora && (
              <button
                type="button"
                onClick={() => setSelectedEditora('')}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-violet-100 dark:bg-violet-500/20 text-violet-800 dark:text-violet-200 text-xs font-semibold cursor-pointer"
              >
                Editora: {selectedEditora}
                <X className="w-3.5 h-3.5" />
              </button>
            )}
            {itemQuery && (
              <button
                type="button"
                onClick={() => {
                  setItemQuery('');
                  setItemQueryDraft('');
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-100 dark:bg-emerald-500/20 text-emerald-800 dark:text-emerald-200 text-xs font-semibold cursor-pointer"
              >
                Item: {itemQuery}
                <X className="w-3.5 h-3.5" />
              </button>
            )}
            {!includeReturns && (
              <button
                type="button"
                onClick={() => setIncludeReturns(true)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-amber-100 dark:bg-amber-500/20 text-amber-800 dark:text-amber-200 text-xs font-semibold cursor-pointer"
              >
                Sem abater devoluções
                <X className="w-3.5 h-3.5" />
              </button>
            )}
            <button
              type="button"
              onClick={clearAllFilters}
              className="text-xs font-semibold text-rose-600 dark:text-rose-400 hover:underline ml-1 cursor-pointer"
            >
              Limpar tudo
            </button>
          </div>
        )}
      </div>

      {/* Erro explícito (Transparência total — nunca silencia falhas do Horus) */}
      {errorMsg && (
        <div className="rounded-2xl border border-rose-200 dark:border-rose-500/30 bg-rose-50 dark:bg-rose-950/30 p-4 flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-rose-600 dark:text-rose-400 shrink-0 mt-0.5" />
          <div className="flex-1">
            <h3 className="text-sm font-bold text-rose-900 dark:text-rose-200">
              Falha ao consultar o Horus Direct
            </h3>
            <p className="text-[13px] text-rose-800 dark:text-rose-300 mt-0.5">{errorMsg}</p>
          </div>
        </div>
      )}

      {/* Loading inicial */}
      {loading && !data ? (
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-12 flex flex-col items-center justify-center gap-3">
          <Loader2 className="w-8 h-8 animate-spin text-indigo-600" />
          <p className="text-sm font-semibold text-slate-700 dark:text-slate-200">
            Consultando vendas em tempo real no Horus Direct...
          </p>
        </div>
      ) : data ? (
        <>
          {/* ── CARD HERÓI: TERMÔMETRO DA META & RITMO (PACING) ── */}
          <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 md:p-5 shadow-sm">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 mb-3">
              <div className="flex items-center gap-2.5 flex-wrap">
                <span className="inline-flex items-center gap-1.5 text-sm md:text-base font-bold text-slate-900 dark:text-white">
                  <Target className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                  Acompanhamento de Meta ({goalSummary?.year_month})
                </span>
                <span className={`px-2.5 py-0.5 rounded-full text-xs font-bold border ${goalBadge.cls}`}>
                  {goalBadge.label}
                </span>
                {goalSummary && goalSummary.goal_monthly > 0 && goalSummary.is_mtd_or_full_month && (
                  <span className="text-xs text-slate-500 dark:text-slate-400">
                    Dia {goalSummary.days_elapsed_month}/{goalSummary.days_in_month} · Ritmo ideal:{' '}
                    <strong className="text-slate-700 dark:text-slate-200">
                      {fmtPct(goalSummary.ideal_pacing_pct, 1)}
                    </strong>
                  </span>
                )}
              </div>

              {goalSummary && goalSummary.goal_monthly > 0 ? (
                <div className="text-left md:text-right">
                  <span className="text-sm md:text-base font-bold text-slate-900 dark:text-white">
                    {fmtBRL(data.kpis.venda_liquida_real)}
                  </span>
                  <span className="text-xs md:text-[13px] text-slate-500 dark:text-slate-400">
                    {' '}
                    / {fmtBRL(displayTargetGoal)}
                    {!goalSummary.is_mtd_or_full_month && (
                      <span className="ml-1">(proporcional ao período)</span>
                    )}
                  </span>
                </div>
              ) : (
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  Nenhuma meta definida para {goalSummary?.year_month}. Use o botão &ldquo;Metas do Mês&rdquo; no topo.
                </span>
              )}
            </div>

            {goalSummary && goalSummary.goal_monthly > 0 && (
              <>
                {/* Barra de Progresso com marcador de Ritmo Ideal */}
                <div className="relative h-4 rounded-full bg-slate-100 dark:bg-slate-800 overflow-visible mb-4">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${goalBadge.barCls}`}
                    style={{ width: `${Math.min(100, Math.max(0, displayAttainmentPct ?? 0))}%` }}
                  />
                  {goalSummary.is_mtd_or_full_month && (
                    <div
                      className="absolute top-[-4px] bottom-[-4px] w-0.5 bg-slate-900 dark:bg-white z-10"
                      style={{ left: `${Math.min(99, Math.max(1, goalSummary.ideal_pacing_pct))}%` }}
                      title={`Ritmo ideal hoje: ${fmtPct(goalSummary.ideal_pacing_pct, 1)} (${fmtBRL(goalSummary.expected_to_date)})`}
                    />
                  )}
                </div>

                <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                  <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-3">
                    <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                      Atingimento
                    </p>
                    <p className="text-base md:text-lg font-bold text-slate-900 dark:text-white mt-0.5">
                      {fmtPct(displayAttainmentPct, 1)}
                    </p>
                    {goalSummary.pacing_delta_pct !== null && (
                      <p
                        className={`text-xs font-semibold mt-0.5 ${
                          goalSummary.pacing_delta_pct >= 0
                            ? 'text-emerald-600 dark:text-emerald-400'
                            : 'text-rose-600 dark:text-rose-400'
                        }`}
                      >
                        {goalSummary.pacing_delta_pct >= 0 ? '+' : ''}
                        {fmtDec(goalSummary.pacing_delta_pct, 1)} p.p. vs ritmo
                      </p>
                    )}
                  </div>

                  <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-3">
                    <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                      {goalSummary.is_mtd_or_full_month ? 'Projeção Fechamento' : 'Média Diária Atual'}
                    </p>
                    <p className="text-base md:text-lg font-bold text-slate-900 dark:text-white mt-0.5">
                      {goalSummary.is_mtd_or_full_month
                        ? fmtCompactBRL(goalSummary.projected_month_end)
                        : fmtCompactBRL(goalSummary.current_daily_avg)}
                    </p>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                      {goalSummary.is_mtd_or_full_month && goalSummary.projected_month_end !== null
                        ? goalSummary.projected_month_end >= goalSummary.goal_monthly
                          ? `Acima em ${fmtCompactBRL(goalSummary.projected_month_end - goalSummary.goal_monthly)}`
                          : `Déficit proj.: ${fmtCompactBRL(goalSummary.goal_monthly - goalSummary.projected_month_end)}`
                        : `Meta mensal: ${fmtCompactBRL(goalSummary.goal_monthly)}`}
                    </p>
                  </div>

                  <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-3">
                    <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                      Falta para a Meta
                    </p>
                    <p className="text-base md:text-lg font-bold text-slate-900 dark:text-white mt-0.5">
                      {goalSummary.remaining_amount > 0 ? fmtCompactBRL(goalSummary.remaining_amount) : 'Meta Batida!'}
                    </p>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                      {goalSummary.days_remaining_month > 0
                        ? `${goalSummary.days_remaining_month} dias restantes no mês`
                        : 'Competência encerrada'}
                    </p>
                  </div>

                  <div className="rounded-xl bg-indigo-50/70 dark:bg-indigo-500/10 border border-indigo-200/70 dark:border-indigo-500/20 p-3">
                    <p className="text-xs font-semibold text-indigo-800 dark:text-indigo-300">
                      Meta Diária Necessária
                    </p>
                    <p className="text-base md:text-lg font-bold text-indigo-900 dark:text-indigo-200 mt-0.5">
                      {fmtBRL(goalSummary.required_daily_avg)}/dia
                    </p>
                    <p className="text-xs text-indigo-700/80 dark:text-indigo-300/80 mt-0.5">
                      Média atual: {fmtCompactBRL(goalSummary.current_daily_avg)}/dia
                    </p>
                  </div>
                </div>
              </>
            )}
          </div>

          {/* ── GRID DE KPIS EXECUTIVOS (6 indicadores) ── */}
          <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
            {/* 1. Venda Líquida Real */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-sm">
              <div className="flex items-center justify-between gap-1">
                <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                  Venda Líquida
                </span>
                <DeltaPill value={data.kpis.deltas.venda_liquida_real_pct} />
              </div>
              <p className="text-lg md:text-xl font-bold text-slate-900 dark:text-white mt-1.5 tracking-tight">
                {fmtCompactBRL(data.kpis.venda_liquida_real)}
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 truncate" title={fmtBRL(data.kpis.venda_liquida_real)}>
                Devol.: {fmtCompactBRL(data.kpis.valor_devolvido)} ({fmtPct(data.kpis.devolucao_pct, 1)})
              </p>
            </div>

            {/* 2. Cupons / NFs */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-sm">
              <div className="flex items-center justify-between gap-1">
                <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                  Cupons / NFs
                </span>
                <DeltaPill value={data.kpis.deltas.qtd_cupons_pct} />
              </div>
              <p className="text-lg md:text-xl font-bold text-slate-900 dark:text-white mt-1.5">
                {fmtInt(data.kpis.qtd_cupons)}
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                {fmtInt(data.kpis.qtd_liquida)} exemplares líq.
              </p>
            </div>

            {/* 3. Ticket Médio */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-sm">
              <div className="flex items-center justify-between gap-1">
                <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                  Ticket Médio
                </span>
                <DeltaPill value={data.kpis.deltas.ticket_medio_pct} />
              </div>
              <p className="text-lg md:text-xl font-bold text-slate-900 dark:text-white mt-1.5">
                {fmtBRL(data.kpis.ticket_medio)}
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                Hoje: {fmtBRL(data.today_pulse.ticket_medio)}
              </p>
            </div>

            {/* 4. PA — Peças por Atendimento */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-sm">
              <div className="flex items-center justify-between gap-1">
                <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                  PA (Livros/Cupom)
                </span>
                <DeltaPill value={data.kpis.deltas.pa_pct} />
              </div>
              <p className="text-lg md:text-xl font-bold text-slate-900 dark:text-white mt-1.5">
                {fmtDec(data.kpis.pa, 2)}
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                Hoje: {fmtDec(data.today_pulse.pa, 2)} ex./cupom
              </p>
            </div>

            {/* 5. Desconto Médio */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-sm">
              <div className="flex items-center justify-between gap-1">
                <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                  Desconto Médio
                </span>
                <DeltaPill value={data.kpis.deltas.desconto_pp} suffix="pp" invertGood />
              </div>
              <p className="text-lg md:text-xl font-bold text-slate-900 dark:text-white mt-1.5">
                {fmtPct(data.kpis.desconto_pct, 1)}
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                Bruto: {fmtCompactBRL(data.kpis.venda_bruta)}
              </p>
            </div>

            {/* 6. Margem Estimada (sobre Custo Médio) */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-sm">
              <div className="flex items-center justify-between gap-1">
                <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                  Margem Estimada
                </span>
                <DeltaPill value={data.kpis.deltas.margem_pp} suffix="pp" />
              </div>
              <p className="text-lg md:text-xl font-bold text-emerald-700 dark:text-emerald-400 mt-1.5">
                {fmtPct(data.kpis.margem_estimada_pct, 1)}
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                {fmtCompactBRL(data.kpis.margem_estimada_valor)} · cob. {fmtPct(data.kpis.custo_cobertura_pct, 0)}
              </p>
            </div>
          </div>

          {data.period.compare_label && (
            <p className="text-xs text-slate-500 dark:text-slate-400 -mt-1 px-1">
              Comparativo ativo: <strong>{data.period.compare_label}</strong>
              {data.previous_period && (
                <> — Venda anterior: <strong>{fmtBRL(data.previous_period.venda_liquida_real)}</strong></>
              )}
            </p>
          )}

          {/* ── PONTOS DE ATENÇÃO (Alertas Inteligentes Acionáveis) ── */}
          {data.alerts.length > 0 && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              {data.alerts.map((al, idx) => (
                <button
                  key={`${al.type}-${idx}`}
                  type="button"
                  onClick={() => handleAlertClick(al.type)}
                  className={`text-left rounded-2xl border p-3.5 flex items-start justify-between gap-3 transition-all hover:shadow-sm cursor-pointer ${
                    al.severity === 'danger'
                      ? 'bg-rose-50/70 border-rose-200 dark:bg-rose-950/25 dark:border-rose-500/30'
                      : 'bg-amber-50/70 border-amber-200 dark:bg-amber-950/25 dark:border-amber-500/30'
                  }`}
                >
                  <div className="flex items-start gap-2.5">
                    <AlertTriangle
                      className={`w-4 h-4 shrink-0 mt-0.5 ${
                        al.severity === 'danger'
                          ? 'text-rose-600 dark:text-rose-400'
                          : 'text-amber-600 dark:text-amber-400'
                      }`}
                    />
                    <div>
                      <p
                        className={`text-[13px] font-bold ${
                          al.severity === 'danger'
                            ? 'text-rose-900 dark:text-rose-200'
                            : 'text-amber-900 dark:text-amber-200'
                        }`}
                      >
                        {al.title}
                      </p>
                      <p className="text-xs text-slate-700 dark:text-slate-300 mt-0.5">
                        {al.detail}
                      </p>
                    </div>
                  </div>
                  <ChevronRight className="w-4 h-4 text-slate-400 shrink-0 mt-1" />
                </button>
              ))}
            </div>
          )}

          {/* ── ABAS DE NAVEGAÇÃO (Mobile First Sticky) ── */}
          <div className="flex items-center gap-1.5 overflow-x-auto pb-1 no-scrollbar border-b border-slate-200 dark:border-slate-800">
            {(
              [
                { id: 'overview', label: 'Visão Geral', icon: BarChart3 },
                { id: 'locals', label: `Lojas (${data.by_local.length})`, icon: Store },
                { id: 'genres', label: `Assuntos (${(data.by_genre || []).length})`, icon: Tag },
                { id: 'publishers', label: `Editoras (${data.by_publisher.length})`, icon: BookOpen },
                { id: 'items', label: `Top Itens (${data.by_item.length})`, icon: Package, badge: ruptureCount },
                ...(meta?.consignment_permissions?.any_enabled
                  ? [{ id: 'consignment' as ActiveTab, label: 'Acertos Consignação', icon: ClipboardList }]
                  : []),
              ] as { id: ActiveTab; label: string; icon: any; badge?: number }[]
            ).map((t) => {
              const Icon = t.icon;
              const isAct = activeTab === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setActiveTab(t.id)}
                  className={`inline-flex items-center gap-2 px-4 py-2.5 rounded-t-xl text-[13px] font-bold whitespace-nowrap border-b-2 transition-colors cursor-pointer ${
                    isAct
                      ? 'border-indigo-600 text-indigo-700 dark:text-indigo-300 bg-indigo-50/50 dark:bg-indigo-500/10'
                      : 'border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  {t.label}
                  {t.badge !== undefined && t.badge > 0 && (
                    <span className="px-1.5 py-0.2 rounded-full bg-rose-600 text-white text-xs font-bold">
                      {t.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          {/* ════════════════════════════════════════════════════════════════
              ABA 1: VISÃO GERAL
          ════════════════════════════════════════════════════════════════ */}
          {activeTab === 'overview' && (
            <div className="space-y-4 md:space-y-5">
              <DailySalesChart series={data.daily_series} todayIso={data.today_pulse.date} />

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                {/* Top Lojas (Resumo rápido com WhatsApp) */}
                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm flex flex-col">
                  <div className="flex items-center justify-between gap-2 mb-3">
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                      <Store className="w-4 h-4 text-indigo-600" />
                      Ranking de Lojas
                    </h3>
                    <button
                      type="button"
                      onClick={() => setActiveTab('locals')}
                      className="text-xs font-semibold text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer"
                    >
                      Ver todas ({data.by_local.length})
                    </button>
                  </div>
                  <div className="space-y-2.5 flex-1">
                    {data.by_local.slice(0, 6).map((loc, idx) => {
                      const bdg = getGoalStatusBadge(loc.goal.status);
                      const attPct = loc.goal.is_mtd_or_full_month
                        ? loc.goal.attainment_pct
                        : loc.goal.period_attainment_pct;
                      return (
                        <div
                          key={loc.key}
                          className="rounded-xl border border-slate-100 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/40 p-2.5 space-y-1.5"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <button
                              type="button"
                              onClick={() => toggleLocalKey(loc.key)}
                              className="text-left text-[13px] font-bold text-slate-900 dark:text-white hover:text-indigo-600 truncate cursor-pointer"
                              title="Clique para filtrar a dashboard por esta loja"
                            >
                              {idx + 1}. {loc.local_estoque}
                            </button>
                            <span className="text-[13px] font-bold text-slate-900 dark:text-white shrink-0">
                              {sortBy === 'quantity'
                                ? `${fmtInt(loc.qtd_liquida ?? loc.qtd_vendida)} ex.`
                                : fmtCompactBRL(loc.venda_liquida_real)}
                            </span>
                          </div>
                          <div className="flex items-center justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
                            <span>
                              {sortBy === 'quantity' ? `${fmtCompactBRL(loc.venda_liquida_real)} · ` : ''}
                              Hoje: <strong className={loc.no_sales_today ? 'text-rose-600' : 'text-emerald-600'}>{fmtCompactBRL(loc.today_venda_liquida_real)}</strong> · PA {fmtDec(loc.pa, 1)}
                            </span>
                            <div className="flex items-center gap-1.5">
                              {loc.goal.goal_monthly > 0 && (
                                <span className={`px-1.5 py-0.5 rounded text-xs font-bold border ${bdg.cls}`}>
                                  {fmtPct(attPct, 0)}
                                </span>
                              )}
                              <button
                                type="button"
                                onClick={() => handleOpenWhatsApp(loc)}
                                className="p-1 rounded-lg bg-emerald-100 dark:bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-200 cursor-pointer"
                                title="Cobrar no WhatsApp"
                              >
                                <MessageCircle className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </div>
                        </div>
                      );
                    })}
                    {data.by_local.length === 0 && (
                      <p className="text-sm text-slate-500 text-center py-6">Sem vendas no período.</p>
                    )}
                  </div>
                </div>

                {/* Top Assuntos / Gêneros (TABELA_GENERO) */}
                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm flex flex-col">
                  <div className="flex items-center justify-between gap-2 mb-3">
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                      <Tag className="w-4 h-4 text-teal-600" />
                      Top Assuntos (Gênero)
                    </h3>
                    <button
                      type="button"
                      onClick={() => setActiveTab('genres')}
                      className="text-xs font-semibold text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer"
                    >
                      Ver todos ({(data.by_genre || []).length})
                    </button>
                  </div>
                  <div className="space-y-2.5 flex-1">
                    {(data.by_genre || []).slice(0, 6).map((gen, idx) => {
                      const barPct = sortBy === 'quantity' ? (gen.share_qtd_pct ?? gen.share_pct) : gen.share_pct;
                      return (
                        <button
                          key={gen.genero}
                          type="button"
                          onClick={() =>
                            setSelectedGenero((cur) => (cur === gen.genero ? '' : gen.genero))
                          }
                          className="w-full text-left rounded-xl border border-slate-100 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/40 hover:border-teal-300 p-2.5 space-y-1.5 transition-colors cursor-pointer"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[13px] font-bold text-slate-900 dark:text-white truncate">
                              {idx + 1}. {gen.genero}
                            </span>
                            <span className="text-[13px] font-bold text-slate-900 dark:text-white shrink-0">
                              {sortBy === 'quantity'
                                ? `${fmtInt(gen.qtd_liquida)} ex.`
                                : fmtCompactBRL(gen.venda_liquida_real)}
                            </span>
                          </div>
                          <div className="h-1.5 rounded-full bg-slate-200 dark:bg-slate-700 overflow-hidden">
                            <div
                              className="h-full rounded-full bg-teal-500"
                              style={{ width: `${Math.min(100, Math.max(2, barPct))}%` }}
                            />
                          </div>
                          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
                            <span>
                              {sortBy === 'quantity'
                                ? `${fmtCompactBRL(gen.venda_liquida_real)} · Share Qtd ${fmtPct(barPct, 1)}`
                                : `${fmtInt(gen.qtd_liquida)} ex. · Share ${fmtPct(gen.share_pct, 1)}`}
                            </span>
                            <span>
                              Margem {fmtPct(gen.margem_estimada_pct, 1)}
                            </span>
                          </div>
                        </button>
                      );
                    })}
                    {(data.by_genre || []).length === 0 && (
                      <p className="text-sm text-slate-500 text-center py-6">Sem vendas no período.</p>
                    )}
                  </div>
                </div>

                {/* Top Editoras */}
                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm flex flex-col">
                  <div className="flex items-center justify-between gap-2 mb-3">
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                      <BookOpen className="w-4 h-4 text-violet-600" />
                      Top Editoras
                    </h3>
                    <button
                      type="button"
                      onClick={() => setActiveTab('publishers')}
                      className="text-xs font-semibold text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer"
                    >
                      Ver todas ({data.by_publisher.length})
                    </button>
                  </div>
                  <div className="space-y-2.5 flex-1">
                    {data.by_publisher.slice(0, 6).map((pub, idx) => (
                      <button
                        key={pub.editora}
                        type="button"
                        onClick={() =>
                          setSelectedEditora((cur) => (cur === pub.editora ? '' : pub.editora))
                        }
                        className="w-full text-left rounded-xl border border-slate-100 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/40 hover:border-violet-300 p-2.5 space-y-1.5 transition-colors cursor-pointer"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[13px] font-bold text-slate-900 dark:text-white truncate">
                            {idx + 1}. {pub.editora}
                          </span>
                          <span className="text-[13px] font-bold text-slate-900 dark:text-white shrink-0">
                            {sortBy === 'quantity'
                              ? `${fmtInt(pub.qtd_liquida)} ex.`
                              : fmtCompactBRL(pub.venda_liquida_real)}
                          </span>
                        </div>
                        <div className="h-1.5 rounded-full bg-slate-200 dark:bg-slate-700 overflow-hidden">
                          <div
                            className="h-full rounded-full bg-violet-500"
                            style={{
                              width: `${Math.min(100, Math.max(2, sortBy === 'quantity' ? (pub.share_qtd_pct ?? pub.share_pct) : pub.share_pct))}%`,
                            }}
                          />
                        </div>
                        <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
                          <span>
                            {sortBy === 'quantity'
                              ? `${fmtCompactBRL(pub.venda_liquida_real)} · Share Qtd ${fmtPct(pub.share_qtd_pct ?? pub.share_pct, 1)}`
                              : `${fmtInt(pub.qtd_liquida)} ex. · Share ${fmtPct(pub.share_pct, 1)}`}
                          </span>
                          <span>
                            Margem {fmtPct(pub.margem_estimada_pct, 1)}
                          </span>
                        </div>
                      </button>
                    ))}
                    {data.by_publisher.length === 0 && (
                      <p className="text-sm text-slate-500 text-center py-6">Sem vendas no período.</p>
                    )}
                  </div>
                </div>

                {/* Top Itens / Best-Sellers */}
                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm flex flex-col">
                  <div className="flex items-center justify-between gap-2 mb-3">
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                      <Flame className="w-4 h-4 text-orange-500" />
                      Top Best-Sellers
                    </h3>
                    <button
                      type="button"
                      onClick={() => setActiveTab('items')}
                      className="text-xs font-semibold text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer"
                    >
                      Ver todos ({data.by_item.length})
                    </button>
                  </div>
                  <div className="space-y-2.5 flex-1">
                    {data.by_item.slice(0, 6).map((it, idx) => {
                      const rup = getRuptureBadge(it.ruptura_status);
                      return (
                        <button
                          key={it.cod_item}
                          type="button"
                          onClick={() => {
                            const term = it.isbn || String(it.cod_item);
                            setItemQuery((cur) => (cur === term ? '' : term));
                            setItemQueryDraft(term);
                          }}
                          className="w-full text-left rounded-xl border border-slate-100 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/40 hover:border-indigo-300 p-2.5 space-y-1 transition-colors cursor-pointer"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <span className="text-[13px] font-bold text-slate-900 dark:text-white line-clamp-1">
                              {idx + 1}. {it.titulo}
                            </span>
                            <span className="text-[13px] font-bold text-slate-900 dark:text-white shrink-0">
                              {sortBy === 'quantity'
                                ? `${fmtInt(it.qtd_liquida)} ex.`
                                : fmtCompactBRL(it.venda_liquida_real)}
                            </span>
                          </div>
                          <div className="flex items-center justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
                            <span className="truncate">
                              {it.editora} · <strong>{sortBy === 'quantity' ? fmtCompactBRL(it.venda_liquida_real) : `${fmtInt(it.qtd_liquida)} ex.`}</strong>
                            </span>
                            <span className={`px-1.5 py-0.5 rounded border text-xs font-bold shrink-0 ${rup.cls}`}>
                              Est: {fmtInt(it.estoque_atual)}
                            </span>
                          </div>
                        </button>
                      );
                    })}
                    {data.by_item.length === 0 && (
                      <p className="text-sm text-slate-500 text-center py-6">Sem vendas no período.</p>
                    )}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* ════════════════════════════════════════════════════════════════
              ABA 2: RANKING POR LOCAL DE ESTOQUE (PAINEL DE COBRANÇA)
          ════════════════════════════════════════════════════════════════ */}
          {activeTab === 'locals' && (
            <div className="space-y-3">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <p className="text-[13px] text-slate-600 dark:text-slate-300">
                  Toque em uma loja para cruzar os filtros ou use <strong>Cobrar no WhatsApp</strong> para enviar o resumo pronto ao gerente.
                </p>
                <div className="flex items-center gap-2">
                  <label className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                    Ordenar:
                  </label>
                  <select
                    value={localSort}
                    onChange={(e) => setLocalSort(e.target.value as LocalSortKey)}
                    className="px-3 py-1.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-semibold text-slate-800 dark:text-slate-100"
                  >
                    <option value="sales_desc">Maior Faturamento (R$)</option>
                    <option value="qty_desc">Maior Quantidade (Exemplares)</option>
                    <option value="goal_asc">% Meta (Mais atrasadas primeiro)</option>
                    <option value="goal_desc">% Meta (Líderes primeiro)</option>
                    <option value="today_desc">Maior Venda Hoje</option>
                    <option value="discount_desc">Maior Desconto Médio</option>
                    <option value="margin_desc">Maior Margem Estimada</option>
                  </select>
                </div>
              </div>

              {/* Visão Mobile/Tablet: Cards Ricos Empilhados */}
              <div className="grid grid-cols-1 md:grid-cols-2 lg:hidden gap-3">
                {sortedLocals.map((loc, idx) => {
                  const bdg = getGoalStatusBadge(loc.goal.status);
                  const attPct = loc.goal.is_mtd_or_full_month
                    ? loc.goal.attainment_pct
                    : loc.goal.period_attainment_pct;
                  const targetGoal = loc.goal.is_mtd_or_full_month
                    ? loc.goal.goal_monthly
                    : loc.goal.goal_period_target;
                  const isFiltered = selectedLocalKeys.includes(loc.key);

                  return (
                    <div
                      key={loc.key}
                      className={`rounded-2xl border bg-white dark:bg-slate-900 p-4 shadow-sm space-y-3 ${
                        isFiltered
                          ? 'border-indigo-500 ring-2 ring-indigo-500/20'
                          : 'border-slate-200 dark:border-slate-800'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="text-xs font-bold text-slate-400">#{idx + 1}</span>
                            <h4 className="text-sm font-bold text-slate-900 dark:text-white truncate">
                              {loc.local_estoque}
                            </h4>
                          </div>
                          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                            {loc.filial_nome}
                            {loc.responsible_name ? ` · Gerente: ${loc.responsible_name}` : ''}
                          </p>
                        </div>
                        <div className="flex flex-col items-end gap-1 shrink-0">
                          <span className={`px-2 py-0.5 rounded-full text-xs font-bold border ${bdg.cls}`}>
                            {bdg.label}
                          </span>
                          {loc.no_sales_today && (
                            <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-rose-100 text-rose-700 dark:bg-rose-500/20 dark:text-rose-300">
                              Sem venda hoje
                            </span>
                          )}
                        </div>
                      </div>

                      {/* Faturamento + Hoje */}
                      <div className="flex items-baseline justify-between gap-2">
                        <div>
                          <p className="text-lg font-bold text-slate-900 dark:text-white">
                            {fmtBRL(loc.venda_liquida_real)}
                          </p>
                          <div className="flex items-center gap-2 mt-0.5">
                            <span className="text-xs text-slate-500">
                              Share {fmtPct(loc.share_pct, 1)}
                            </span>
                            <DeltaPill value={loc.delta_prev_pct} />
                          </div>
                        </div>
                        <div className="text-right">
                          <p className="text-xs text-slate-500">Hoje</p>
                          <p
                            className={`text-sm font-bold ${
                              loc.no_sales_today
                                ? 'text-rose-600 dark:text-rose-400'
                                : 'text-emerald-600 dark:text-emerald-400'
                            }`}
                          >
                            {fmtBRL(loc.today_venda_liquida_real)}
                          </p>
                          <p className="text-xs text-slate-400">
                            {fmtInt(loc.today_qtd_cupons)} cupons
                            {loc.ultima_venda_em ? ` · ${fmtTimeShort(loc.ultima_venda_em)}` : ''}
                          </p>
                        </div>
                      </div>

                      {/* Barra de Meta da Loja */}
                      {loc.goal.goal_monthly > 0 && (
                        <div className="space-y-1.5">
                          <div className="flex items-center justify-between text-xs">
                            <span className="text-slate-600 dark:text-slate-300 font-semibold">
                              Meta: {fmtBRL(targetGoal)}
                            </span>
                            <span className="font-bold text-slate-900 dark:text-white">
                              {fmtPct(attPct, 1)}
                            </span>
                          </div>
                          <div className="relative h-2.5 rounded-full bg-slate-100 dark:bg-slate-800">
                            <div
                              className={`h-full rounded-full ${bdg.barCls}`}
                              style={{ width: `${Math.min(100, Math.max(0, attPct ?? 0))}%` }}
                            />
                            {loc.goal.is_mtd_or_full_month && (
                              <div
                                className="absolute top-[-2px] bottom-[-2px] w-0.5 bg-slate-900 dark:bg-white"
                                style={{ left: `${Math.min(99, Math.max(1, loc.goal.ideal_pacing_pct))}%` }}
                              />
                            )}
                          </div>
                          {loc.goal.remaining_amount > 0 && loc.goal.required_daily_avg > 0 && (
                            <p className="text-xs text-slate-500 dark:text-slate-400">
                              Precisa de <strong className="text-slate-800 dark:text-slate-200">{fmtBRL(loc.goal.required_daily_avg)}/dia</strong> para fechar a meta.
                            </p>
                          )}
                        </div>
                      )}

                      {/* 4 métricas do varejo livreiro */}
                      <div className="grid grid-cols-2 gap-2 pt-1">
                        <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 px-2.5 py-2">
                          <span className="text-xs text-slate-500 block">Ticket Médio</span>
                          <span className="text-[13px] font-bold text-slate-900 dark:text-white">
                            {fmtBRL(loc.ticket_medio)}
                          </span>
                        </div>
                        <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 px-2.5 py-2">
                          <span className="text-xs text-slate-500 block">PA / Exemplares</span>
                          <span className="text-[13px] font-bold text-slate-900 dark:text-white">
                            {fmtDec(loc.pa, 2)} · {fmtInt(loc.qtd_vendida)} ex.
                          </span>
                        </div>
                        <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 px-2.5 py-2">
                          <span className="text-xs text-slate-500 block">Desconto / Devol.</span>
                          <span className="text-[13px] font-bold text-slate-900 dark:text-white">
                            {fmtPct(loc.desconto_pct, 1)} · {fmtCompactBRL(loc.valor_devolvido)}
                          </span>
                        </div>
                        <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 px-2.5 py-2">
                          <span className="text-xs text-slate-500 block">Margem Est.</span>
                          <span className="text-[13px] font-bold text-emerald-700 dark:text-emerald-400">
                            {fmtPct(loc.margem_estimada_pct, 1)}
                          </span>
                        </div>
                      </div>

                      {/* Ações do card mobile */}
                      <div className="flex items-center gap-2 pt-1">
                        <button
                          type="button"
                          onClick={() => handleOpenWhatsApp(loc)}
                          className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-[13px] font-semibold cursor-pointer"
                        >
                          <MessageCircle className="w-4 h-4" />
                          Cobrar WhatsApp
                        </button>
                        <button
                          type="button"
                          onClick={() => handleCopyCharge(loc)}
                          className="p-2 rounded-xl border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
                          title="Copiar mensagem de resumo"
                        >
                          <Copy className="w-4 h-4" />
                        </button>
                        <button
                          type="button"
                          onClick={() => toggleLocalKey(loc.key)}
                          className={`px-3 py-2 rounded-xl border text-[13px] font-semibold cursor-pointer ${
                            isFiltered
                              ? 'border-indigo-600 bg-indigo-600 text-white'
                              : 'border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800'
                          }`}
                        >
                          {isFiltered ? 'Filtrada' : 'Filtrar'}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Visão Desktop: Tabela Completa */}
              <div className="hidden lg:block overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-800/60 text-xs font-bold text-slate-600 dark:text-slate-300 uppercase">
                      <th className="py-3 px-3.5">Local de Estoque / Loja</th>
                      <th className="py-3 px-3 text-right">Venda Líquida</th>
                      <th className="py-3 px-3 text-right">Hoje</th>
                      <th className="py-3 px-3 min-w-[180px]">Meta &amp; Ritmo</th>
                      <th className="py-3 px-3 text-right">Cupons</th>
                      <th className="py-3 px-3 text-right">Ticket</th>
                      <th className="py-3 px-3 text-right">PA</th>
                      <th className="py-3 px-3 text-right">Desc. %</th>
                      <th className="py-3 px-3 text-right">Margem</th>
                      <th className="py-3 px-3.5 text-right">Cobrança</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                    {sortedLocals.map((loc, idx) => {
                      const bdg = getGoalStatusBadge(loc.goal.status);
                      const attPct = loc.goal.is_mtd_or_full_month
                        ? loc.goal.attainment_pct
                        : loc.goal.period_attainment_pct;
                      const isFiltered = selectedLocalKeys.includes(loc.key);

                      return (
                        <tr
                          key={loc.key}
                          className={`hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors ${
                            isFiltered ? 'bg-indigo-50/60 dark:bg-indigo-500/10' : ''
                          }`}
                        >
                          <td className="py-3 px-3.5">
                            <button
                              type="button"
                              onClick={() => toggleLocalKey(loc.key)}
                              className="text-left group cursor-pointer"
                            >
                              <p className="font-bold text-slate-900 dark:text-white group-hover:text-indigo-600 flex items-center gap-1.5">
                                <span className="text-xs text-slate-400 font-mono">#{idx + 1}</span>
                                {loc.local_estoque}
                              </p>
                              <p className="text-xs text-slate-500 dark:text-slate-400">
                                {loc.filial_nome}
                                {loc.responsible_name ? ` · ${loc.responsible_name}` : ''}
                              </p>
                            </button>
                          </td>

                          <td className="py-3 px-3 text-right font-mono">
                            <p className="font-bold text-slate-900 dark:text-white">
                              {fmtBRL(loc.venda_liquida_real)}
                            </p>
                            <div className="flex items-center justify-end gap-1.5 mt-0.5">
                              <span className="text-xs text-slate-500">{fmtPct(loc.share_pct, 1)}</span>
                              <DeltaPill value={loc.delta_prev_pct} />
                            </div>
                          </td>

                          <td className="py-3 px-3 text-right font-mono">
                            {loc.no_sales_today ? (
                              <span className="inline-flex px-2 py-0.5 rounded-full text-xs font-bold bg-rose-100 text-rose-700 dark:bg-rose-500/20 dark:text-rose-300">
                                Zerada
                              </span>
                            ) : (
                              <>
                                <p className="font-bold text-emerald-700 dark:text-emerald-400">
                                  {fmtBRL(loc.today_venda_liquida_real)}
                                </p>
                                <p className="text-xs text-slate-400">
                                  {fmtInt(loc.today_qtd_cupons)} cup · {fmtTimeShort(loc.ultima_venda_em)}
                                </p>
                              </>
                            )}
                          </td>

                          <td className="py-3 px-3">
                            {loc.goal.goal_monthly > 0 ? (
                              <div className="space-y-1">
                                <div className="flex items-center justify-between text-xs">
                                  <span className={`px-1.5 py-0.5 rounded font-bold border ${bdg.cls}`}>
                                    {fmtPct(attPct, 1)}
                                  </span>
                                  <span className="text-slate-500 font-mono">
                                    {fmtCompactBRL(loc.goal.goal_monthly)}
                                  </span>
                                </div>
                                <div className="relative h-2 rounded-full bg-slate-100 dark:bg-slate-800">
                                  <div
                                    className={`h-full rounded-full ${bdg.barCls}`}
                                    style={{ width: `${Math.min(100, Math.max(0, attPct ?? 0))}%` }}
                                  />
                                  {loc.goal.is_mtd_or_full_month && (
                                    <div
                                      className="absolute top-[-2px] bottom-[-2px] w-0.5 bg-slate-900 dark:bg-white"
                                      style={{ left: `${Math.min(99, Math.max(1, loc.goal.ideal_pacing_pct))}%` }}
                                    />
                                  )}
                                </div>
                                {loc.goal.remaining_amount > 0 && loc.goal.required_daily_avg > 0 && (
                                  <p className="text-xs text-slate-500">
                                    Falta {fmtCompactBRL(loc.goal.required_daily_avg)}/dia
                                  </p>
                                )}
                              </div>
                            ) : (
                              <span className="text-xs text-slate-400">Sem meta</span>
                            )}
                          </td>

                          <td className="py-3 px-3 text-right font-mono text-slate-700 dark:text-slate-200">
                            <p className="font-semibold">{fmtInt(loc.qtd_cupons)}</p>
                            <p className="text-xs text-slate-400">{fmtInt(loc.qtd_vendida)} ex.</p>
                          </td>

                          <td className="py-3 px-3 text-right font-mono font-semibold text-slate-800 dark:text-slate-100">
                            {fmtBRL(loc.ticket_medio)}
                          </td>

                          <td className="py-3 px-3 text-right font-mono font-semibold text-slate-800 dark:text-slate-100">
                            {fmtDec(loc.pa, 2)}
                          </td>

                          <td className="py-3 px-3 text-right font-mono">
                            <span
                              className={`font-semibold ${
                                data.kpis.desconto_pct > 0 &&
                                loc.desconto_pct - data.kpis.desconto_pct >= 3
                                  ? 'text-rose-600 dark:text-rose-400'
                                  : 'text-slate-700 dark:text-slate-200'
                              }`}
                            >
                              {fmtPct(loc.desconto_pct, 1)}
                            </span>
                          </td>

                          <td className="py-3 px-3 text-right font-mono font-semibold text-emerald-700 dark:text-emerald-400">
                            {fmtPct(loc.margem_estimada_pct, 1)}
                          </td>

                          <td className="py-3 px-3.5 text-right">
                            <div className="inline-flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => handleOpenWhatsApp(loc)}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
                                title="Abrir cobrança no WhatsApp"
                              >
                                <MessageCircle className="w-3.5 h-3.5" />
                                Cobrar
                              </button>
                              <button
                                type="button"
                                onClick={() => handleCopyCharge(loc)}
                                className="p-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-slate-500 hover:text-slate-900 dark:hover:text-white cursor-pointer"
                                title="Copiar resumo"
                              >
                                <Copy className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                    {sortedLocals.length === 0 && (
                      <tr>
                        <td colSpan={10} className="py-10 text-center text-sm text-slate-500">
                          Nenhum local de estoque com movimentação no período.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* ════════════════════════════════════════════════════════════════
              ABA 2B: RANKING POR ASSUNTO / GÊNERO (TABELA_GENERO)
          ════════════════════════════════════════════════════════════════ */}
          {activeTab === 'genres' && (
            <div className="space-y-3">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
                <p className="text-[13px] text-slate-600 dark:text-slate-300">
                  Toque em qualquer assunto/gênero para filtrar toda a dashboard e ver o desempenho dele por loja, editora e título.
                </p>
                <div className="relative w-full sm:w-72">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={genreSearch}
                    onChange={(e) => setGenreSearch(e.target.value)}
                    placeholder="Filtrar assunto / gênero..."
                    className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] text-slate-900 dark:text-white"
                  />
                </div>
              </div>

              <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-800/60 text-xs font-bold text-slate-600 dark:text-slate-300 uppercase">
                      <th className="py-3 px-3.5">Assunto / Gênero</th>
                      <th className="py-3 px-3 text-right">
                        {sortBy === 'quantity' ? 'Exemplares ★' : 'Exemplares'}
                      </th>
                      <th className="py-3 px-3 text-right">
                        {sortBy === 'value' ? 'Venda Líquida ★' : 'Venda Líquida'}
                      </th>
                      <th className="py-3 px-3 min-w-[140px]">
                        Participação ({sortBy === 'quantity' ? 'Qtd' : 'R$'})
                      </th>
                      <th className="py-3 px-3 text-right">SKUs</th>
                      <th className="py-3 px-3 text-right">Preço Médio</th>
                      <th className="py-3 px-3 text-right">Desc. %</th>
                      <th className="py-3 px-3.5 text-right">Margem Est.</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                    {filteredGenres.map((gen, idx) => {
                      const isSelected = selectedGenero === gen.genero;
                      const shareActive =
                        sortBy === 'quantity' ? (gen.share_qtd_pct ?? gen.share_pct) : gen.share_pct;
                      return (
                        <tr
                          key={gen.genero}
                          onClick={() =>
                            setSelectedGenero((cur) => (cur === gen.genero ? '' : gen.genero))
                          }
                          className={`hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors cursor-pointer ${
                            isSelected ? 'bg-teal-50/70 dark:bg-teal-500/15' : ''
                          }`}
                        >
                          <td className="py-3 px-3.5 font-bold text-slate-900 dark:text-white">
                            <span className="text-xs text-slate-400 font-mono mr-2">#{idx + 1}</span>
                            {gen.genero}
                          </td>
                          <td
                            className={`py-3 px-3 text-right font-mono ${
                              sortBy === 'quantity'
                                ? 'font-bold text-indigo-700 dark:text-indigo-300'
                                : 'font-semibold text-slate-800 dark:text-slate-200'
                            }`}
                          >
                            {fmtInt(gen.qtd_liquida)}
                          </td>
                          <td
                            className={`py-3 px-3 text-right font-mono ${
                              sortBy === 'value'
                                ? 'font-bold text-indigo-700 dark:text-indigo-300'
                                : 'font-bold text-slate-900 dark:text-white'
                            }`}
                          >
                            {fmtBRL(gen.venda_liquida_real)}
                          </td>
                          <td className="py-3 px-3">
                            <div className="flex items-center gap-2">
                              <div className="flex-1 h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                                <div
                                  className="h-full rounded-full bg-teal-500"
                                  style={{ width: `${Math.min(100, Math.max(2, shareActive))}%` }}
                                />
                              </div>
                              <span className="text-xs font-mono font-semibold text-slate-600 dark:text-slate-300 w-11 text-right">
                                {fmtPct(shareActive, 1)}
                              </span>
                            </div>
                          </td>
                          <td className="py-3 px-3 text-right font-mono text-slate-600 dark:text-slate-400">
                            {fmtInt(gen.qtd_skus)}
                          </td>
                          <td className="py-3 px-3 text-right font-mono text-slate-700 dark:text-slate-200">
                            {fmtBRL(gen.preco_medio)}
                          </td>
                          <td className="py-3 px-3 text-right font-mono text-slate-700 dark:text-slate-200">
                            {fmtPct(gen.desconto_pct, 1)}
                          </td>
                          <td className="py-3 px-3.5 text-right font-mono font-semibold text-emerald-700 dark:text-emerald-400">
                            {fmtPct(gen.margem_estimada_pct, 1)}
                          </td>
                        </tr>
                      );
                    })}
                    {filteredGenres.length === 0 && (
                      <tr>
                        <td colSpan={8} className="py-10 text-center text-sm text-slate-500">
                          Nenhum assunto/gênero encontrado.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* ════════════════════════════════════════════════════════════════
              ABA 3: RANKING POR EDITORAS
          ════════════════════════════════════════════════════════════════ */}
          {activeTab === 'publishers' && (
            <div className="space-y-3">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <p className="text-[13px] text-slate-600 dark:text-slate-300">
                  Toque em qualquer editora para filtrar toda a dashboard (ver lojas e títulos daquela editora).
                </p>
                <div className="relative w-full sm:w-72">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={pubSearch}
                    onChange={(e) => setPubSearch(e.target.value)}
                    placeholder="Filtrar editora na lista..."
                    className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] text-slate-900 dark:text-white"
                  />
                </div>
              </div>

              <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-800/60 text-xs font-bold text-slate-600 dark:text-slate-300 uppercase">
                      <th className="py-3 px-3.5">Editora</th>
                      <th className="py-3 px-3 text-right">
                        {sortBy === 'value' ? 'Venda Líquida ★' : 'Venda Líquida'}
                      </th>
                      <th className="py-3 px-3 min-w-[130px]">
                        Participação ({sortBy === 'quantity' ? 'Qtd' : 'R$'})
                      </th>
                      <th className="py-3 px-3 text-right">
                        {sortBy === 'quantity' ? 'Exemplares ★' : 'Exemplares'}
                      </th>
                      <th className="py-3 px-3 text-right">SKUs</th>
                      <th className="py-3 px-3 text-right">Preço Médio</th>
                      <th className="py-3 px-3 text-right">Desc. %</th>
                      <th className="py-3 px-3.5 text-right">Margem Est.</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                    {filteredPublishers.map((pub, idx) => {
                      const isSelected = selectedEditora === pub.editora;
                      return (
                        <tr
                          key={pub.editora}
                          onClick={() =>
                            setSelectedEditora((cur) => (cur === pub.editora ? '' : pub.editora))
                          }
                          className={`hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors cursor-pointer ${
                            isSelected ? 'bg-violet-50/70 dark:bg-violet-500/15' : ''
                          }`}
                        >
                          <td className="py-3 px-3.5 font-bold text-slate-900 dark:text-white">
                            <span className="text-xs text-slate-400 font-mono mr-2">#{idx + 1}</span>
                            {pub.editora}
                          </td>
                          <td className="py-3 px-3 text-right font-mono font-bold text-slate-900 dark:text-white">
                            {fmtBRL(pub.venda_liquida_real)}
                          </td>
                          <td className="py-3 px-3">
                            <div className="flex items-center gap-2">
                              <div className="flex-1 h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                                <div
                                  className="h-full rounded-full bg-violet-500"
                                  style={{
                                    width: `${Math.min(100, Math.max(2, sortBy === 'quantity' ? (pub.share_qtd_pct ?? pub.share_pct) : pub.share_pct))}%`,
                                  }}
                                />
                              </div>
                              <span className="text-xs font-mono font-semibold text-slate-600 dark:text-slate-300 w-11 text-right">
                                {fmtPct(sortBy === 'quantity' ? (pub.share_qtd_pct ?? pub.share_pct) : pub.share_pct, 1)}
                              </span>
                            </div>
                          </td>
                          <td className="py-3 px-3 text-right font-mono font-semibold text-slate-800 dark:text-slate-200">
                            {fmtInt(pub.qtd_liquida)}
                          </td>
                          <td className="py-3 px-3 text-right font-mono text-slate-600 dark:text-slate-400">
                            {fmtInt(pub.qtd_skus)}
                          </td>
                          <td className="py-3 px-3 text-right font-mono text-slate-700 dark:text-slate-200">
                            {fmtBRL(pub.preco_medio)}
                          </td>
                          <td className="py-3 px-3 text-right font-mono text-slate-700 dark:text-slate-200">
                            {fmtPct(pub.desconto_pct, 1)}
                          </td>
                          <td className="py-3 px-3.5 text-right font-mono font-semibold text-emerald-700 dark:text-emerald-400">
                            {fmtPct(pub.margem_estimada_pct, 1)}
                          </td>
                        </tr>
                      );
                    })}
                    {filteredPublishers.length === 0 && (
                      <tr>
                        <td colSpan={8} className="py-10 text-center text-sm text-slate-500">
                          Nenhuma editora encontrada.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* ════════════════════════════════════════════════════════════════
              ABA 4: RANKING POR ITEM / BEST-SELLERS & ALERTA DE RUPTURA
          ════════════════════════════════════════════════════════════════ */}
          {activeTab === 'items' && (
            <div className="space-y-3">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
                <div className="flex items-center gap-2 flex-wrap">
                  <button
                    type="button"
                    onClick={() => setOnlyRuptureItems((v) => !v)}
                    className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border text-[13px] font-semibold transition-colors cursor-pointer ${
                      onlyRuptureItems
                        ? 'bg-rose-600 text-white border-rose-600'
                        : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 border-slate-300 dark:border-slate-700 hover:border-rose-400'
                    }`}
                  >
                    <AlertTriangle className="w-4 h-4" />
                    Somente Ruptura / Crítico ({ruptureCount})
                  </button>
                  <span className="text-xs text-slate-500 dark:text-slate-400">
                    Toque em um livro para ver vendas dele em cada loja.
                  </span>
                </div>

                <div className="relative w-full sm:w-72">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={itemSearchLocal}
                    onChange={(e) => setItemSearchLocal(e.target.value)}
                    placeholder="Buscar título, ISBN ou editora..."
                    className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] text-slate-900 dark:text-white"
                  />
                </div>
              </div>

              <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-800/60 text-xs font-bold text-slate-600 dark:text-slate-300 uppercase">
                      <th className="py-3 px-3.5">Título / ISBN</th>
                      <th className="py-3 px-3">Editora / Assunto</th>
                      <th className="py-3 px-3 text-right">
                        {sortBy === 'quantity' ? 'Qtd ★' : 'Qtd'}
                      </th>
                      <th className="py-3 px-3 text-right">
                        {sortBy === 'value' ? 'Venda Líquida ★' : 'Venda Líquida'}
                      </th>
                      <th className="py-3 px-3 text-right">Preço Méd.</th>
                      <th className="py-3 px-3 text-right">Desc. %</th>
                      <th className="py-3 px-3 text-right">Margem</th>
                      <th className="py-3 px-3.5 text-right">Estoque / Ruptura</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                    {filteredItems.map((it, idx) => {
                      const rup = getRuptureBadge(it.ruptura_status);
                      const term = it.isbn || String(it.cod_item);
                      const isSel = itemQuery === term;
                      return (
                        <tr
                          key={it.cod_item}
                          onClick={() => {
                            const next = isSel ? '' : term;
                            setItemQuery(next);
                            setItemQueryDraft(next);
                          }}
                          className={`hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors cursor-pointer ${
                            isSel ? 'bg-indigo-50/60 dark:bg-indigo-500/15' : ''
                          }`}
                        >
                          <td className="py-3 px-3.5 max-w-[300px]">
                            <p className="font-bold text-slate-900 dark:text-white line-clamp-1">
                              <span className="text-xs text-slate-400 font-mono mr-1.5">#{idx + 1}</span>
                              {it.titulo}
                            </p>
                            <p className="text-xs font-mono text-slate-500 dark:text-slate-400">
                              {it.isbn || `Cód. ${it.cod_item}`} · {it.qtd_locais}{' '}
                              {it.qtd_locais === 1 ? 'loja' : 'lojas'}
                            </p>
                          </td>
                          <td className="py-3 px-3 max-w-[180px]">
                            <p className="text-slate-800 dark:text-slate-200 truncate">{it.editora}</p>
                            {it.genero && (
                              <p className="text-xs text-teal-700 dark:text-teal-400 truncate">
                                {it.genero}
                              </p>
                            )}
                          </td>
                          <td
                            className={`py-3 px-3 text-right font-mono font-bold ${
                              sortBy === 'quantity'
                                ? 'text-indigo-700 dark:text-indigo-300'
                                : 'text-slate-900 dark:text-white'
                            }`}
                          >
                            {fmtInt(it.qtd_liquida)}
                          </td>
                          <td
                            className={`py-3 px-3 text-right font-mono font-bold ${
                              sortBy === 'value'
                                ? 'text-indigo-700 dark:text-indigo-300'
                                : 'text-slate-900 dark:text-white'
                            }`}
                          >
                            {fmtBRL(it.venda_liquida_real)}
                          </td>
                          <td className="py-3 px-3 text-right font-mono text-slate-700 dark:text-slate-200">
                            {fmtBRL(it.preco_medio)}
                          </td>
                          <td className="py-3 px-3 text-right font-mono text-slate-700 dark:text-slate-200">
                            {fmtPct(it.desconto_pct, 1)}
                          </td>
                          <td className="py-3 px-3 text-right font-mono font-semibold text-emerald-700 dark:text-emerald-400">
                            {fmtPct(it.margem_estimada_pct, 1)}
                          </td>
                          <td className="py-3 px-3.5 text-right">
                            <div className="inline-flex flex-col items-end gap-0.5">
                              <span className={`px-2 py-0.5 rounded-md border text-xs font-bold ${rup.cls}`}>
                                {fmtInt(it.estoque_atual)} un · {rup.label}
                              </span>
                              {it.cobertura_dias !== null && (
                                <span className="text-xs text-slate-500 dark:text-slate-400 font-mono">
                                  ~{fmtDec(it.cobertura_dias, 0)}d cobertura
                                </span>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                    {filteredItems.length === 0 && (
                      <tr>
                        <td colSpan={8} className="py-10 text-center text-sm text-slate-500">
                          Nenhum item encontrado para o filtro atual.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* ════════════════════════════════════════════════════════════════
              ABA 5: ACERTOS DE CONSIGNAÇÃO (FORNECEDORES 'C' | CLIENTES 'V' | EXPOSIÇÃO 'E')
          ════════════════════════════════════════════════════════════════ */}
          {activeTab === 'consignment' && meta?.consignment_permissions?.any_enabled && (
            <ConsignmentDashboardTab
              permissions={meta.consignment_permissions}
              companyId={isMaster ? selectedCompanyId : null}
              todayIso={meta?.today || todayDefault}
              dashDateFrom={dateFrom}
              dashDateTo={dateTo}
              branchIds={selectedBranchIds}
              editoraFilter={selectedEditora}
              generoFilter={selectedGenero}
              itemQuery={itemQuery}
            />
          )}
        </>
      ) : null}

      {/* Modal de Configuração de Metas Mensais */}
      <GoalsModal
        open={goalsModalOpen}
        onClose={() => setGoalsModalOpen(false)}
        initialYearMonth={data?.period?.year_month || meta?.current_year_month || todayDefault.slice(0, 7)}
        companyId={isMaster ? selectedCompanyId : null}
        onSaved={() => fetchOverview(true)}
      />
    </div>
  );
}
