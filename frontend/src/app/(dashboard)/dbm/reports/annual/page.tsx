'use client';

import React, { useState, useEffect, useMemo, useCallback, useRef } from 'react';
import Link from 'next/link';
import {
  BarChart3,
  CalendarRange,
  Calendar,
  RefreshCw,
  FileSpreadsheet,
  ChevronDown,
  Snowflake,
  DollarSign,
  BookOpen,
  Database,
  CheckCircle2,
  AlertCircle,
  Filter,
  TrendingUp,
  TrendingDown,
  X,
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

type MetricMode = 'value' | 'qty';

interface MatrixRow {
  year: number;
  label: string;
  subLabel: string;
  slots: (number | null)[]; // 12 meses sequenciais
  total: number;
  filledCount: number;
  avgMonthly: number;
  yoyPct: number | null; // Comparação mesmo número de meses com o ciclo/ano anterior
  yoyComparableMonths: number;
}

const MONTH_ABBR = [
  '',
  'Jan',
  'Fev',
  'Mar',
  'Abr',
  'Mai',
  'Jun',
  'Jul',
  'Ago',
  'Set',
  'Out',
  'Nov',
  'Dez',
];

const MONTH_FULL = [
  '',
  'Janeiro',
  'Fevereiro',
  'Março',
  'Abril',
  'Maio',
  'Junho',
  'Julho',
  'Agosto',
  'Setembro',
  'Outubro',
  'Novembro',
  'Dezembro',
];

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

export default function DbmAnnualCyclesReportPage() {
  const [companyId] = useState<number>(() => {
    const u = getUser();
    return u?.company_id || 1;
  });

  const [data, setData] = useState<ReportApiResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Ações
  const [syncing, setSyncing] = useState<boolean>(false);
  const [syncMenuOpen, setSyncMenuOpen] = useState<boolean>(false);
  const [exporting, setExporting] = useState<boolean>(false);

  // Controles Dinâmicos
  const [metric, setMetric] = useState<MetricMode>('value'); // 'value' = Vendas (R$) | 'qty' = Livros (Qtde)
  const [cycleStartMonth, setCycleStartMonth] = useState<number>(7); // Padrão oficial: Julho (01_Jul -> 12_Jun)
  const [groupFilter, setGroupFilter] = useState<string>('ALL');
  const [segmentFilter, setSegmentFilter] = useState<string>('ALL');
  const [showAvgCol, setShowAvgCol] = useState<boolean>(true);
  const [showYoyCol, setShowYoyCol] = useState<boolean>(true);

  // Seleção de linha estilo Access/Excel nos 2 quadros
  const [selectedCycleYear, setSelectedCycleYear] = useState<number | null>(null);
  const [selectedCalYear, setSelectedCalYear] = useState<number | null>(null);

  const syncMenuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      if (syncMenuRef.current && !syncMenuRef.current.contains(e.target as Node)) {
        setSyncMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    return () => document.removeEventListener('mousedown', handleOutside);
  }, []);

  const loadReportData = useCallback(
    async (autoBootstrap = true) => {
      setLoading(true);
      setErrorMsg(null);
      try {
        const token = getToken();
        const url = `${API_URL}/dbm/reports/sales/data?company_id=${companyId}&auto_bootstrap=${autoBootstrap ? 'true' : 'false'}`;
        const res = await fetch(url, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || `Erro HTTP ${res.status} ao carregar dados.`);
        }
        const json: ReportApiResponse = await res.json();
        setData(json);
      } catch (err: any) {
        const msg = err?.message || 'Erro ao carregar dados de vendas anuais.';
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
        throw new Error(json.detail || `Falha HTTP ${res.status} na sincronização.`);
      }
      toast.success(json.message || 'Vendas atualizadas com sucesso!');
      await loadReportData(false);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao sincronizar vendas do Horus SQL.');
    } finally {
      setSyncing(false);
    }
  };

  const handleExportExcel = async () => {
    setExporting(true);
    try {
      const token = getToken();
      const params = new URLSearchParams({
        company_id: String(companyId),
        cycle_start_month: String(cycleStartMonth),
      });
      if (groupFilter !== 'ALL') params.set('group_filter', groupFilter);
      if (segmentFilter !== 'ALL') params.set('segment_filter', segmentFilter);

      const res = await fetch(`${API_URL}/dbm/reports/annual/export-excel?${params.toString()}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Erro HTTP ${res.status} ao exportar Excel.`);
      }
      const blob = await res.blob();
      const cd = res.headers.get('Content-Disposition') || '';
      const match = cd.match(/filename="?([^"]+)"?/i);
      const filename = match?.[1] || 'DBM_Vendas_Anuais_Ciclos.xlsx';
      const dlUrl = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = dlUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(dlUrl);
      toast.success('Planilha Excel (4 abas: Ciclos + Ano Civil, R$ e Qtde) exportada!');
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao exportar Excel.');
    } finally {
      setExporting(false);
    }
  };

  // Listas para filtros opcionais (Grupos e SicCodes ordenados por faturamento)
  const filterOptions = useMemo(() => {
    const records = data?.records || [];
    const grpTotals = new Map<string, number>();
    const segTotals = new Map<string, number>();
    for (const r of records) {
      grpTotals.set(r.group_name, (grpTotals.get(r.group_name) || 0) + r.net_value);
      segTotals.set(r.segment, (segTotals.get(r.segment) || 0) + r.net_value);
    }
    const groups = Array.from(grpTotals.entries())
      .sort((a, b) => b[1] - a[1])
      .map(([name]) => name);
    const segments = Array.from(segTotals.entries())
      .sort((a, b) => b[1] - a[1])
      .map(([name]) => name);
    return { groups, segments };
  }, [data]);

  // Cabeçalhos dos 12 meses sequenciais do Ciclo (padrão: 01_Jul .. 12_Jun)
  const cycleMonthNumbers = useMemo(() => {
    return Array.from({ length: 12 }, (_, i) => ((cycleStartMonth - 1 + i) % 12) + 1);
  }, [cycleStartMonth]);

  const cycleColHeaders = useMemo(() => {
    return cycleMonthNumbers.map((m, idx) => ({
      slot: idx,
      month: m,
      label: `${String(idx + 1).padStart(2, '0')}_${MONTH_ABBR[m]}`,
      isNextYear: cycleStartMonth > 1 && m < cycleStartMonth,
    }));
  }, [cycleMonthNumbers, cycleStartMonth]);

  const calendarColHeaders = useMemo(() => {
    return Array.from({ length: 12 }, (_, idx) => ({
      slot: idx,
      month: idx + 1,
      label: `${idx + 1} (${MONTH_ABBR[idx + 1]})`,
    }));
  }, []);

  // Constrói as duas matrizes instantaneamente em memória (< 5ms)
  const matrices = useMemo(() => {
    const records = data?.records || [];
    const ymMap = new Map<string, { year: number; month: number; value: number; qty: number }>();

    for (const r of records) {
      if (groupFilter !== 'ALL' && r.group_name !== groupFilter) continue;
      if (segmentFilter !== 'ALL' && r.segment !== segmentFilter) continue;

      const k = `${r.year}-${String(r.month).padStart(2, '0')}`;
      let entry = ymMap.get(k);
      if (!entry) {
        entry = { year: r.year, month: r.month, value: 0, qty: 0 };
        ymMap.set(k, entry);
      }
      entry.value += r.net_value;
      entry.qty += r.net_qty;
    }

    const buildMatrix = (mode: 'cycle' | 'calendar') => {
      const buckets = new Map<number, (number | null)[]>();

      for (const item of ymMap.values()) {
        const val = metric === 'value' ? item.value : item.qty;
        let rowYear: number;
        let slotIdx: number;

        if (mode === 'cycle') {
          if (cycleStartMonth === 1) {
            rowYear = item.year;
            slotIdx = item.month - 1;
          } else if (item.month >= cycleStartMonth) {
            rowYear = item.year;
            slotIdx = item.month - cycleStartMonth;
          } else {
            rowYear = item.year - 1;
            slotIdx = 12 - cycleStartMonth + item.month;
          }
        } else {
          rowYear = item.year;
          slotIdx = item.month - 1;
        }

        let slots = buckets.get(rowYear);
        if (!slots) {
          slots = Array(12).fill(null);
          buckets.set(rowYear, slots);
        }
        slots[slotIdx] = (slots[slotIdx] || 0) + val;
      }

      const sortedYears = Array.from(buckets.keys()).sort((a, b) => b - a);
      const startAbbr = MONTH_ABBR[cycleStartMonth];
      const endAbbr = MONTH_ABBR[cycleMonthNumbers[11]];

      const rows: MatrixRow[] = [];
      const slotTotals = Array(12).fill(0);
      let grandTotal = 0;

      for (const yr of sortedYears) {
        const slots = buckets.get(yr)!;
        const hasAny = slots.some((v) => v !== null && Math.abs(v) > 0.005);
        if (!hasAny) continue;

        let total = 0;
        let filledCount = 0;
        for (let i = 0; i < 12; i++) {
          const sv = slots[i];
          if (sv !== null && Math.abs(sv) > 0.005) {
            total += sv;
            filledCount += 1;
            slotTotals[i] += sv;
          }
        }
        grandTotal += total;
        const avgMonthly = filledCount > 0 ? total / filledCount : 0;

        // Comparativo justo (mesmos slots realizados) contra o ciclo/ano imediatamente anterior
        const prevSlots = buckets.get(yr - 1);
        let yoyPct: number | null = null;
        let yoyComparableMonths = 0;
        if (prevSlots) {
          let curComparableSum = 0;
          let prevComparableSum = 0;
          for (let i = 0; i < 12; i++) {
            const cv = slots[i];
            const pv = prevSlots[i];
            if (cv !== null && Math.abs(cv) > 0.005) {
              curComparableSum += cv;
              prevComparableSum += pv || 0;
              yoyComparableMonths += 1;
            }
          }
          if (yoyComparableMonths > 0 && prevComparableSum > 0) {
            yoyPct = ((curComparableSum - prevComparableSum) / prevComparableSum) * 100;
          }
        }

        const label =
          mode === 'cycle' && cycleStartMonth > 1
            ? `${yr}/${String(yr + 1).slice(-2)}`
            : String(yr);
        const subLabel =
          mode === 'cycle' && cycleStartMonth > 1
            ? `${startAbbr}/${String(yr).slice(-2)}–${endAbbr}/${String(yr + 1).slice(-2)}`
            : `Jan–Dez/${yr}`;

        rows.push({
          year: yr,
          label,
          subLabel,
          slots,
          total,
          filledCount,
          avgMonthly,
          yoyPct,
          yoyComparableMonths,
        });
      }

      return { rows, slotTotals, grandTotal };
    };

    return {
      cycle: buildMatrix('cycle'),
      calendar: buildMatrix('calendar'),
    };
  }, [data, metric, cycleStartMonth, cycleMonthNumbers, groupFilter, segmentFilter]);

  // Define primeira linha selecionada por padrão
  useEffect(() => {
    if (matrices.cycle.rows.length > 0 && selectedCycleYear === null) {
      setSelectedCycleYear(matrices.cycle.rows[0].year);
    }
    if (matrices.calendar.rows.length > 0 && selectedCalYear === null) {
      setSelectedCalYear(matrices.calendar.rows[0].year);
    }
  }, [matrices, selectedCycleYear, selectedCalYear]);

  const currentYear = new Date().getFullYear();
  const cycleRangeText = `${MONTH_ABBR[cycleStartMonth]} → ${MONTH_ABBR[cycleMonthNumbers[11]]}`;

  const renderMatrixTable = (
    title: string,
    subtitle: string,
    firstColHeader: string,
    headers: { slot: number; month: number; label: string; isNextYear?: boolean }[],
    matrix: { rows: MatrixRow[]; slotTotals: number[]; grandTotal: number },
    selectedYear: number | null,
    onSelectYear: (yr: number) => void,
    headerExtra?: React.ReactNode
  ) => {
    const selectedIdx = matrix.rows.findIndex((r) => r.year === selectedYear);

    return (
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-xs overflow-hidden">
        {/* Cabeçalho do Quadro */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 px-4 py-2.5 border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40">
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white">{title}</h2>
            <span className="text-xs text-slate-500 dark:text-slate-400">• {subtitle}</span>
          </div>
          {headerExtra && <div className="flex items-center gap-2 shrink-0">{headerExtra}</div>}
        </div>

        {/* Grade Estilo Planilha Excel */}
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead className="bg-slate-100 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700">
              <tr>
                <th className="sticky left-0 z-20 min-w-[116px] bg-slate-100 dark:bg-slate-800 px-3 py-2 text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200 border-r border-slate-200 dark:border-slate-700">
                  {firstColHeader}
                </th>
                <th className="min-w-[138px] px-3 py-2 text-right text-xs font-bold uppercase tracking-wider text-indigo-800 dark:text-indigo-200 bg-indigo-50/90 dark:bg-indigo-950/60 border-r border-slate-200 dark:border-slate-700 whitespace-nowrap">
                  TOTAL
                </th>
                {headers.map((h) => (
                  <th
                    key={h.slot}
                    className={`min-w-[116px] px-2.5 py-2 text-right text-xs font-bold uppercase tracking-wider border-r border-slate-200/70 dark:border-slate-700/70 whitespace-nowrap ${
                      h.isNextYear
                        ? 'bg-amber-50/60 dark:bg-amber-950/25 text-amber-900 dark:text-amber-200'
                        : 'text-slate-700 dark:text-slate-200'
                    }`}
                    title={
                      h.isNextYear
                        ? `${MONTH_FULL[h.month]} do ano seguinte (fechamento dos 12 meses do ciclo)`
                        : MONTH_FULL[h.month]
                    }
                  >
                    {h.label}
                  </th>
                ))}
                {showAvgCol && (
                  <th className="min-w-[122px] px-2.5 py-2 text-right text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200 bg-slate-100/90 dark:bg-slate-800/90 border-r border-slate-200/70 dark:border-slate-700/70 whitespace-nowrap">
                    Média/Mês
                  </th>
                )}
                {showYoyCol && (
                  <th
                    className="min-w-[106px] px-2.5 py-2 text-right text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200 whitespace-nowrap"
                    title="Variação % comparando exatamente os mesmos meses realizados frente ao período anterior"
                  >
                    Var. YoY
                  </th>
                )}
              </tr>
            </thead>

            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80 text-[13px]">
              {matrix.rows.map((row, idx) => {
                const isSelected = row.year === selectedYear;
                const rowBg = isSelected
                  ? 'bg-indigo-50/90 dark:bg-indigo-950/50'
                  : idx % 2 === 1
                    ? 'bg-slate-50/50 dark:bg-slate-900/40'
                    : 'bg-white dark:bg-slate-900';

                return (
                  <tr
                    key={row.year}
                    onClick={() => onSelectYear(row.year)}
                    className={`${rowBg} hover:bg-indigo-50/60 dark:hover:bg-indigo-950/30 transition-colors cursor-pointer`}
                  >
                    {/* Ano / Ciclo */}
                    <td
                      className={`sticky left-0 z-10 px-3 py-2 border-r border-slate-200 dark:border-slate-700 whitespace-nowrap ${
                        isSelected
                          ? 'bg-indigo-50 dark:bg-indigo-950/80'
                          : idx % 2 === 1
                            ? 'bg-slate-50 dark:bg-slate-900'
                            : 'bg-white dark:bg-slate-900'
                      }`}
                    >
                      <div className="font-mono font-bold text-slate-900 dark:text-white leading-tight">
                        {row.label}
                      </div>
                      <div className="text-xs text-slate-500 dark:text-slate-400 leading-tight">
                        {row.subLabel}
                      </div>
                    </td>

                    {/* TOTAL */}
                    <td className="px-3 py-2 text-right font-mono font-bold text-indigo-900 dark:text-indigo-200 bg-indigo-50/35 dark:bg-indigo-950/20 border-r border-slate-200 dark:border-slate-700 whitespace-nowrap">
                      {formatMetric(row.total, metric)}
                    </td>

                    {/* 12 Meses Sequenciais */}
                    {row.slots.map((val, sIdx) => {
                      const hasVal = val !== null && Math.abs(val) > 0.005;
                      const isNeg = val !== null && val < -0.005;
                      return (
                        <td
                          key={sIdx}
                          className={`px-2.5 py-2 text-right font-mono whitespace-nowrap border-r border-slate-100 dark:border-slate-800/80 ${
                            isNeg
                              ? 'text-rose-600 dark:text-rose-400'
                              : !hasVal
                                ? 'text-slate-300 dark:text-slate-700'
                                : 'text-slate-800 dark:text-slate-100'
                          }`}
                        >
                          {hasVal ? formatMetric(val!, metric) : '—'}
                        </td>
                      );
                    })}

                    {/* Média Mensal */}
                    {showAvgCol && (
                      <td className="px-2.5 py-2 text-right font-mono text-slate-600 dark:text-slate-300 bg-slate-50/60 dark:bg-slate-800/30 border-r border-slate-100 dark:border-slate-800/80 whitespace-nowrap">
                        {formatMetric(row.avgMonthly, metric)}
                      </td>
                    )}

                    {/* Variação YoY (Mesmo Período) */}
                    {showYoyCol && (
                      <td
                        className="px-2.5 py-2 text-right font-mono font-semibold whitespace-nowrap"
                        title={
                          row.yoyPct !== null
                            ? `Comparado aos mesmos ${row.yoyComparableMonths} meses de ${row.year - 1}`
                            : 'Sem período anterior para comparação'
                        }
                      >
                        {row.yoyPct === null ? (
                          <span className="text-slate-300 dark:text-slate-700">—</span>
                        ) : (
                          <span
                            className={`inline-flex items-center justify-end gap-0.5 ${
                              row.yoyPct >= 0
                                ? 'text-emerald-600 dark:text-emerald-400'
                                : 'text-rose-600 dark:text-rose-400'
                            }`}
                          >
                            {row.yoyPct >= 0 ? (
                              <TrendingUp className="w-3.5 h-3.5" />
                            ) : (
                              <TrendingDown className="w-3.5 h-3.5" />
                            )}
                            {row.yoyPct >= 0 ? '+' : ''}
                            {row.yoyPct.toFixed(1)}%
                          </span>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>

            {/* Rodapé TOTAL GERAL */}
            <tfoot className="bg-slate-100 dark:bg-slate-800 border-t-2 border-slate-300 dark:border-slate-600 text-[13px] font-bold">
              <tr>
                <td className="sticky left-0 z-20 bg-slate-100 dark:bg-slate-800 px-3 py-2 text-xs uppercase tracking-wider text-slate-900 dark:text-white border-r border-slate-300 dark:border-slate-600 whitespace-nowrap">
                  TOTAL ({matrix.rows.length})
                </td>
                <td className="px-3 py-2 text-right font-mono text-indigo-950 dark:text-indigo-100 bg-indigo-100/80 dark:bg-indigo-950/70 border-r border-slate-300 dark:border-slate-600 whitespace-nowrap">
                  {formatMetric(matrix.grandTotal, metric)}
                </td>
                {matrix.slotTotals.map((st, sIdx) => (
                  <td
                    key={sIdx}
                    className="px-2.5 py-2 text-right font-mono text-slate-900 dark:text-white border-r border-slate-200 dark:border-slate-700 whitespace-nowrap"
                  >
                    {Math.abs(st) > 0.005 ? formatMetric(st, metric) : '—'}
                  </td>
                ))}
                {showAvgCol && (
                  <td className="px-2.5 py-2 text-right font-mono text-slate-700 dark:text-slate-200 border-r border-slate-200 dark:border-slate-700 whitespace-nowrap">
                    {matrix.rows.length > 0
                      ? formatMetric(matrix.grandTotal / matrix.rows.length, metric)
                      : '—'}
                  </td>
                )}
                {showYoyCol && (
                  <td className="px-2.5 py-2 text-right font-mono text-slate-400 whitespace-nowrap">
                    —
                  </td>
                )}
              </tr>
            </tfoot>
          </table>
        </div>

        {/* Barra de registro inferior estilo DBM */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-1.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-950/50 text-xs text-slate-500 dark:text-slate-400">
          <span className="font-mono font-semibold text-slate-700 dark:text-slate-300">
            Registro {selectedIdx >= 0 ? selectedIdx + 1 : 0} de {matrix.rows.length}
          </span>
          <span>
            {metric === 'value' ? 'Valores em R$ (Líquido: Vendas − Devoluções)' : 'Quantidades em Exemplares Líquidos'}
          </span>
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-3 pb-10">
      {/* Barra de Atalhos Fixos DBM */}
      <DbmPinnedNavBar />

      {/* ── Cabeçalho Operacional & Ações Principais ─────────────────────────── */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-xs">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="space-y-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex items-center rounded-xl bg-slate-100 dark:bg-slate-800 p-0.5 text-xs font-semibold">
                <Link
                  href="/dbm/reports/sales"
                  className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white transition-colors"
                >
                  <BarChart3 className="w-3.5 h-3.5" />
                  Análise Acumulada
                </Link>
                <span className="inline-flex items-center gap-1.5 rounded-lg bg-white dark:bg-slate-900 px-2.5 py-1 text-indigo-700 dark:text-indigo-300 shadow-2xs">
                  <CalendarRange className="w-3.5 h-3.5" />
                  Vendas Anuais (Ciclos)
                </span>
              </div>
              <span className="inline-flex items-center gap-1 rounded-lg bg-sky-50 dark:bg-sky-950/50 border border-sky-200/70 dark:border-sky-800/60 px-2.5 py-0.5 text-xs font-semibold text-sky-700 dark:text-sky-300">
                <Snowflake className="w-3.5 h-3.5" />
                {data ? `${data.frozen_months_count} meses congelados` : 'Carregando...'}
              </span>
              {data?.last_synced_at && (
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  Atualizado em: <strong className="text-slate-700 dark:text-slate-200">{formatSyncDate(data.last_synced_at)}</strong>
                </span>
              )}
            </div>
            <h1 className="text-lg sm:text-xl font-bold tracking-tight text-slate-900 dark:text-white">
              Vendas Anuais — Ciclos ({cycleRangeText}) & Ano Civil
            </h1>
            <p className="text-xs sm:text-[13px] text-slate-500 dark:text-slate-400">
              Comparativo mensal sequencial em ciclos de 12 meses (padrão Julho → Junho) e visão consolidada por Ano Civil (Jan → Dez).
            </p>
          </div>

          {/* Ações Principais */}
          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <div className="relative inline-flex rounded-xl shadow-xs" ref={syncMenuRef}>
              <button
                type="button"
                disabled={syncing}
                onClick={() => handleSyncHorus('RECENT')}
                className="inline-flex items-center gap-2 rounded-l-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 px-3.5 py-2 text-[13px] font-semibold text-white transition-colors cursor-pointer"
                title="Atualiza mês atual e mês anterior do Horus SQL mantendo meses fechados congelados"
              >
                <RefreshCw className={`w-4 h-4 ${syncing ? 'animate-spin' : ''}`} />
                <span>{syncing ? 'Sincronizando...' : 'Atualizar Recentes'}</span>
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
                  <button
                    type="button"
                    onClick={() => handleSyncHorus('RECENT')}
                    className="w-full text-left px-3 py-2 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-start gap-2.5 cursor-pointer"
                  >
                    <RefreshCw className="w-4 h-4 text-indigo-600 mt-0.5 shrink-0" />
                    <div>
                      <div className="font-semibold text-slate-900 dark:text-white">Meses Abertos (Rápido)</div>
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
                  <div className="my-1 border-t border-slate-100 dark:border-slate-800" />
                  <button
                    type="button"
                    onClick={() => handleSyncHorus('FULL')}
                    className="w-full text-left px-3 py-2 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-start gap-2.5 cursor-pointer"
                  >
                    <Database className="w-4 h-4 text-emerald-600 mt-0.5 shrink-0" />
                    <div>
                      <div className="font-semibold text-slate-900 dark:text-white">Recalcular Histórico (2021+)</div>
                      <div className="text-xs text-slate-500">Reconstroi 2021 até hoje e congela fechados</div>
                    </div>
                  </button>
                </div>
              )}
            </div>

            <button
              type="button"
              disabled={exporting || !data || data.records.length === 0}
              onClick={handleExportExcel}
              className="inline-flex items-center gap-2 rounded-xl border border-emerald-600/30 bg-emerald-50 hover:bg-emerald-100 dark:bg-emerald-950/40 dark:hover:bg-emerald-950/70 disabled:opacity-50 px-3.5 py-2 text-[13px] font-semibold text-emerald-800 dark:text-emerald-300 transition-colors cursor-pointer"
              title="Exporta Excel completo com 4 abas: Ciclos (R$ e Qtde) e Ano Civil (R$ e Qtde)"
            >
              <FileSpreadsheet className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
              <span>{exporting ? 'Gerando Excel...' : 'Exportar Excel'}</span>
            </button>
          </div>
        </div>
      </div>

      {/* ── Barra de Controles de 1 Clique (Vendas/Livros + Filtros) ─────────── */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3">
            {/* Abas Vendas (R$) | Livros (Qtde) — igual ao HistoricoVdsAnual */}
            <div className="inline-flex rounded-xl bg-slate-100 dark:bg-slate-800 p-1">
              <button
                type="button"
                onClick={() => setMetric('value')}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-[13px] font-semibold transition-all cursor-pointer ${
                  metric === 'value'
                    ? 'bg-white dark:bg-slate-900 text-emerald-700 dark:text-emerald-300 shadow-xs'
                    : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                <DollarSign className="w-3.5 h-3.5" />
                <span>Vendas (R$)</span>
              </button>
              <button
                type="button"
                onClick={() => setMetric('qty')}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-[13px] font-semibold transition-all cursor-pointer ${
                  metric === 'qty'
                    ? 'bg-white dark:bg-slate-900 text-indigo-700 dark:text-indigo-300 shadow-xs'
                    : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                <BookOpen className="w-3.5 h-3.5" />
                <span>Livros (Qtde)</span>
              </button>
            </div>

            {/* Filtro opcional de Grupo */}
            <div className="flex items-center gap-1.5">
              <Filter className="w-3.5 h-3.5 text-slate-400" />
              <select
                value={groupFilter}
                onChange={(e) => setGroupFilter(e.target.value)}
                className="max-w-[220px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-[13px] font-medium text-slate-700 dark:text-slate-200 focus:border-indigo-500 focus:outline-none cursor-pointer"
              >
                <option value="ALL">Todos os Grupos (Geral)</option>
                {filterOptions.groups.map((g) => (
                  <option key={g} value={g}>
                    {g}
                  </option>
                ))}
              </select>
            </div>

            {/* Filtro opcional de SicCode */}
            <select
              value={segmentFilter}
              onChange={(e) => setSegmentFilter(e.target.value)}
              className="max-w-[200px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-[13px] font-medium text-slate-700 dark:text-slate-200 focus:border-indigo-500 focus:outline-none cursor-pointer"
            >
              <option value="ALL">Todos os SicCodes</option>
              {filterOptions.segments.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>

            {(groupFilter !== 'ALL' || segmentFilter !== 'ALL') && (
              <button
                type="button"
                onClick={() => {
                  setGroupFilter('ALL');
                  setSegmentFilter('ALL');
                }}
                className="inline-flex items-center gap-1 rounded-lg bg-rose-50 dark:bg-rose-950/40 px-2.5 py-1.5 text-xs font-semibold text-rose-700 dark:text-rose-300 hover:bg-rose-100 cursor-pointer"
              >
                <X className="w-3.5 h-3.5" />
                Limpar filtros
              </button>
            )}
          </div>

          {/* Toggles de Colunas Auxiliares */}
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setShowAvgCol((v) => !v)}
              className={`rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors cursor-pointer ${
                showAvgCol
                  ? 'border-indigo-200 bg-indigo-50 text-indigo-700 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300'
                  : 'border-slate-200 bg-white text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400'
              }`}
            >
              Média/Mês
            </button>
            <button
              type="button"
              onClick={() => setShowYoyCol((v) => !v)}
              className={`rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors cursor-pointer ${
                showYoyCol
                  ? 'border-indigo-200 bg-indigo-50 text-indigo-700 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300'
                  : 'border-slate-200 bg-white text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400'
              }`}
            >
              Var. YoY
            </button>
          </div>
        </div>
      </div>

      {/* ── Conteúdo: 2 Quadros Empilhados (Ciclos Jul→Jun + Ano Civil Jan→Dez) ── */}
      {loading ? (
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col items-center justify-center py-20 gap-3 text-slate-500 dark:text-slate-400">
          <RefreshCw className="w-7 h-7 animate-spin text-indigo-600" />
          <p className="text-sm font-medium">Carregando comparativo anual por ciclos...</p>
        </div>
      ) : errorMsg ? (
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col items-center justify-center py-16 px-4 text-center gap-2">
          <AlertCircle className="w-8 h-8 text-rose-500" />
          <p className="text-sm font-semibold text-slate-800 dark:text-slate-200">{errorMsg}</p>
        </div>
      ) : (
        <div className="space-y-4">
          {/* QUADRO 1: CICLOS DE 12 MESES SEQUENCIAIS (Padrão Julho -> Junho) */}
          {renderMatrixTable(
            `Quadro 1 — Ciclos Anuais (${cycleRangeText})`,
            '12 meses sequenciais fechando o ciclo completo',
            'Ciclo',
            cycleColHeaders,
            matrices.cycle,
            selectedCycleYear,
            setSelectedCycleYear,
            <div className="flex items-center gap-1.5 text-xs">
              <span className="font-semibold text-slate-500 dark:text-slate-400">Início do ciclo:</span>
              <select
                value={cycleStartMonth}
                onChange={(e) => setCycleStartMonth(Number(e.target.value))}
                className="rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-xs font-semibold text-slate-700 dark:text-slate-200 focus:border-indigo-500 focus:outline-none cursor-pointer"
                title="Padrão oficial: Julho (01_Jul até 12_Jun). Altere se desejar simular outro mês de corte."
              >
                {MONTH_FULL.slice(1).map((mName, idx) => {
                  const mNum = idx + 1;
                  const endNum = ((mNum - 2 + 12) % 12) + 1;
                  return (
                    <option key={mNum} value={mNum}>
                      {mName} ({MONTH_ABBR[mNum]} → {MONTH_ABBR[endNum]}){mNum === 7 ? ' • Padrão' : ''}
                    </option>
                  );
                })}
              </select>
            </div>
          )}

          {/* QUADRO 2: ANO CIVIL (JANEIRO A DEZEMBRO) */}
          {renderMatrixTable(
            'Quadro 2 — Ano Civil (Janeiro a Dezembro)',
            'Visão mensal tradicional de 1 a 12 por ano calendário',
            'Ano',
            calendarColHeaders,
            matrices.calendar,
            selectedCalYear,
            setSelectedCalYear,
            <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 dark:text-emerald-400">
              <CheckCircle2 className="w-3.5 h-3.5" />
              Mesma base congelada PostgreSQL
            </span>
          )}
        </div>
      )}
    </div>
  );
}
