'use client';

import React, { useState, useEffect, useMemo, useCallback, useRef } from 'react';
import Link from 'next/link';
import {
  BarChart3,
  CalendarRange,
  Building2,
  Layers,
  Tag,
  Calendar,
  RefreshCw,
  FileSpreadsheet,
  Search,
  ChevronRight,
  ChevronDown,
  ChevronLeft,
  ChevronsLeft,
  ChevronsRight,
  Snowflake,
  TrendingUp,
  TrendingDown,
  ArrowUp,
  ArrowDown,
  ArrowUpDown,
  Download,
  Users,
  DollarSign,
  Hash,
  Award,
  CheckCircle2,
  AlertCircle,
  X,
  Database,
  Eye,
  EyeOff,
} from 'lucide-react';
import { toast } from 'sonner';
import { getToken, getUser } from '@/lib/auth';
import DbmPinnedNavBar from '@/components/DbmPinnedNavBar';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

interface SnapshotRecord {
  ym: string; // "2026-11"
  year: number;
  month: number;
  quarter: number;
  cod_cli: number;
  customer_id: number | null;
  linked_cronuz: boolean;
  company_name: string;
  group_name: string;
  has_explicit_group: boolean;
  segment: string;
  gross_value: number;
  returns_value: number;
  net_value: number;
  gross_qty: number;
  returns_qty: number;
  net_qty: number;
  nf_count: number;
  is_frozen: boolean;
}

interface ReportApiResponse {
  company_id: number;
  records: SnapshotRecord[];
  available_years: number[];
  available_months: string[];
  frozen_months_count: number;
  open_months: string[];
  freeze_cutoff: string;
  last_synced_at: string | null;
  bootstrapped?: boolean;
}

type GroupByMode = 'group' | 'company' | 'segment';
type PeriodMode = 'monthly' | 'quarterly' | 'yearly';
type MetricMode = 'value' | 'qty';
type MonthsWindowMode = '12' | '24' | 'ALL';

interface PivotChildRow {
  key: string;
  label: string;
  cod_cli: number;
  segment: string;
  linked_cronuz: boolean;
  values: Record<string, number>;
  total: number;
  gross_total: number;
  returns_total: number;
  share_pct: number;
  var_pct: number | null;
}

interface PivotRow {
  key: string;
  label: string;
  cod_cli: number | null;
  group_name: string | null;
  segment: string | null;
  linked_cronuz: boolean;
  childrenCount: number;
  children: PivotChildRow[];
  values: Record<string, number>;
  total: number;
  gross_total: number;
  returns_total: number;
  share_pct: number;
  var_pct: number | null;
}

function formatBRL(val: number): string {
  return val.toLocaleString('pt-BR', {
    style: 'currency',
    currency: 'BRL',
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function formatInt(val: number): string {
  return Math.round(val).toLocaleString('pt-BR');
}

function formatMetric(val: number, metric: MetricMode): string {
  return metric === 'value' ? formatBRL(val) : formatInt(val);
}

function formatSyncDate(iso: string | null): string {
  if (!iso) return 'Ainda não sincronizado';
  try {
    const d = new Date(iso);
    return d.toLocaleString('pt-BR', {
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

function getKpiPrefStorageKey(): string {
  if (typeof window === 'undefined') return 'cronuz_dbm_sales_show_kpis_default';
  try {
    const u = getUser();
    const uid = u?.id || u?.email || 'anon';
    const cid = u?.company_id || 'default';
    return `cronuz_dbm_sales_show_kpis_${cid}_${uid}`;
  } catch {
    return 'cronuz_dbm_sales_show_kpis_default';
  }
}

export default function DbmSalesReportPage() {
  const [companyId] = useState<number>(() => {
    const u = getUser();
    return u?.company_id || 1;
  });

  // Preferência salva por usuário logado para exibir/ocultar os cards de resumo
  const [showKpiCards, setShowKpiCards] = useState<boolean>(false);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    try {
      const saved = localStorage.getItem(getKpiPrefStorageKey());
      if (saved !== null) {
        setShowKpiCards(saved === 'true');
      }
    } catch {
      // ignora erro de storage
    }
  }, []);

  const handleToggleKpiCards = () => {
    setShowKpiCards((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(getKpiPrefStorageKey(), String(next));
      } catch {
        // ignora erro de storage
      }
      return next;
    });
  };

  // Dados brutos do snapshot PostgreSQL
  const [data, setData] = useState<ReportApiResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Estados de Sincronização e Exportação
  const [syncing, setSyncing] = useState<boolean>(false);
  const [syncMenuOpen, setSyncMenuOpen] = useState<boolean>(false);
  const [exporting, setExporting] = useState<boolean>(false);
  const [exportMenuOpen, setExportMenuOpen] = useState<boolean>(false);

  // Seletores Dinâmicos de 1 Clique (substituem as 12 abas do Access)
  const [groupBy, setGroupBy] = useState<GroupByMode>('group');
  const [period, setPeriod] = useState<PeriodMode>('yearly');
  const [metric, setMetric] = useState<MetricMode>('value');
  const [monthsWindow, setMonthsWindow] = useState<MonthsWindowMode>('12');
  const [yearFilter, setYearFilter] = useState<string>('ALL');

  // Pesquisa & Colunas Analíticas Opcionais
  const [searchTerm, setSearchTerm] = useState<string>('');
  const [showTotalCol, setShowTotalCol] = useState<boolean>(true);
  const [showShareCol, setShowShareCol] = useState<boolean>(true);
  const [showVarCol, setShowVarCol] = useState<boolean>(true);
  const [onlyActiveLatest, setOnlyActiveLatest] = useState<boolean>(false);

  // Ordenação, Drill-down e Navegação Excel por Teclado
  const [sortCol, setSortCol] = useState<string>('__FIRST_COL__');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  const [expandedKeys, setExpandedKeys] = useState<Record<string, boolean>>({});
  const [selectedIndex, setSelectedIndex] = useState<number>(0);

  const syncMenuRef = useRef<HTMLDivElement | null>(null);
  const exportMenuRef = useRef<HTMLDivElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  // Fecha dropdowns ao clicar fora
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (syncMenuRef.current && !syncMenuRef.current.contains(e.target as Node)) {
        setSyncMenuOpen(false);
      }
      if (exportMenuRef.current && !exportMenuRef.current.contains(e.target as Node)) {
        setExportMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // Carrega snapshots consolidados do PostgreSQL (sub-50ms)
  const loadReportData = useCallback(
    async (autoBootstrap = true) => {
      setLoading(true);
      setErrorMsg(null);
      try {
        const token = getToken();
        const url = `${API_URL}/dbm/reports/sales/data?company_id=${companyId}&auto_bootstrap=${autoBootstrap ? 'true' : 'false'}`;
        const res = await fetch(url, {
          headers: {
            Authorization: `Bearer ${token}`,
          },
        });
        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || `Erro HTTP ${res.status} ao carregar relatório.`);
        }
        const json: ReportApiResponse = await res.json();
        setData(json);
        if (json.bootstrapped) {
          toast.success('Histórico inicial sincronizado automaticamente do Horus SQL e congelado!');
        }
      } catch (err: any) {
        const msg = err?.message || 'Erro ao carregar dados do relatório.';
        setErrorMsg(msg);
        toast.error(msg);
      } finally {
        setLoading(false);
      }
    },
    [companyId]
  );

  useEffect(() => {
    loadReportData(true);
  }, [loadReportData]);

  // Reset sort/expanded ao trocar o agrupamento ou período
  useEffect(() => {
    setSortCol('__FIRST_COL__');
    setSortDir('desc');
    setExpandedKeys({});
    setSelectedIndex(0);
  }, [groupBy, period]);

  // Sincronização Somente-Leitura com o Horus SQL (Recent | Year | Full)
  const handleSyncHorus = async (mode: 'RECENT' | 'YEAR' | 'FULL', targetYear?: number) => {
    setSyncMenuOpen(false);
    setSyncing(true);
    try {
      const token = getToken();
      const res = await fetch(`${API_URL}/dbm/reports/sales/sync`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          company_id: companyId,
          mode,
          target_year: targetYear || null,
          start_year: 2021,
        }),
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(json.detail || `Falha HTTP ${res.status} na sincronização com o Horus.`);
      }
      toast.success(json.message || 'Vendas sincronizadas com sucesso!');
      await loadReportData(false);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao sincronizar vendas do Horus SQL.');
    } finally {
      setSyncing(false);
    }
  };

  // Exportação Excel (.xlsx) via Backend
  const handleExportExcel = async (exportMode: 'CURRENT' | 'FULL_PACK') => {
    setExportMenuOpen(false);
    setExporting(true);
    try {
      const token = getToken();
      const params = new URLSearchParams({
        company_id: String(companyId),
        export_mode: exportMode,
        group_by: groupBy,
        period,
        metric,
        year_filter: yearFilter,
      });
      if (searchTerm.trim()) {
        params.set('search', searchTerm.trim());
      }
      if (period === 'monthly' && monthsWindow !== 'ALL' && yearFilter === 'ALL') {
        params.set('months_window', monthsWindow);
      }

      const res = await fetch(`${API_URL}/dbm/reports/sales/export-excel?${params.toString()}`, {
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Erro HTTP ${res.status} ao gerar Excel.`);
      }
      const blob = await res.blob();
      const cd = res.headers.get('Content-Disposition') || '';
      const match = cd.match(/filename="?([^"]+)"?/i);
      const filename =
        match?.[1] ||
        (exportMode === 'FULL_PACK'
          ? 'DBM_Analise_Vendas_Pacote_Gerencial.xlsx'
          : `DBM_Vendas_${groupBy}_${period}_${metric}.xlsx`);

      const dlUrl = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = dlUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(dlUrl);
      toast.success(
        exportMode === 'FULL_PACK'
          ? 'Pacote Gerencial (6 abas) exportado em Excel!'
          : 'Planilha da visão atual exportada em Excel!'
      );
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao exportar Excel.');
    } finally {
      setExporting(false);
    }
  };

  // Mapa de meses congelados para indicador visual nas colunas mensais
  const frozenColSet = useMemo(() => {
    const s = new Set<string>();
    if (!data?.records) return s;
    for (const r of data.records) {
      if (r.is_frozen) {
        s.add(r.ym.replace('-', '_'));
      }
    }
    return s;
  }, [data]);

  // Motor Pivot Instantâneo (Client-side sobre snapshot PostgreSQL -> 0ms ao alternar visões!)
  const pivot = useMemo(() => {
    const records = data?.records || [];
    if (records.length === 0) {
      return {
        columns: [] as string[],
        rows: [] as PivotRow[],
        totalsByCol: {} as Record<string, number>,
        grandTotal: 0,
        grandGross: 0,
        grandReturns: 0,
        activeClientsCount: 0,
      };
    }

    // 1. Filtra por ano e pesquisa
    const q = searchTerm.trim().toLowerCase();
    const filtered = records.filter((r) => {
      if (yearFilter !== 'ALL' && String(r.year) !== yearFilter) {
        return false;
      }
      if (q) {
        const hit =
          r.group_name.toLowerCase().includes(q) ||
          r.company_name.toLowerCase().includes(q) ||
          r.segment.toLowerCase().includes(q) ||
          String(r.cod_cli).includes(q);
        if (!hit) return false;
      }
      return true;
    });

    const getColKey = (r: SnapshotRecord): string => {
      if (period === 'monthly') return r.ym.replace('-', '_');
      if (period === 'quarterly') return `${r.year}_T${r.quarter}`;
      return String(r.year);
    };

    const getRowKey = (r: SnapshotRecord): string => {
      if (groupBy === 'company') return `${r.cod_cli}__${r.company_name}`;
      if (groupBy === 'segment') return r.segment || 'Sem SicCode';
      return r.group_name || r.company_name;
    };

    // 2. Determina colunas ordenadas da mais recente para a mais antiga (exatamente como Access DBM)
    const colSet = new Set<string>();
    for (const r of filtered) {
      colSet.add(getColKey(r));
    }
    let columns = Array.from(colSet).sort((a, b) => b.localeCompare(a));
    if (period === 'monthly' && yearFilter === 'ALL' && monthsWindow !== 'ALL') {
      const limit = parseInt(monthsWindow, 10);
      if (!Number.isNaN(limit) && limit > 0) {
        columns = columns.slice(0, limit);
      }
    }
    const allowedCols = new Set(columns);

    // 3. Agrega linhas e filhos (para drill-down de Grupo/SicCode -> Empresas)
    type InternalRow = {
      key: string;
      label: string;
      cod_cli: number | null;
      group_name: string | null;
      segment: string | null;
      linked_cronuz: boolean;
      values: Record<string, number>;
      total: number;
      gross_total: number;
      returns_total: number;
      childrenMap: Map<
        string,
        {
          key: string;
          label: string;
          cod_cli: number;
          segment: string;
          linked_cronuz: boolean;
          values: Record<string, number>;
          total: number;
          gross_total: number;
          returns_total: number;
        }
      >;
    };

    const rowMap = new Map<string, InternalRow>();
    const totalsByCol: Record<string, number> = {};
    for (const c of columns) totalsByCol[c] = 0;

    let grandTotal = 0;
    let grandGross = 0;
    let grandReturns = 0;
    const activeCodCliSet = new Set<number>();

    for (const r of filtered) {
      const ck = getColKey(r);
      if (!allowedCols.has(ck)) continue;

      const rk = getRowKey(r);
      const val = metric === 'value' ? r.net_value : r.net_qty;
      const gross = metric === 'value' ? r.gross_value : r.gross_qty;
      const ret = metric === 'value' ? r.returns_value : r.returns_qty;

      activeCodCliSet.add(r.cod_cli);

      let entry = rowMap.get(rk);
      if (!entry) {
        const initVals: Record<string, number> = {};
        for (const c of columns) initVals[c] = 0;
        entry = {
          key: rk,
          label:
            groupBy === 'company'
              ? r.company_name
              : groupBy === 'segment'
                ? r.segment || 'Sem SicCode'
                : r.group_name || r.company_name,
          cod_cli: groupBy === 'company' ? r.cod_cli : null,
          group_name: groupBy === 'company' ? r.group_name : null,
          segment: groupBy === 'company' ? r.segment : null,
          linked_cronuz: r.linked_cronuz,
          values: initVals,
          total: 0,
          gross_total: 0,
          returns_total: 0,
          childrenMap: new Map(),
        };
        rowMap.set(rk, entry);
      }

      entry.values[ck] = (entry.values[ck] || 0) + val;
      entry.total += val;
      entry.gross_total += gross;
      entry.returns_total += ret;

      totalsByCol[ck] = (totalsByCol[ck] || 0) + val;
      grandTotal += val;
      grandGross += gross;
      grandReturns += ret;

      // Sub-nível de empresas para drill-down em Grupos e SicCode
      if (groupBy !== 'company') {
        const childKey = `${r.cod_cli}__${r.company_name}`;
        let child = entry.childrenMap.get(childKey);
        if (!child) {
          const cInitVals: Record<string, number> = {};
          for (const c of columns) cInitVals[c] = 0;
          child = {
            key: childKey,
            label: r.company_name,
            cod_cli: r.cod_cli,
            segment: r.segment || 'Sem SicCode',
            linked_cronuz: r.linked_cronuz,
            values: cInitVals,
            total: 0,
            gross_total: 0,
            returns_total: 0,
          };
          entry.childrenMap.set(childKey, child);
        }
        child.values[ck] = (child.values[ck] || 0) + val;
        child.total += val;
        child.gross_total += gross;
        child.returns_total += ret;
      }
    }

    const firstCol = columns[0] || null;
    const secondCol = columns[1] || null;

    let rows: PivotRow[] = Array.from(rowMap.values()).map((entry) => {
      const share_pct = grandTotal > 0 ? (entry.total / grandTotal) * 100 : 0;
      let var_pct: number | null = null;
      if (firstCol && secondCol) {
        const vCur = entry.values[firstCol] || 0;
        const vPrev = entry.values[secondCol] || 0;
        if (vPrev > 0) {
          var_pct = ((vCur - vPrev) / vPrev) * 100;
        }
      }

      const children: PivotChildRow[] = Array.from(entry.childrenMap.values())
        .map((c) => {
          const cShare = entry.total > 0 ? (c.total / entry.total) * 100 : 0;
          let cVar: number | null = null;
          if (firstCol && secondCol) {
            const vCur = c.values[firstCol] || 0;
            const vPrev = c.values[secondCol] || 0;
            if (vPrev > 0) cVar = ((vCur - vPrev) / vPrev) * 100;
          }
          return {
            ...c,
            share_pct: cShare,
            var_pct: cVar,
          };
        })
        .sort((a, b) => {
          const av = firstCol ? a.values[firstCol] || 0 : a.total;
          const bv = firstCol ? b.values[firstCol] || 0 : b.total;
          if (bv !== av) return bv - av;
          return b.total - a.total;
        });

      return {
        key: entry.key,
        label: entry.label,
        cod_cli: entry.cod_cli,
        group_name: entry.group_name,
        segment: entry.segment,
        linked_cronuz: entry.linked_cronuz,
        childrenCount: children.length,
        children,
        values: entry.values,
        total: entry.total,
        gross_total: entry.gross_total,
        returns_total: entry.returns_total,
        share_pct,
        var_pct,
      };
    });

    // Filtro opcional: somente quem teve movimentação no período mais recente
    if (onlyActiveLatest && firstCol) {
      rows = rows.filter((r) => Math.abs(r.values[firstCol] || 0) > 0.001);
    }

    // Ordenação dinâmica pela coluna selecionada
    const activeSortCol =
      sortCol === '__FIRST_COL__' ? (firstCol || '__TOTAL__') : sortCol;

    rows.sort((a, b) => {
      let cmp = 0;
      if (activeSortCol === '__LABEL__') {
        cmp = a.label.localeCompare(b.label, 'pt-BR');
      } else if (activeSortCol === '__TOTAL__') {
        cmp = a.total - b.total;
      } else if (activeSortCol === '__SHARE__') {
        cmp = a.share_pct - b.share_pct;
      } else if (activeSortCol === '__VAR__') {
        const av = a.var_pct ?? -999999;
        const bv = b.var_pct ?? -999999;
        cmp = av - bv;
      } else {
        const av = a.values[activeSortCol] || 0;
        const bv = b.values[activeSortCol] || 0;
        cmp = av - bv;
        if (cmp === 0) cmp = a.total - b.total;
      }
      return sortDir === 'asc' ? cmp : -cmp;
    });

    return {
      columns,
      rows,
      totalsByCol,
      grandTotal,
      grandGross,
      grandReturns,
      activeClientsCount: activeCodCliSet.size,
    };
  }, [data, groupBy, period, metric, monthsWindow, yearFilter, searchTerm, onlyActiveLatest, sortCol, sortDir]);

  // Garante índice selecionado dentro do limite
  useEffect(() => {
    if (selectedIndex >= pivot.rows.length) {
      setSelectedIndex(Math.max(0, pivot.rows.length - 1));
    }
  }, [pivot.rows.length, selectedIndex]);

  // Navegação por Teclado estilo Excel / Access DBM
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') {
        if (e.key === 'Escape') {
          (e.target as HTMLElement).blur();
        }
        return;
      }
      if (pivot.rows.length === 0) return;

      if (e.key === 'ArrowDown') {
        e.preventDefault();
        setSelectedIndex((prev) => Math.min(pivot.rows.length - 1, prev + 1));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setSelectedIndex((prev) => Math.max(0, prev - 1));
      } else if (e.key === 'Home') {
        e.preventDefault();
        setSelectedIndex(0);
      } else if (e.key === 'End') {
        e.preventDefault();
        setSelectedIndex(pivot.rows.length - 1);
      } else if (e.key === 'Enter' && groupBy !== 'company') {
        e.preventDefault();
        const row = pivot.rows[selectedIndex];
        if (row && row.childrenCount > 0) {
          setExpandedKeys((prev) => ({ ...prev, [row.key]: !prev[row.key] }));
        }
      } else if (e.key === '/' && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        searchInputRef.current?.focus();
      } else if (e.key === 'Escape') {
        setExpandedKeys({});
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [pivot.rows, selectedIndex, groupBy]);

  const handleSort = (colKey: string) => {
    const resolvedCurrent =
      sortCol === '__FIRST_COL__' ? (pivot.columns[0] || '__TOTAL__') : sortCol;
    if (resolvedCurrent === colKey) {
      setSortDir((prev) => (prev === 'desc' ? 'asc' : 'desc'));
    } else {
      setSortCol(colKey);
      setSortDir(colKey === '__LABEL__' ? 'asc' : 'desc');
    }
  };

  const toggleExpand = (rowKey: string) => {
    setExpandedKeys((prev) => ({ ...prev, [rowKey]: !prev[rowKey] }));
  };

  const renderSortIcon = (colKey: string) => {
    const resolvedCurrent =
      sortCol === '__FIRST_COL__' ? (pivot.columns[0] || '__TOTAL__') : sortCol;
    if (resolvedCurrent !== colKey) {
      return <ArrowUpDown className="w-3 h-3 opacity-35 inline ml-1 shrink-0" />;
    }
    return sortDir === 'desc' ? (
      <ArrowDown className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400 inline ml-1 shrink-0" />
    ) : (
      <ArrowUp className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400 inline ml-1 shrink-0" />
    );
  };

  // KPIs Calculados sobre a visão atual
  const latestCol = pivot.columns[0] || null;
  const prevCol = pivot.columns[1] || null;
  const latestTotal = latestCol ? pivot.totalsByCol[latestCol] || 0 : 0;
  const prevTotal = prevCol ? pivot.totalsByCol[prevCol] || 0 : 0;
  const overallVarPct = prevTotal > 0 ? ((latestTotal - prevTotal) / prevTotal) * 100 : null;
  const topRow = pivot.rows[0] || null;
  const topRowLatestVal = topRow && latestCol ? topRow.values[latestCol] || 0 : 0;
  const topRowLatestShare = latestTotal > 0 ? (topRowLatestVal / latestTotal) * 100 : 0;

  const firstColTitle =
    groupBy === 'group'
      ? 'Grupos'
      : groupBy === 'company'
        ? 'Empresas'
        : 'SicCode / Segmento';

  const availableYears = data?.available_years || [];
  const currentYear = new Date().getFullYear();

  return (
    <div className="space-y-3 pb-10">
      {/* Barra de Atalhos Fixos DBM */}
      <DbmPinnedNavBar />

      {/* ── Cabeçalho Operacional & Ações Principais (Sem Duplicação de Botões) ── */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-xs">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="space-y-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex items-center rounded-xl bg-slate-100 dark:bg-slate-800 p-0.5 text-xs font-semibold">
                <span className="inline-flex items-center gap-1.5 rounded-lg bg-white dark:bg-slate-900 px-2.5 py-1 text-indigo-700 dark:text-indigo-300 shadow-2xs">
                  <BarChart3 className="w-3.5 h-3.5" />
                  Análise Acumulada
                </span>
                <Link
                  href="/dbm/reports/annual"
                  className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white transition-colors"
                >
                  <CalendarRange className="w-3.5 h-3.5" />
                  Vendas Anuais (Ciclos)
                </Link>
              </div>
              <span className="inline-flex items-center gap-1 rounded-lg bg-sky-50 dark:bg-sky-950/50 border border-sky-200/70 dark:border-sky-800/60 px-2.5 py-0.5 text-xs font-semibold text-sky-700 dark:text-sky-300">
                <Snowflake className="w-3.5 h-3.5" />
                {data ? `${data.frozen_months_count} meses congelados` : 'Carregando...'}
              </span>
              {data?.last_synced_at && (
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  Última atualização: <strong className="text-slate-700 dark:text-slate-200">{formatSyncDate(data.last_synced_at)}</strong>
                </span>
              )}
            </div>
            <h1 className="text-lg sm:text-xl font-bold tracking-tight text-slate-900 dark:text-white">
              Análise de Vendas — Acumulado
            </h1>
            <p className="text-xs sm:text-[13px] text-slate-500 dark:text-slate-400">
              Vendas faturadas líquidas (NF de venda menos devoluções no Horus) conciliadas dinamicamente com Grupos e SicCode do DBM.
            </p>
          </div>

          {/* Ações Principais: Ocultar/Exibir Cards + Sincronizar + Exportar Excel */}
          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={handleToggleKpiCards}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-[13px] font-semibold transition-colors cursor-pointer ${
                showKpiCards
                  ? 'border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-300'
                  : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'
              }`}
              title="Mostrar ou ocultar os cards de resumo (preferência salva no seu usuário)"
            >
              {showKpiCards ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              <span>{showKpiCards ? 'Ocultar Cards' : 'Mostrar Cards'}</span>
            </button>

            {/* Split Button: Atualizar Recentes + Menu Recalcular */}
            <div className="relative inline-flex rounded-xl shadow-xs" ref={syncMenuRef}>
              <button
                type="button"
                disabled={syncing}
                onClick={() => handleSyncHorus('RECENT')}
                className="inline-flex items-center gap-2 rounded-l-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 px-3.5 py-2 text-[13px] font-semibold text-white transition-colors cursor-pointer"
                title="Atualiza rapidamente apenas o mês atual e o mês anterior direto do Horus SQL (mantém meses fechados congelados)"
              >
                <RefreshCw className={`w-4 h-4 ${syncing ? 'animate-spin' : ''}`} />
                <span>{syncing ? 'Sincronizando Horus...' : 'Atualizar Recentes'}</span>
              </button>
              <button
                type="button"
                disabled={syncing}
                onClick={() => setSyncMenuOpen((prev) => !prev)}
                className="inline-flex items-center justify-center rounded-r-xl border-l border-indigo-500 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 px-2.5 py-2 text-white transition-colors cursor-pointer"
                aria-label="Mais opções de sincronização"
              >
                <ChevronDown className="w-4 h-4" />
              </button>

              {syncMenuOpen && (
                <div className="absolute right-0 top-full mt-1.5 z-40 w-72 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl py-1.5 text-[13px]">
                  <div className="px-3 py-1.5 border-b border-slate-100 dark:border-slate-800">
                    <p className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                      Opções de Congelamento (Horus SQL)
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleSyncHorus('RECENT')}
                    className="w-full text-left px-3 py-2 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-start gap-2.5 cursor-pointer"
                  >
                    <RefreshCw className="w-4 h-4 text-indigo-600 mt-0.5 shrink-0" />
                    <div>
                      <div className="font-semibold text-slate-900 dark:text-white">Apenas Meses Abertos (Rápido)</div>
                      <div className="text-xs text-slate-500">Atualiza mês atual e anterior (~1-2s)</div>
                    </div>
                  </button>
                  <button
                    type="button"
                    onClick={() => handleSyncHorus('YEAR', currentYear)}
                    className="w-full text-left px-3 py-2 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-start gap-2.5 cursor-pointer"
                  >
                    <Calendar className="w-4 h-4 text-amber-600 mt-0.5 shrink-0" />
                    <div>
                      <div className="font-semibold text-slate-900 dark:text-white">Recalcular Ano {currentYear}</div>
                      <div className="text-xs text-slate-500">Reprocessa todos os meses de {currentYear}</div>
                    </div>
                  </button>
                  <button
                    type="button"
                    onClick={() => handleSyncHorus('YEAR', currentYear - 1)}
                    className="w-full text-left px-3 py-2 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-start gap-2.5 cursor-pointer"
                  >
                    <Calendar className="w-4 h-4 text-slate-500 mt-0.5 shrink-0" />
                    <div>
                      <div className="font-semibold text-slate-900 dark:text-white">Recalcular Ano {currentYear - 1}</div>
                      <div className="text-xs text-slate-500">Reprocessa e recongela {currentYear - 1}</div>
                    </div>
                  </button>
                  <div className="my-1 border-t border-slate-100 dark:border-slate-800" />
                  <button
                    type="button"
                    onClick={() => handleSyncHorus('FULL')}
                    className="w-full text-left px-3 py-2 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-start gap-2.5 cursor-pointer"
                  >
                    <Database className="w-4 h-4 text-emerald-600 mt-0.5 shrink-0" />
                    <div>
                      <div className="font-semibold text-slate-900 dark:text-white">Recalcular Histórico Completo (2021+)</div>
                      <div className="text-xs text-slate-500">Reconstroi 2021 até hoje e congela meses fechados</div>
                    </div>
                  </button>
                </div>
              )}
            </div>

            {/* Botão Exportar Excel com Menu */}
            <div className="relative" ref={exportMenuRef}>
              <button
                type="button"
                disabled={exporting || !data || data.records.length === 0}
                onClick={() => setExportMenuOpen((prev) => !prev)}
                className="inline-flex items-center gap-2 rounded-xl border border-emerald-600/30 bg-emerald-50 hover:bg-emerald-100 dark:bg-emerald-950/40 dark:hover:bg-emerald-950/70 disabled:opacity-50 px-3.5 py-2 text-[13px] font-semibold text-emerald-800 dark:text-emerald-300 transition-colors cursor-pointer"
              >
                <FileSpreadsheet className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                <span>{exporting ? 'Gerando Excel...' : 'Exportar Excel'}</span>
                <ChevronDown className="w-3.5 h-3.5" />
              </button>

              {exportMenuOpen && (
                <div className="absolute right-0 top-full mt-1.5 z-40 w-72 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl py-1.5 text-[13px]">
                  <button
                    type="button"
                    onClick={() => handleExportExcel('CURRENT')}
                    className="w-full text-left px-3 py-2 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-start gap-2.5 cursor-pointer"
                  >
                    <Download className="w-4 h-4 text-emerald-600 mt-0.5 shrink-0" />
                    <div>
                      <div className="font-semibold text-slate-900 dark:text-white">Visão Atual do Grid (.xlsx)</div>
                      <div className="text-xs text-slate-500">
                        {firstColTitle} • {period === 'monthly' ? 'Mensal' : period === 'quarterly' ? 'Trimestral' : 'Anual'} •{' '}
                        {metric === 'value' ? 'R$' : 'Qtde'}
                      </div>
                    </div>
                  </button>
                  <button
                    type="button"
                    onClick={() => handleExportExcel('FULL_PACK')}
                    className="w-full text-left px-3 py-2 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-start gap-2.5 cursor-pointer"
                  >
                    <FileSpreadsheet className="w-4 h-4 text-indigo-600 mt-0.5 shrink-0" />
                    <div>
                      <div className="font-semibold text-slate-900 dark:text-white">Pacote Gerencial Completo (6 Abas)</div>
                      <div className="text-xs text-slate-500">
                        Grupos, Empresas e SicCode (Anual, Mensal 24m e Qtde)
                      </div>
                    </div>
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* ── KPIs Executivos da Visão Ativa (Ocultável e salvo por usuário) ──── */}
      {showKpiCards && (
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        {/* Card 1: Período Mais Recente */}
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-2xs">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              {latestCol ? `Período ${latestCol}` : 'Período Atual'}
            </span>
            {overallVarPct !== null && (
              <span
                className={`inline-flex items-center gap-0.5 rounded-md px-2 py-0.5 text-xs font-bold ${
                  overallVarPct >= 0
                    ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300'
                    : 'bg-rose-50 text-rose-700 dark:bg-rose-950/50 dark:text-rose-300'
                }`}
              >
                {overallVarPct >= 0 ? <TrendingUp className="w-3.5 h-3.5" /> : <TrendingDown className="w-3.5 h-3.5" />}
                {overallVarPct >= 0 ? '+' : ''}
                {overallVarPct.toFixed(1)}%
              </span>
            )}
          </div>
          <div className="mt-1.5 text-lg sm:text-xl font-bold font-mono text-slate-900 dark:text-white truncate">
            {formatMetric(latestTotal, metric)}
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400 truncate">
            {prevCol ? `Anterior (${prevCol}): ${formatMetric(prevTotal, metric)}` : 'Sem período comparativo'}
          </div>
        </div>

        {/* Card 2: Total Acumulado na Janela */}
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-2xs">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Acumulado na Visão
            </span>
            <span className="text-xs font-semibold text-indigo-600 dark:text-indigo-400">
              {pivot.columns.length} {pivot.columns.length === 1 ? 'coluna' : 'colunas'}
            </span>
          </div>
          <div className="mt-1.5 text-lg sm:text-xl font-bold font-mono text-slate-900 dark:text-white truncate">
            {formatMetric(pivot.grandTotal, metric)}
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400 truncate">
            Bruto: {formatMetric(pivot.grandGross, metric)} • Dev: -{formatMetric(pivot.grandReturns, metric)}
          </div>
        </div>

        {/* Card 3: Líder do Período */}
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-2xs">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Líder ({firstColTitle})
            </span>
            <Award className="w-4 h-4 text-amber-500 shrink-0" />
          </div>
          <div className="mt-1.5 text-base font-bold text-slate-900 dark:text-white truncate" title={topRow?.label || ''}>
            {topRow ? topRow.label : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400 truncate">
            {topRow
              ? `${formatMetric(topRowLatestVal, metric)} (${topRowLatestShare.toFixed(1)}% em ${latestCol || ''})`
              : 'Sem dados'}
          </div>
        </div>

        {/* Card 4: Carteira Ativa */}
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-2xs">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Carteira na Visão
            </span>
            <Users className="w-4 h-4 text-sky-500 shrink-0" />
          </div>
          <div className="mt-1.5 text-lg sm:text-xl font-bold font-mono text-slate-900 dark:text-white">
            {pivot.rows.length.toLocaleString('pt-BR')}{' '}
            <span className="text-xs font-sans font-semibold text-slate-500 dark:text-slate-400">
              {groupBy === 'group' ? 'grupos' : groupBy === 'company' ? 'empresas' : 'segmentos'}
            </span>
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400 truncate">
            {pivot.activeClientsCount.toLocaleString('pt-BR')} clientes Horus com faturamento líquido
          </div>
        </div>
      </div>
      )}

      {/* ── Barra Dinâmica de 1 Clique (Pivot + Filtros) ──────────────────────── */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-2xs space-y-3">
        {/* Linha 1: 3 Seletores Segmentados (Agrupar por | Período | Métrica) */}
        <div className="flex flex-wrap items-center gap-3">
          {/* Agrupar Por */}
          <div className="flex items-center gap-2">
            <span className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Visão:
            </span>
            <div className="inline-flex rounded-xl bg-slate-100 dark:bg-slate-800 p-1">
              {(
                [
                  { id: 'group', label: 'Grupos', icon: Layers },
                  { id: 'company', label: 'Empresas', icon: Building2 },
                  { id: 'segment', label: 'SicCode', icon: Tag },
                ] as const
              ).map((item) => {
                const Icon = item.icon;
                const active = groupBy === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setGroupBy(item.id)}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-semibold transition-all cursor-pointer ${
                      active
                        ? 'bg-white dark:bg-slate-900 text-indigo-700 dark:text-indigo-300 shadow-xs'
                        : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                    }`}
                  >
                    <Icon className="w-3.5 h-3.5" />
                    <span>{item.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Período */}
          <div className="flex items-center gap-2">
            <span className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Período:
            </span>
            <div className="inline-flex rounded-xl bg-slate-100 dark:bg-slate-800 p-1">
              {(
                [
                  { id: 'monthly', label: 'Mensal' },
                  { id: 'quarterly', label: 'Trimestral' },
                  { id: 'yearly', label: 'Anual' },
                ] as const
              ).map((item) => {
                const active = period === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setPeriod(item.id)}
                    className={`rounded-lg px-3 py-1.5 text-[13px] font-semibold transition-all cursor-pointer ${
                      active
                        ? 'bg-white dark:bg-slate-900 text-indigo-700 dark:text-indigo-300 shadow-xs'
                        : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                    }`}
                  >
                    {item.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Métrica */}
          <div className="flex items-center gap-2">
            <span className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Métrica:
            </span>
            <div className="inline-flex rounded-xl bg-slate-100 dark:bg-slate-800 p-1">
              <button
                type="button"
                onClick={() => setMetric('value')}
                className={`inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-[13px] font-semibold transition-all cursor-pointer ${
                  metric === 'value'
                    ? 'bg-white dark:bg-slate-900 text-emerald-700 dark:text-emerald-300 shadow-xs'
                    : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                <DollarSign className="w-3.5 h-3.5" />
                <span>Valor (R$)</span>
              </button>
              <button
                type="button"
                onClick={() => setMetric('qty')}
                className={`inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-[13px] font-semibold transition-all cursor-pointer ${
                  metric === 'qty'
                    ? 'bg-white dark:bg-slate-900 text-indigo-700 dark:text-indigo-300 shadow-xs'
                    : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                <Hash className="w-3.5 h-3.5" />
                <span>Qtde (Un.)</span>
              </button>
            </div>
          </div>
        </div>

        {/* Linha 2: Pesquisa + Filtro de Ano/Janela + Colunas Extras */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-2.5 pt-2 border-t border-slate-100 dark:border-slate-800">
          <div className="flex flex-wrap items-center gap-2 flex-1">
            {/* Pesquisa instantânea */}
            <div className="relative flex-1 min-w-[220px] max-w-md">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                ref={searchInputRef}
                type="text"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Pesquisar grupo, empresa, SicCode ou cód. Horus... (atalho /)"
                className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 pl-9 pr-8 py-1.5 text-[13px] text-slate-900 dark:text-white placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white dark:focus:bg-slate-900 focus:outline-none"
              />
              {searchTerm && (
                <button
                  type="button"
                  onClick={() => setSearchTerm('')}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              )}
            </div>

            {/* Filtro de Ano */}
            <select
              value={yearFilter}
              onChange={(e) => setYearFilter(e.target.value)}
              className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-1.5 text-[13px] font-medium text-slate-700 dark:text-slate-200 focus:border-indigo-500 focus:outline-none cursor-pointer"
            >
              <option value="ALL">Todos os Anos</option>
              {availableYears.map((y) => (
                <option key={y} value={String(y)}>
                  Somente {y}
                </option>
              ))}
            </select>

            {/* Janela de Meses quando em modo Mensal + Todos os Anos */}
            {period === 'monthly' && yearFilter === 'ALL' && (
              <div className="inline-flex items-center rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/60 p-0.5 text-xs">
                {(
                  [
                    { id: '12', label: '12m' },
                    { id: '24', label: '24m' },
                    { id: 'ALL', label: 'Todos' },
                  ] as const
                ).map((w) => (
                  <button
                    key={w.id}
                    type="button"
                    onClick={() => setMonthsWindow(w.id)}
                    className={`rounded-lg px-2.5 py-1 font-semibold transition-colors cursor-pointer ${
                      monthsWindow === w.id
                        ? 'bg-indigo-600 text-white'
                        : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                    }`}
                  >
                    {w.label}
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Toggles de Colunas Gerenciais */}
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setShowTotalCol((v) => !v)}
              className={`rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors cursor-pointer ${
                showTotalCol
                  ? 'border-indigo-200 bg-indigo-50 text-indigo-700 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300'
                  : 'border-slate-200 bg-white text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400'
              }`}
            >
              Total Acum.
            </button>
            <button
              type="button"
              onClick={() => setShowShareCol((v) => !v)}
              className={`rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors cursor-pointer ${
                showShareCol
                  ? 'border-indigo-200 bg-indigo-50 text-indigo-700 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300'
                  : 'border-slate-200 bg-white text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400'
              }`}
            >
              % Part.
            </button>
            <button
              type="button"
              onClick={() => setShowVarCol((v) => !v)}
              className={`rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors cursor-pointer ${
                showVarCol
                  ? 'border-indigo-200 bg-indigo-50 text-indigo-700 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300'
                  : 'border-slate-200 bg-white text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400'
              }`}
            >
              Var. %
            </button>
            <button
              type="button"
              onClick={() => setOnlyActiveLatest((v) => !v)}
              className={`rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors cursor-pointer ${
                onlyActiveLatest
                  ? 'border-emerald-300 bg-emerald-50 text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300'
                  : 'border-slate-200 bg-white text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400'
              }`}
              title="Exibir apenas quem teve vendas no período mais recente"
            >
              Ativos em {latestCol || 'Atual'}
            </button>
          </div>
        </div>
      </div>

      {/* ── Grade Dinâmica Estilo Planilha Excel (Sticky Coluna + Sticky Totais) ── */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-xs overflow-hidden">
        {loading ? (
          <div className="flex flex-col items-center justify-center py-20 gap-3 text-slate-500 dark:text-slate-400">
            <RefreshCw className="w-7 h-7 animate-spin text-indigo-600" />
            <p className="text-sm font-medium">Carregando histórico consolidado de vendas...</p>
          </div>
        ) : errorMsg ? (
          <div className="flex flex-col items-center justify-center py-16 px-4 text-center gap-3">
            <AlertCircle className="w-8 h-8 text-rose-500" />
            <p className="text-sm font-semibold text-slate-800 dark:text-slate-200">{errorMsg}</p>
            <p className="text-xs text-slate-500 max-w-md">
              Verifique a conexão Horus SQL nas configurações da empresa ou tente atualizar os dados novamente.
            </p>
          </div>
        ) : pivot.rows.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 px-4 text-center gap-2">
            <BarChart3 className="w-9 h-9 text-slate-300 dark:text-slate-700" />
            <p className="text-sm font-semibold text-slate-700 dark:text-slate-300">
              Nenhum faturamento encontrado para os filtros aplicados.
            </p>
            <p className="text-xs text-slate-500 dark:text-slate-400 max-w-md">
              {data && data.records.length === 0
                ? 'Clique em "Atualizar Recentes" no topo para carregar e congelar o histórico de vendas do Horus SQL.'
                : 'Limpe o campo de pesquisa ou ajuste o filtro de ano para visualizar todos os registros.'}
            </p>
          </div>
        ) : (
          <div className={`overflow-x-auto overflow-y-auto ${showKpiCards ? 'max-h-[64vh]' : 'max-h-[75vh]'}`}>
            <table className="w-full border-collapse text-left">
              <thead className="sticky top-0 z-30 bg-slate-100 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700">
                <tr>
                  {/* Primeira Coluna Fixa (Grupos / Empresas / SicCode) */}
                  <th
                    onClick={() => handleSort('__LABEL__')}
                    className="sticky left-0 z-40 min-w-[260px] max-w-[340px] bg-slate-100 dark:bg-slate-800 px-3 py-2.5 text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200 border-r border-slate-200 dark:border-slate-700 cursor-pointer select-none hover:bg-slate-200/70 dark:hover:bg-slate-700/70"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span>{firstColTitle}</span>
                      {renderSortIcon('__LABEL__')}
                    </div>
                  </th>

                  {/* Colunas de Período (Mais Recente -> Mais Antigo) */}
                  {pivot.columns.map((col, idx) => {
                    const isFrozenCol = period === 'monthly' && frozenColSet.has(col);
                    return (
                      <th
                        key={col}
                        onClick={() => handleSort(col)}
                        className={`min-w-[128px] px-3 py-2.5 text-right text-xs font-bold uppercase tracking-wider border-r border-slate-200/70 dark:border-slate-700/70 cursor-pointer select-none whitespace-nowrap transition-colors ${
                          idx === 0
                            ? 'bg-indigo-50/90 dark:bg-indigo-950/60 text-indigo-800 dark:text-indigo-200 hover:bg-indigo-100/80'
                            : 'text-slate-700 dark:text-slate-200 hover:bg-slate-200/70 dark:hover:bg-slate-700/70'
                        }`}
                        title={
                          isFrozenCol
                            ? `Mês ${col} congelado no PostgreSQL (alta performance)`
                            : `Ordenar por ${col}`
                        }
                      >
                        <span className="inline-flex items-center justify-end gap-1">
                          {isFrozenCol && (
                            <Snowflake className="w-3 h-3 text-sky-500 shrink-0" />
                          )}
                          <span>{col}</span>
                          {renderSortIcon(col)}
                        </span>
                      </th>
                    );
                  })}

                  {/* Colunas Analíticas Extras */}
                  {showTotalCol && (
                    <th
                      onClick={() => handleSort('__TOTAL__')}
                      className="min-w-[138px] px-3 py-2.5 text-right text-xs font-bold uppercase tracking-wider text-slate-800 dark:text-slate-100 bg-slate-200/70 dark:bg-slate-700/70 border-r border-slate-200 dark:border-slate-700 cursor-pointer select-none whitespace-nowrap"
                    >
                      <span className="inline-flex items-center justify-end">
                        Total Acum.
                        {renderSortIcon('__TOTAL__')}
                      </span>
                    </th>
                  )}

                  {showShareCol && (
                    <th
                      onClick={() => handleSort('__SHARE__')}
                      className="min-w-[88px] px-3 py-2.5 text-right text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200 border-r border-slate-200/70 dark:border-slate-700/70 cursor-pointer select-none whitespace-nowrap"
                    >
                      <span className="inline-flex items-center justify-end">
                        % Part.
                        {renderSortIcon('__SHARE__')}
                      </span>
                    </th>
                  )}

                  {showVarCol && pivot.columns.length >= 2 && (
                    <th
                      onClick={() => handleSort('__VAR__')}
                      className="min-w-[100px] px-3 py-2.5 text-right text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200 cursor-pointer select-none whitespace-nowrap"
                      title={`Variação percentual de ${pivot.columns[0]} vs ${pivot.columns[1]}`}
                    >
                      <span className="inline-flex items-center justify-end">
                        Var. %
                        {renderSortIcon('__VAR__')}
                      </span>
                    </th>
                  )}
                </tr>
              </thead>

              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80 text-[13px]">
                {pivot.rows.map((row, rIdx) => {
                  const isSelected = rIdx === selectedIndex;
                  const canExpand = groupBy !== 'company' && row.childrenCount > 0;
                  const isExpanded = Boolean(expandedKeys[row.key]);
                  const rowBg = isSelected
                    ? 'bg-indigo-50/90 dark:bg-indigo-950/50'
                    : rIdx % 2 === 1
                      ? 'bg-slate-50/50 dark:bg-slate-900/40'
                      : 'bg-white dark:bg-slate-900';

                  return (
                    <React.Fragment key={row.key}>
                      <tr
                        onClick={() => setSelectedIndex(rIdx)}
                        onDoubleClick={() => canExpand && toggleExpand(row.key)}
                        className={`${rowBg} hover:bg-indigo-50/60 dark:hover:bg-indigo-950/30 transition-colors`}
                      >
                        {/* Célula Fixa de Identificação */}
                        <td
                          className={`sticky left-0 z-20 min-w-[260px] max-w-[340px] px-3 py-2 border-r border-slate-200 dark:border-slate-700 ${
                            isSelected
                              ? 'bg-indigo-50 dark:bg-indigo-950/80'
                              : rIdx % 2 === 1
                                ? 'bg-slate-50 dark:bg-slate-900'
                                : 'bg-white dark:bg-slate-900'
                          }`}
                        >
                          <div className="flex items-center gap-1.5 min-w-0">
                            <span className="w-6 text-right font-mono text-xs text-slate-400 shrink-0 select-none">
                              {rIdx + 1}
                            </span>

                            {canExpand ? (
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  toggleExpand(row.key);
                                }}
                                className="p-0.5 rounded hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-500 cursor-pointer shrink-0"
                                title="Expandir empresas deste grupo/segmento"
                              >
                                {isExpanded ? (
                                  <ChevronDown className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                                ) : (
                                  <ChevronRight className="w-4 h-4" />
                                )}
                              </button>
                            ) : (
                              <span className="w-5 shrink-0" />
                            )}

                            <div className="min-w-0 flex-1">
                              <div
                                className="font-semibold text-slate-900 dark:text-slate-100 truncate"
                                title={row.label}
                              >
                                {row.label}
                              </div>
                              {groupBy === 'company' && (
                                <div className="text-xs text-slate-500 dark:text-slate-400 truncate">
                                  #{row.cod_cli} • {row.group_name}
                                </div>
                              )}
                            </div>

                            {canExpand && row.childrenCount > 1 && (
                              <span className="rounded-md bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 text-xs font-semibold text-slate-600 dark:text-slate-300 shrink-0">
                                {row.childrenCount}
                              </span>
                            )}
                          </div>
                        </td>

                        {/* Células de Período */}
                        {pivot.columns.map((col, cIdx) => {
                          const val = row.values[col] || 0;
                          const isZero = Math.abs(val) < 0.005;
                          const isNeg = val < -0.005;
                          return (
                            <td
                              key={col}
                              className={`px-3 py-2 text-right font-mono whitespace-nowrap border-r border-slate-100 dark:border-slate-800/80 ${
                                cIdx === 0 ? 'font-semibold bg-indigo-50/25 dark:bg-indigo-950/15' : ''
                              } ${
                                isNeg
                                  ? 'text-rose-600 dark:text-rose-400'
                                  : isZero
                                    ? 'text-slate-300 dark:text-slate-700'
                                    : 'text-slate-800 dark:text-slate-100'
                              }`}
                            >
                              {isZero ? '—' : formatMetric(val, metric)}
                            </td>
                          );
                        })}

                        {/* Total Acumulado */}
                        {showTotalCol && (
                          <td className="px-3 py-2 text-right font-mono font-bold whitespace-nowrap bg-slate-50/80 dark:bg-slate-800/40 text-slate-900 dark:text-white border-r border-slate-200/80 dark:border-slate-700">
                            {formatMetric(row.total, metric)}
                          </td>
                        )}

                        {/* % Participação */}
                        {showShareCol && (
                          <td className="px-3 py-2 text-right font-mono whitespace-nowrap text-slate-600 dark:text-slate-300 border-r border-slate-100 dark:border-slate-800/80">
                            {row.share_pct.toFixed(1)}%
                          </td>
                        )}

                        {/* Variação % */}
                        {showVarCol && pivot.columns.length >= 2 && (
                          <td className="px-3 py-2 text-right font-mono font-semibold whitespace-nowrap">
                            {row.var_pct === null ? (
                              <span className="text-slate-300 dark:text-slate-700">—</span>
                            ) : (
                              <span
                                className={
                                  row.var_pct >= 0
                                    ? 'text-emerald-600 dark:text-emerald-400'
                                    : 'text-rose-600 dark:text-rose-400'
                                }
                              >
                                {row.var_pct >= 0 ? '+' : ''}
                                {row.var_pct.toFixed(1)}%
                              </span>
                            )}
                          </td>
                        )}
                      </tr>

                      {/* Linhas Filhas (Drill-Down de Empresas dentro do Grupo / SicCode) */}
                      {isExpanded &&
                        row.children.map((child) => (
                          <tr
                            key={`${row.key}__child__${child.key}`}
                            className="bg-slate-50/95 dark:bg-slate-950/70 hover:bg-indigo-50/40 dark:hover:bg-indigo-950/20"
                          >
                            <td className="sticky left-0 z-20 min-w-[260px] max-w-[340px] pl-12 pr-3 py-1.5 border-r border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950">
                              <div className="flex items-center justify-between gap-2 min-w-0">
                                <span
                                  className="text-[13px] text-slate-700 dark:text-slate-300 truncate"
                                  title={`${child.label} (Cód. Horus #${child.cod_cli})`}
                                >
                                  ↳ {child.label}
                                </span>
                                <span className="font-mono text-xs text-slate-400 shrink-0">
                                  #{child.cod_cli}
                                </span>
                              </div>
                            </td>

                            {pivot.columns.map((col) => {
                              const cVal = child.values[col] || 0;
                              const isZero = Math.abs(cVal) < 0.005;
                              return (
                                <td
                                  key={col}
                                  className={`px-3 py-1.5 text-right font-mono text-[13px] whitespace-nowrap border-r border-slate-100 dark:border-slate-800/80 ${
                                    cVal < -0.005
                                      ? 'text-rose-600 dark:text-rose-400'
                                      : isZero
                                        ? 'text-slate-300 dark:text-slate-700'
                                        : 'text-slate-600 dark:text-slate-300'
                                  }`}
                                >
                                  {isZero ? '—' : formatMetric(cVal, metric)}
                                </td>
                              );
                            })}

                            {showTotalCol && (
                              <td className="px-3 py-1.5 text-right font-mono font-semibold text-slate-700 dark:text-slate-200 whitespace-nowrap bg-slate-100/70 dark:bg-slate-800/40 border-r border-slate-200/80 dark:border-slate-700">
                                {formatMetric(child.total, metric)}
                              </td>
                            )}

                            {showShareCol && (
                              <td className="px-3 py-1.5 text-right font-mono text-xs text-slate-500 whitespace-nowrap border-r border-slate-100 dark:border-slate-800/80">
                                {child.share_pct.toFixed(1)}%
                              </td>
                            )}

                            {showVarCol && pivot.columns.length >= 2 && (
                              <td className="px-3 py-1.5 text-right font-mono text-xs whitespace-nowrap">
                                {child.var_pct === null ? (
                                  <span className="text-slate-300 dark:text-slate-700">—</span>
                                ) : (
                                  <span
                                    className={
                                      child.var_pct >= 0
                                        ? 'text-emerald-600 dark:text-emerald-400'
                                        : 'text-rose-600 dark:text-rose-400'
                                    }
                                  >
                                    {child.var_pct >= 0 ? '+' : ''}
                                    {child.var_pct.toFixed(1)}%
                                  </span>
                                )}
                              </td>
                            )}
                          </tr>
                        ))}
                    </React.Fragment>
                  );
                })}
              </tbody>

              {/* Rodapé Fixo de Totais Gerais */}
              <tfoot className="sticky bottom-0 z-30 bg-slate-100 dark:bg-slate-800 border-t-2 border-slate-300 dark:border-slate-600 text-[13px] font-bold">
                <tr>
                  <td className="sticky left-0 z-40 bg-slate-100 dark:bg-slate-800 px-3 py-2.5 text-xs uppercase tracking-wider text-slate-900 dark:text-white border-r border-slate-300 dark:border-slate-600">
                    TOTAL GERAL ({pivot.rows.length})
                  </td>

                  {pivot.columns.map((col, idx) => (
                    <td
                      key={col}
                      className={`px-3 py-2.5 text-right font-mono whitespace-nowrap border-r border-slate-200 dark:border-slate-700 ${
                        idx === 0
                          ? 'bg-indigo-100/80 dark:bg-indigo-950/70 text-indigo-900 dark:text-indigo-200'
                          : 'text-slate-900 dark:text-white'
                      }`}
                    >
                      {formatMetric(pivot.totalsByCol[col] || 0, metric)}
                    </td>
                  ))}

                  {showTotalCol && (
                    <td className="px-3 py-2.5 text-right font-mono whitespace-nowrap bg-slate-200/80 dark:bg-slate-700 text-slate-950 dark:text-white border-r border-slate-300 dark:border-slate-600">
                      {formatMetric(pivot.grandTotal, metric)}
                    </td>
                  )}

                  {showShareCol && (
                    <td className="px-3 py-2.5 text-right font-mono whitespace-nowrap text-slate-800 dark:text-slate-100 border-r border-slate-200 dark:border-slate-700">
                      100,0%
                    </td>
                  )}

                  {showVarCol && pivot.columns.length >= 2 && (
                    <td className="px-3 py-2.5 text-right font-mono whitespace-nowrap">
                      {overallVarPct === null ? (
                        '—'
                      ) : (
                        <span
                          className={
                            overallVarPct >= 0
                              ? 'text-emerald-700 dark:text-emerald-300'
                              : 'text-rose-700 dark:text-rose-300'
                          }
                        >
                          {overallVarPct >= 0 ? '+' : ''}
                          {overallVarPct.toFixed(1)}%
                        </span>
                      )}
                    </td>
                  )}
                </tr>
              </tfoot>
            </table>
          </div>
        )}

        {/* Barra Inferior Estilo Access / Excel (Navegação de Registros) */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2 border-t border-slate-200 dark:border-slate-800 bg-slate-50/90 dark:bg-slate-950/60 text-xs text-slate-600 dark:text-slate-400">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setSelectedIndex(0)}
              disabled={selectedIndex <= 0}
              className="p-1 rounded hover:bg-slate-200 dark:hover:bg-slate-800 disabled:opacity-35 cursor-pointer"
              title="Primeiro registro (Home)"
            >
              <ChevronsLeft className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setSelectedIndex((p) => Math.max(0, p - 1))}
              disabled={selectedIndex <= 0}
              className="p-1 rounded hover:bg-slate-200 dark:hover:bg-slate-800 disabled:opacity-35 cursor-pointer"
              title="Registro anterior (↑)"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
            </button>
            <span className="font-mono font-semibold text-slate-700 dark:text-slate-200 px-1.5">
              Registro {pivot.rows.length > 0 ? selectedIndex + 1 : 0} de {pivot.rows.length}
            </span>
            <button
              type="button"
              onClick={() => setSelectedIndex((p) => Math.min(pivot.rows.length - 1, p + 1))}
              disabled={selectedIndex >= pivot.rows.length - 1}
              className="p-1 rounded hover:bg-slate-200 dark:hover:bg-slate-800 disabled:opacity-35 cursor-pointer"
              title="Próximo registro (↓)"
            >
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setSelectedIndex(Math.max(0, pivot.rows.length - 1))}
              disabled={selectedIndex >= pivot.rows.length - 1}
              className="p-1 rounded hover:bg-slate-200 dark:hover:bg-slate-800 disabled:opacity-35 cursor-pointer"
              title="Último registro (End)"
            >
              <ChevronsRight className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {groupBy !== 'company' && (
              <span>
                Dica: clique em <strong>▶</strong> ou pressione <kbd className="px-1 py-0.5 rounded bg-slate-200 dark:bg-slate-800 font-mono">Enter</kbd> para expandir as empresas.
              </span>
            )}
            <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400 font-medium">
              <CheckCircle2 className="w-3.5 h-3.5" />
              Horus SQL Somente Leitura • Meses anteriores a {data?.freeze_cutoff || '—'} congelados
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
