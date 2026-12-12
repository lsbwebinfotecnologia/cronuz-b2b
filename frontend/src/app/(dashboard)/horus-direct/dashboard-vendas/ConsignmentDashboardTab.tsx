'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Award,
  BarChart3,
  BookOpen,
  Building2,
  Calendar,
  ClipboardList,
  Clock,
  FileSpreadsheet,
  Filter,
  Loader2,
  Package,
  RefreshCw,
  Search,
  Ticket,
  Users,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import * as XLSX from 'xlsx';
import { getToken } from '@/lib/auth';
import {
  ConsignmentContractType,
  ConsignmentDashboardOverview,
  ConsignmentPermissions,
  fmtBRL,
  fmtCompactBRL,
  fmtDateBR,
  fmtInt,
  fmtPct,
} from './types';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

type ConsigSubTab = 'partners' | 'recent' | 'items';
type PartnerSortKey = 'value_desc' | 'qty_desc' | 'count_desc' | 'open_desc' | 'turnover_desc' | 'idle_desc';
type ConsigRangePreset = 'dash_period' | '90d' | '180d' | '365d';

interface ConsignmentDashboardTabProps {
  permissions: ConsignmentPermissions;
  companyId?: number | null;
  todayIso: string;
  dashDateFrom: string;
  dashDateTo: string;
  branchIds: number[];
  editoraFilter: string;
  generoFilter?: string;
  itemQuery: string;
}

function shiftDaysIso(baseIso: string, deltaDays: number): string {
  const [y, m, d] = baseIso.split('-').map(Number);
  const dt = new Date(y, (m || 1) - 1, d || 1);
  dt.setDate(dt.getDate() + deltaDays);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`;
}

function getFinBadge(status: string, label: string) {
  switch (status) {
    case 'PAGO':
    case 'RECEBIDO':
      return {
        label,
        cls: 'bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/30',
      };
    case 'VENCIDO':
      return {
        label,
        cls: 'bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30',
      };
    case 'PARCIAL':
      return {
        label,
        cls: 'bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/30',
      };
    case 'ABERTO':
      return {
        label,
        cls: 'bg-sky-100 text-sky-800 border-sky-200 dark:bg-sky-500/15 dark:text-sky-300 dark:border-sky-500/30',
      };
    default:
      return {
        label,
        cls: 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700',
      };
  }
}

export function ConsignmentDashboardTab({
  permissions,
  companyId,
  todayIso,
  dashDateFrom,
  dashDateTo,
  branchIds,
  editoraFilter,
  generoFilter = '',
  itemQuery,
}: ConsignmentDashboardTabProps) {
  const availableTypes = useMemo(() => {
    const arr: { id: ConsignmentContractType; label: string; short: string; icon: any }[] = [];
    if (permissions.can_fornecedores) {
      arr.push({ id: 'C', label: 'Fornecedores (Compra)', short: 'Fornecedores', icon: Building2 });
    }
    if (permissions.can_clientes) {
      arr.push({ id: 'V', label: 'Clientes (Venda)', short: 'Clientes', icon: Users });
    }
    if (permissions.can_exposicao) {
      arr.push({ id: 'E', label: 'Feiras & Eventos (Exposição)', short: 'Exposição / Eventos', icon: Ticket });
    }
    return arr;
  }, [permissions]);

  const [contractType, setContractType] = useState<ConsignmentContractType>(
    permissions.default_contract_type || 'C'
  );
  const [rangePreset, setRangePreset] = useState<ConsigRangePreset>('90d');
  const [sortBy, setSortBy] = useState<'value' | 'quantity'>('value');
  const [subTab, setSubTab] = useState<ConsigSubTab>('partners');
  const [partnerSort, setPartnerSort] = useState<PartnerSortKey>('value_desc');
  const [selectedPartner, setSelectedPartner] = useState<{ cod: number; nome: string } | null>(null);
  const [partnerSearch, setPartnerSearch] = useState('');
  const [itemSearch, setItemSearch] = useState('');
  const [selectedMonthIdx, setSelectedMonthIdx] = useState<number | null>(null);

  const [data, setData] = useState<ConsignmentDashboardOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Garante que o contractType ativo é sempre permitido
  useEffect(() => {
    if (availableTypes.length > 0 && !availableTypes.some((t) => t.id === contractType)) {
      setContractType(availableTypes[0].id);
      setSelectedPartner(null);
    }
  }, [availableTypes, contractType]);

  const effectiveRange = useMemo(() => {
    if (rangePreset === 'dash_period') {
      return { from: dashDateFrom, to: dashDateTo };
    }
    if (rangePreset === '180d') {
      return { from: shiftDaysIso(todayIso, -179), to: todayIso };
    }
    if (rangePreset === '365d') {
      return { from: shiftDaysIso(todayIso, -364), to: todayIso };
    }
    return { from: shiftDaysIso(todayIso, -89), to: todayIso };
  }, [rangePreset, dashDateFrom, dashDateTo, todayIso]);

  const fetchConsignment = useCallback(
    async (forceRefresh = false) => {
      if (!availableTypes.length) return;
      setLoading(true);
      setErrorMsg(null);
      try {
        const token = getToken();
        const qs = new URLSearchParams({
          contract_type: contractType,
          date_from: effectiveRange.from,
          date_to: effectiveRange.to,
          sort_by: sortBy,
          top_limit: '60',
        });
        if (companyId) qs.set('company_id', String(companyId));
        if (branchIds.length > 0) qs.set('branch_ids', branchIds.join(','));
        if (selectedPartner) qs.set('partner_cod', String(selectedPartner.cod));
        if (editoraFilter.trim()) qs.set('editora', editoraFilter.trim());
        if (generoFilter.trim()) qs.set('genero', generoFilter.trim());
        if (itemQuery.trim()) qs.set('item_query', itemQuery.trim());
        if (forceRefresh) qs.set('force_refresh', 'true');

        const res = await fetch(
          `${API_URL}/horus-direct/sales-dashboard/consignment-overview?${qs.toString()}`,
          { headers: { Authorization: `Bearer ${token}` } }
        );
        const json = await res.json();
        if (!res.ok) {
          throw new Error(json?.detail || 'Erro ao consultar acertos de consignação no Horus.');
        }
        setData(json);
        setSelectedMonthIdx(null);
      } catch (err: any) {
        const msg = err?.message || 'Erro de conexão com o Horus Direct.';
        setErrorMsg(msg);
        toast.error(msg);
      } finally {
        setLoading(false);
      }
    },
    [
      availableTypes.length,
      contractType,
      effectiveRange.from,
      effectiveRange.to,
      companyId,
      branchIds,
      selectedPartner,
      editoraFilter,
      generoFilter,
      itemQuery,
      sortBy,
    ]
  );

  useEffect(() => {
    fetchConsignment(false);
  }, [fetchConsignment]);

  const sortedPartners = useMemo(() => {
    const q = partnerSearch.trim().toLowerCase();
    let list = [...(data?.by_partner || [])];
    if (q) {
      list = list.filter(
        (p) => p.nome.toLowerCase().includes(q) || p.documento.toLowerCase().includes(q)
      );
    }
    list.sort((a, b) => {
      switch (partnerSort) {
        case 'qty_desc':
          return b.qtd_exemplares - a.qtd_exemplares || b.valor_acertado - a.valor_acertado;
        case 'count_desc':
          return b.qtd_acertos - a.qtd_acertos || b.valor_acertado - a.valor_acertado;
        case 'open_desc':
          return b.saldo_consignado_aberto_valor - a.saldo_consignado_aberto_valor;
        case 'turnover_desc':
          return (b.taxa_giro_pct ?? -1) - (a.taxa_giro_pct ?? -1);
        case 'idle_desc':
          return (b.dias_sem_acerto ?? -1) - (a.dias_sem_acerto ?? -1);
        default:
          return b.valor_acertado - a.valor_acertado || b.saldo_consignado_aberto_valor - a.saldo_consignado_aberto_valor;
      }
    });
    return list;
  }, [data?.by_partner, partnerSearch, partnerSort]);

  const filteredItems = useMemo(() => {
    const q = itemSearch.trim().toLowerCase();
    const list = data?.by_item || [];
    if (!q) return list;
    return list.filter(
      (i) =>
        i.titulo.toLowerCase().includes(q) ||
        i.isbn.toLowerCase().includes(q) ||
        i.editora.toLowerCase().includes(q) ||
        i.parceiro_principal.toLowerCase().includes(q)
    );
  }, [data?.by_item, itemSearch]);

  const maxMonthlyVal = useMemo(() => {
    const vals = (data?.monthly_series || []).map((m) => m.valor_acertado);
    return Math.max(1, ...vals);
  }, [data?.monthly_series]);

  const activeMonth = useMemo(() => {
    const arr = data?.monthly_series || [];
    if (!arr.length) return null;
    if (selectedMonthIdx !== null && arr[selectedMonthIdx]) return arr[selectedMonthIdx];
    return arr[arr.length - 1];
  }, [data?.monthly_series, selectedMonthIdx]);

  const handleExportExcel = () => {
    if (!data) return;
    const wb = XLSX.utils.book_new();
    const pLabel = data.partner_label;

    XLSX.utils.book_append_sheet(
      wb,
      XLSX.utils.json_to_sheet(
        data.by_partner.map((p, i) => ({
          '#': i + 1,
          [pLabel]: p.nome,
          Documento: p.documento,
          'Valor Acertado (R$)': p.valor_acertado,
          'Share (%)': p.share_pct,
          'Qtd Acertos': p.qtd_acertos,
          'Exemplares Acertados': p.qtd_exemplares,
          'Ticket Médio Acerto (R$)': p.ticket_medio_acerto,
          'Desconto Médio (%)': p.desconto_medio_pct,
          'Último Acerto': p.ultimo_acerto_data || '',
          'Dias sem Acerto': p.dias_sem_acerto ?? '',
          'Contratos Ativos': p.qtd_contratos_ativos,
          'Saldo Consig. Aberto (Ex.)': p.saldo_consignado_aberto_qtd,
          'Saldo Consig. Aberto (R$)': p.saldo_consignado_aberto_valor,
          'Taxa de Giro (%)': p.taxa_giro_pct ?? '',
          [`${data.fin_paid_label} (R$)`]: p.valor_pago_recebido,
          'Em Aberto (R$)': p.valor_aberto,
          'Vencido (R$)': p.valor_vencido,
        }))
      ),
      data.partners_plural.slice(0, 31)
    );

    XLSX.utils.book_append_sheet(
      wb,
      XLSX.utils.json_to_sheet(
        data.recent_settlements.map((s) => ({
          Data: s.data_acerto,
          'Nº NF': s.nro_nf,
          Contrato: s.cod_ctr || '',
          'Evento / Descrição': s.desc_ctr || '',
          Filial: s.filial_nome,
          [pLabel]: s.parceiro_nome,
          Exemplares: s.qtd_exemplares,
          'Valor NF (R$)': s.valor_nf,
          Financeiro: s.status_financeiro_label,
        }))
      ),
      'Ultimos Acertos'
    );

    XLSX.utils.book_append_sheet(
      wb,
      XLSX.utils.json_to_sheet(
        data.by_item.map((it, i) => ({
          '#': i + 1,
          ISBN: it.isbn,
          Título: it.titulo,
          Editora: it.editora,
          [pLabel]: it.parceiro_principal,
          'Qtd Acertada': it.qtd_acertada,
          'Valor Acertado (R$)': it.valor_acertado,
          'Preço Médio (R$)': it.preco_medio,
          'Desconto (%)': it.desconto_pct,
          'Saldo Consig. Aberto': it.saldo_consignado_aberto,
        }))
      ),
      'Itens Mais Acertados'
    );

    XLSX.writeFile(
      wb,
      `Dashboard_Consignacao_${contractType}_${effectiveRange.from}_a_${effectiveRange.to}.xlsx`
    );
    toast.success('Planilha de consignação exportada!');
  };

  if (!availableTypes.length) {
    return null;
  }

  return (
    <div className="space-y-4">
      {/* Barra de Controle: Tipo de Contrato (C / V / E) + Janela de Análise */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 md:p-4 shadow-sm space-y-3">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          {/* Seletor de Tipo de Contrato Horus */}
          <div className="flex items-center gap-1.5 overflow-x-auto pb-1 lg:pb-0 no-scrollbar">
            {availableTypes.map((t) => {
              const Icon = t.icon;
              const active = contractType === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => {
                    setContractType(t.id);
                    setSelectedPartner(null);
                  }}
                  className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-xl text-[13px] font-bold whitespace-nowrap transition-colors cursor-pointer ${
                    active
                      ? t.id === 'C'
                        ? 'bg-indigo-600 text-white shadow-sm'
                        : t.id === 'V'
                        ? 'bg-violet-600 text-white shadow-sm'
                        : 'bg-amber-600 text-white shadow-sm'
                      : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200/80 dark:hover:bg-slate-700'
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  <span>{t.label}</span>
                </button>
              );
            })}
          </div>

          {/* Janela de tempo + ordenação Valor/Qtd + ações */}
          <div className="flex items-center gap-1.5 flex-wrap">
            <div className="inline-flex rounded-xl bg-slate-100 dark:bg-slate-800 p-0.5 border border-slate-200 dark:border-slate-700">
              <button
                type="button"
                onClick={() => {
                  setSortBy('value');
                  setPartnerSort('value_desc');
                }}
                className={`px-2.5 py-1 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                  sortBy === 'value'
                    ? 'bg-white dark:bg-slate-700 text-indigo-700 dark:text-indigo-300 shadow-xs'
                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                R$ Valor
              </button>
              <button
                type="button"
                onClick={() => {
                  setSortBy('quantity');
                  setPartnerSort('qty_desc');
                }}
                className={`px-2.5 py-1 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                  sortBy === 'quantity'
                    ? 'bg-white dark:bg-slate-700 text-indigo-700 dark:text-indigo-300 shadow-xs'
                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                Qtd Ex.
              </button>
            </div>

            {(
              [
                { id: 'dash_period', label: 'Período da Dash' },
                { id: '90d', label: '90 dias' },
                { id: '180d', label: '6 meses' },
                { id: '365d', label: '12 meses' },
              ] as { id: ConsigRangePreset; label: string }[]
            ).map((rp) => (
              <button
                key={rp.id}
                type="button"
                onClick={() => setRangePreset(rp.id)}
                className={`px-2.5 py-1.5 rounded-xl text-xs font-semibold transition-colors cursor-pointer ${
                  rangePreset === rp.id
                    ? 'bg-slate-900 dark:bg-indigo-500 text-white'
                    : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'
                }`}
              >
                {rp.label}
              </button>
            ))}

            <button
              type="button"
              onClick={handleExportExcel}
              disabled={!data || loading}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 cursor-pointer disabled:opacity-50"
            >
              <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-600" />
              Excel
            </button>

            <button
              type="button"
              onClick={() => fetchConsignment(true)}
              disabled={loading}
              className="p-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-50 cursor-pointer disabled:opacity-50"
              title="Atualizar dados de consignação"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin text-indigo-600' : ''}`} />
            </button>
          </div>
        </div>

        {/* Chip de parceiro filtrado */}
        {selectedPartner && (
          <div className="flex items-center gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
            <span className="text-xs font-semibold text-slate-500 flex items-center gap-1">
              <Filter className="w-3.5 h-3.5" /> Filtrando {data?.partner_label || 'parceiro'}:
            </span>
            <button
              type="button"
              onClick={() => setSelectedPartner(null)}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-indigo-100 dark:bg-indigo-500/20 text-indigo-800 dark:text-indigo-200 text-xs font-bold cursor-pointer"
            >
              {selectedPartner.nome}
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}
      </div>

      {errorMsg && (
        <div className="rounded-2xl border border-rose-200 dark:border-rose-500/30 bg-rose-50 dark:bg-rose-950/30 p-4 flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-rose-600 dark:text-rose-400 shrink-0 mt-0.5" />
          <div>
            <p className="text-sm font-bold text-rose-900 dark:text-rose-200">
              Erro ao consultar acertos de consignação
            </p>
            <p className="text-[13px] text-rose-800 dark:text-rose-300 mt-0.5">{errorMsg}</p>
          </div>
        </div>
      )}

      {loading && !data ? (
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-12 flex flex-col items-center justify-center gap-2.5">
          <Loader2 className="w-7 h-7 animate-spin text-indigo-600" />
          <p className="text-sm font-semibold text-slate-600 dark:text-slate-300">
            Consultando acertos e contratos de consignação no Horus...
          </p>
        </div>
      ) : data ? (
        <>
          {/* Card Destaque: Melhor Fornecedor / Melhor Cliente / Maior Evento */}
          {data.kpis.melhor_parceiro && !selectedPartner && (
            <button
              type="button"
              onClick={() =>
                setSelectedPartner({
                  cod: data.kpis.melhor_parceiro!.cod_parceiro,
                  nome: data.kpis.melhor_parceiro!.nome,
                })
              }
              className="w-full text-left rounded-2xl border border-amber-200 dark:border-amber-500/30 bg-gradient-to-r from-amber-50/90 via-white to-indigo-50/50 dark:from-amber-950/30 dark:via-slate-900 dark:to-indigo-950/20 p-4 shadow-sm hover:shadow-md transition-all cursor-pointer"
            >
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-start gap-3">
                  <div className="w-10 h-10 rounded-xl bg-amber-100 dark:bg-amber-500/20 text-amber-700 dark:text-amber-300 flex items-center justify-center shrink-0">
                    <Award className="w-5 h-5" />
                  </div>
                  <div>
                    <span className="text-xs font-bold uppercase tracking-wide text-amber-800 dark:text-amber-300">
                      Destaque #1 · Melhor {data.partner_label} ({fmtDateBR(data.period.date_from)} a{' '}
                      {fmtDateBR(data.period.date_to)})
                    </span>
                    <h3 className="text-base md:text-lg font-bold text-slate-900 dark:text-white mt-0.5">
                      {data.kpis.melhor_parceiro.nome}
                    </h3>
                    <p className="text-xs text-slate-600 dark:text-slate-300 mt-0.5">
                      {fmtInt(data.kpis.melhor_parceiro.qtd_acertos)} acertos ·{' '}
                      {fmtInt(data.kpis.melhor_parceiro.qtd_exemplares)} exemplares ·{' '}
                      Share {fmtPct(data.kpis.melhor_parceiro.share_pct, 1)}
                      {data.kpis.melhor_parceiro.taxa_giro_pct !== null
                        ? ` · Giro ${fmtPct(data.kpis.melhor_parceiro.taxa_giro_pct, 1)}`
                        : ''}
                      {data.kpis.melhor_parceiro.ultimo_acerto_data
                        ? ` · Últ. acerto ${fmtDateBR(data.kpis.melhor_parceiro.ultimo_acerto_data)}`
                        : ''}
                    </p>
                  </div>
                </div>
                <div className="text-left sm:text-right">
                  <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                    Total Acertado
                  </p>
                  <p className="text-xl font-bold text-indigo-700 dark:text-indigo-300">
                    {fmtBRL(data.kpis.melhor_parceiro.valor_acertado)}
                  </p>
                  <span className="text-xs font-semibold text-indigo-600 dark:text-indigo-400">
                    Toque para filtrar detalhes →
                  </span>
                </div>
              </div>
            </button>
          )}

          {/* Grid de 5 KPIs */}
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-sm">
              <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                Total Acertado
              </span>
              <p className="text-lg md:text-xl font-bold text-slate-900 dark:text-white mt-1">
                {fmtCompactBRL(data.kpis.valor_acertado)}
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                Ticket/acerto: {fmtCompactBRL(data.kpis.ticket_medio_acerto)}
              </p>
            </div>

            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-sm">
              <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                Acertos &amp; Exemplares
              </span>
              <p className="text-lg md:text-xl font-bold text-slate-900 dark:text-white mt-1">
                {fmtInt(data.kpis.qtd_acertos)} NFs
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                {fmtInt(data.kpis.qtd_exemplares)} ex. · Desc. {fmtPct(data.kpis.desconto_medio_pct, 1)}
              </p>
            </div>

            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-sm">
              <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                Saldo Consig. Aberto
              </span>
              <p className="text-lg md:text-xl font-bold text-indigo-700 dark:text-indigo-300 mt-1">
                {fmtCompactBRL(data.kpis.saldo_aberto_valor)}
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                {fmtInt(data.kpis.saldo_aberto_qtd)} ex. · {fmtInt(data.kpis.qtd_contratos_ativos)} contratos
              </p>
            </div>

            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-sm">
              <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                Taxa de Giro (Contratos)
              </span>
              <p className="text-lg md:text-xl font-bold text-emerald-700 dark:text-emerald-400 mt-1">
                {fmtPct(data.kpis.taxa_giro_pct, 1)}
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                {fmtInt(data.kpis.qtd_parceiros_acertados)} {data.partners_plural.toLowerCase()} c/ acerto
              </p>
            </div>

            <div className="col-span-2 lg:col-span-1 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 shadow-sm">
              <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                Financeiro ({data.fin_paid_label})
              </span>
              <p className="text-lg md:text-xl font-bold text-emerald-700 dark:text-emerald-400 mt-1">
                {fmtCompactBRL(data.kpis.financeiro.valor_pago_recebido)}
              </p>
              <p className="text-xs mt-1">
                <span className="text-slate-500 dark:text-slate-400">
                  Aberto: {fmtCompactBRL(data.kpis.financeiro.valor_aberto)}
                </span>
                {data.kpis.financeiro.valor_vencido > 0 && (
                  <span className="ml-1.5 font-bold text-rose-600 dark:text-rose-400">
                    · Venc.: {fmtCompactBRL(data.kpis.financeiro.valor_vencido)}
                  </span>
                )}
              </p>
            </div>
          </div>

          {/* Gráfico de Evolução Mensal dos Acertos */}
          {data.monthly_series.length > 0 && (
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-3">
                <h3 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                  <BarChart3 className="w-4 h-4 text-indigo-600" />
                  Evolução Mensal de Acertos — {data.contract_label}
                </h3>
                {activeMonth && (
                  <div className="flex items-center gap-3 text-xs text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-800/60 px-3 py-1.5 rounded-xl">
                    <span className="font-bold text-indigo-700 dark:text-indigo-300">
                      {activeMonth.label}
                    </span>
                    <span className="font-bold text-slate-900 dark:text-white">
                      {fmtBRL(activeMonth.valor_acertado)}
                    </span>
                    <span>{fmtInt(activeMonth.qtd_acertos)} acertos</span>
                    <span>{fmtInt(activeMonth.qtd_exemplares)} ex.</span>
                  </div>
                )}
              </div>

              <div className="h-36 flex items-end gap-2 pt-3 overflow-x-auto pb-1">
                {data.monthly_series.map((m, idx) => {
                  const hPct = Math.max(4, (m.valor_acertado / maxMonthlyVal) * 100);
                  const isSel = activeMonth?.year_month === m.year_month;
                  return (
                    <button
                      key={m.year_month}
                      type="button"
                      onClick={() => setSelectedMonthIdx(idx)}
                      onMouseEnter={() => setSelectedMonthIdx(idx)}
                      className="flex-1 min-w-[36px] flex flex-col items-center justify-end h-full cursor-pointer focus:outline-none"
                    >
                      <div className="w-full flex-1 flex items-end justify-center px-1">
                        <div
                          className={`w-full max-w-[44px] rounded-t-lg transition-all ${
                            isSel
                              ? 'bg-indigo-600 ring-2 ring-indigo-400'
                              : 'bg-indigo-400/80 hover:bg-indigo-500'
                          }`}
                          style={{ height: `${hPct}%` }}
                        />
                      </div>
                      <span
                        className={`mt-1.5 text-xs tabular-nums ${
                          isSel
                            ? 'font-bold text-slate-900 dark:text-white'
                            : 'text-slate-500 dark:text-slate-400'
                        }`}
                      >
                        {m.label}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* Sub-abas: Ranking Parceiros | Últimos Acertos | Itens Mais Acertados */}
          <div className="flex items-center gap-1.5 overflow-x-auto pb-1 no-scrollbar border-b border-slate-200 dark:border-slate-800">
            {(
              [
                { id: 'partners', label: `Ranking ${data.partners_plural} (${data.by_partner.length})`, icon: Award },
                { id: 'recent', label: `Últimos Acertos (${data.recent_settlements.length})`, icon: Calendar },
                { id: 'items', label: `Itens Mais Acertados (${data.by_item.length})`, icon: Package },
              ] as { id: ConsigSubTab; label: string; icon: any }[]
            ).map((st) => {
              const Icon = st.icon;
              const isAct = subTab === st.id;
              return (
                <button
                  key={st.id}
                  type="button"
                  onClick={() => setSubTab(st.id)}
                  className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-t-xl text-[13px] font-bold whitespace-nowrap border-b-2 transition-colors cursor-pointer ${
                    isAct
                      ? 'border-indigo-600 text-indigo-700 dark:text-indigo-300 bg-indigo-50/50 dark:bg-indigo-500/10'
                      : 'border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  {st.label}
                </button>
              );
            })}
          </div>

          {/* ── SUB-ABA 1: RANKING DE FORNECEDORES / CLIENTES / EVENTOS ── */}
          {subTab === 'partners' && (
            <div className="space-y-3">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
                <div className="relative flex-1 max-w-sm">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={partnerSearch}
                    onChange={(e) => setPartnerSearch(e.target.value)}
                    placeholder={`Buscar ${data.partner_label.toLowerCase()}...`}
                    className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] text-slate-900 dark:text-white"
                  />
                </div>
                <div className="flex items-center gap-2">
                  <label className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                    Ordenar:
                  </label>
                  <select
                    value={partnerSort}
                    onChange={(e) => setPartnerSort(e.target.value as PartnerSortKey)}
                    className="px-3 py-1.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-semibold text-slate-800 dark:text-slate-100"
                  >
                    <option value="value_desc">Maior Valor Acertado (R$)</option>
                    <option value="qty_desc">Maior Quantidade (Exemplares)</option>
                    <option value="count_desc">Quem Acerta Mais (Qtd NFs)</option>
                    <option value="open_desc">Maior Saldo Consignado Aberto</option>
                    <option value="turnover_desc">Melhor Taxa de Giro (%)</option>
                    <option value="idle_desc">Mais Dias sem Acerto</option>
                  </select>
                </div>
              </div>

              {/* Mobile Cards */}
              <div className="grid grid-cols-1 md:grid-cols-2 lg:hidden gap-3">
                {sortedPartners.map((p, idx) => {
                  const isSel = selectedPartner?.cod === p.cod_parceiro;
                  const isIdle = p.dias_sem_acerto !== null && p.dias_sem_acerto >= 60 && p.saldo_consignado_aberto_qtd > 0;
                  return (
                    <div
                      key={p.cod_parceiro}
                      className={`rounded-2xl border bg-white dark:bg-slate-900 p-4 shadow-sm space-y-2.5 ${
                        isSel ? 'border-indigo-500 ring-2 ring-indigo-500/20' : 'border-slate-200 dark:border-slate-800'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="text-sm font-bold text-slate-900 dark:text-white truncate">
                            <span className="text-xs text-slate-400 font-mono mr-1.5">#{idx + 1}</span>
                            {p.nome}
                          </p>
                          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                            Últ. acerto: <strong>{fmtDateBR(p.ultimo_acerto_data)}</strong>
                            {p.dias_sem_acerto !== null && (
                              <span className={isIdle ? 'text-rose-600 font-bold ml-1' : 'ml-1'}>
                                ({p.dias_sem_acerto}d)
                              </span>
                            )}
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() =>
                            setSelectedPartner(isSel ? null : { cod: p.cod_parceiro, nome: p.nome })
                          }
                          className={`px-2.5 py-1 rounded-lg text-xs font-semibold border cursor-pointer shrink-0 ${
                            isSel
                              ? 'bg-indigo-600 text-white border-indigo-600'
                              : 'border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200'
                          }`}
                        >
                          {isSel ? 'Filtrado' : 'Filtrar'}
                        </button>
                      </div>

                      <div className="grid grid-cols-2 gap-2">
                        <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-2.5">
                          <span className="text-xs text-slate-500 block">Acertado ({fmtPct(p.share_pct, 1)})</span>
                          <span className="text-sm font-bold text-slate-900 dark:text-white">
                            {fmtBRL(p.valor_acertado)}
                          </span>
                          <span className="text-xs text-slate-500 block">
                            {fmtInt(p.qtd_acertos)} acertos · {fmtInt(p.qtd_exemplares)} ex.
                          </span>
                        </div>
                        <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-2.5">
                          <span className="text-xs text-slate-500 block">Saldo Aberto</span>
                          <span className="text-sm font-bold text-indigo-700 dark:text-indigo-300">
                            {fmtCompactBRL(p.saldo_consignado_aberto_valor)}
                          </span>
                          <span className="text-xs text-slate-500 block">
                            {fmtInt(p.saldo_consignado_aberto_qtd)} ex. · Giro {fmtPct(p.taxa_giro_pct, 0)}
                          </span>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Desktop Table */}
              <div className="hidden lg:block overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-800/60 text-xs font-bold text-slate-600 dark:text-slate-300 uppercase">
                      <th className="py-3 px-3.5">{data.partner_label}</th>
                      <th className="py-3 px-3 text-right">Valor Acertado</th>
                      <th className="py-3 px-3 text-right">Acertos / Ex.</th>
                      <th className="py-3 px-3 text-right">Ticket Méd.</th>
                      <th className="py-3 px-3 text-right">Último Acerto</th>
                      <th className="py-3 px-3 text-right">Saldo Consig. Aberto</th>
                      <th className="py-3 px-3 text-right">Giro %</th>
                      <th className="py-3 px-3.5 text-right">{data.fin_paid_label} / Venc.</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                    {sortedPartners.map((p, idx) => {
                      const isSel = selectedPartner?.cod === p.cod_parceiro;
                      const isIdle = p.dias_sem_acerto !== null && p.dias_sem_acerto >= 60 && p.saldo_consignado_aberto_qtd > 0;
                      return (
                        <tr
                          key={p.cod_parceiro}
                          onClick={() =>
                            setSelectedPartner(isSel ? null : { cod: p.cod_parceiro, nome: p.nome })
                          }
                          className={`hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors cursor-pointer ${
                            isSel ? 'bg-indigo-50/70 dark:bg-indigo-500/15' : ''
                          }`}
                        >
                          <td className="py-3 px-3.5">
                            <p className="font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
                              <span className="text-xs font-mono text-slate-400">#{idx + 1}</span>
                              {p.nome}
                            </p>
                            {p.documento && (
                              <p className="text-xs font-mono text-slate-400">{p.documento}</p>
                            )}
                          </td>
                          <td className="py-3 px-3 text-right font-mono">
                            <p className="font-bold text-slate-900 dark:text-white">
                              {fmtBRL(p.valor_acertado)}
                            </p>
                            <p className="text-xs text-slate-500">Share {fmtPct(p.share_pct, 1)}</p>
                          </td>
                          <td className="py-3 px-3 text-right font-mono">
                            <p className="font-semibold text-slate-800 dark:text-slate-100">
                              {fmtInt(p.qtd_acertos)} NFs
                            </p>
                            <p className="text-xs text-slate-500">{fmtInt(p.qtd_exemplares)} ex.</p>
                          </td>
                          <td className="py-3 px-3 text-right font-mono text-slate-700 dark:text-slate-200">
                            {fmtBRL(p.ticket_medio_acerto)}
                          </td>
                          <td className="py-3 px-3 text-right font-mono">
                            <p className="text-slate-800 dark:text-slate-200">
                              {fmtDateBR(p.ultimo_acerto_data)}
                            </p>
                            {p.dias_sem_acerto !== null && (
                              <p className={`text-xs ${isIdle ? 'text-rose-600 font-bold' : 'text-slate-400'}`}>
                                há {p.dias_sem_acerto}d
                              </p>
                            )}
                          </td>
                          <td className="py-3 px-3 text-right font-mono">
                            <p className="font-bold text-indigo-700 dark:text-indigo-300">
                              {fmtBRL(p.saldo_consignado_aberto_valor)}
                            </p>
                            <p className="text-xs text-slate-500">
                              {fmtInt(p.saldo_consignado_aberto_qtd)} ex. · {p.qtd_contratos_ativos} ctr
                            </p>
                          </td>
                          <td className="py-3 px-3 text-right font-mono font-semibold text-emerald-700 dark:text-emerald-400">
                            {fmtPct(p.taxa_giro_pct, 1)}
                          </td>
                          <td className="py-3 px-3.5 text-right font-mono">
                            <p className="text-emerald-700 dark:text-emerald-400 font-semibold">
                              {fmtCompactBRL(p.valor_pago_recebido)}
                            </p>
                            {p.valor_vencido > 0 ? (
                              <p className="text-xs font-bold text-rose-600">
                                Venc. {fmtCompactBRL(p.valor_vencido)}
                              </p>
                            ) : (
                              <p className="text-xs text-slate-400">
                                Aberto {fmtCompactBRL(p.valor_aberto)}
                              </p>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                    {sortedPartners.length === 0 && (
                      <tr>
                        <td colSpan={8} className="py-10 text-center text-sm text-slate-500">
                          Nenhum {data.partner_label.toLowerCase()} encontrado no período.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* ── SUB-ABA 2: ÚLTIMOS ACERTOS ── */}
          {subTab === 'recent' && (
            <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-800/60 text-xs font-bold text-slate-600 dark:text-slate-300 uppercase">
                    <th className="py-3 px-3.5">Data</th>
                    <th className="py-3 px-3">NF / Contrato</th>
                    <th className="py-3 px-3">{data.partner_label}</th>
                    <th className="py-3 px-3">Filial</th>
                    <th className="py-3 px-3 text-right">Exemplares</th>
                    <th className="py-3 px-3 text-right">Valor NF</th>
                    <th className="py-3 px-3.5 text-right">Financeiro</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                  {data.recent_settlements.map((s) => {
                    const fb = getFinBadge(s.status_financeiro, s.status_financeiro_label);
                    return (
                      <tr
                        key={`${s.cod_nf}-${s.data_acerto}`}
                        className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40"
                      >
                        <td className="py-3 px-3.5 font-mono font-semibold text-slate-800 dark:text-slate-200 whitespace-nowrap">
                          {fmtDateBR(s.data_acerto)}
                        </td>
                        <td className="py-3 px-3 font-mono">
                          <p className="font-bold text-slate-900 dark:text-white">NF {s.nro_nf}</p>
                          <p className="text-xs text-slate-500">
                            {s.cod_ctr > 0 ? `Ctr #${s.cod_ctr}` : s.desc_operacao}
                            {s.desc_ctr ? ` · ${s.desc_ctr}` : ''}
                          </p>
                        </td>
                        <td className="py-3 px-3">
                          <button
                            type="button"
                            onClick={() =>
                              setSelectedPartner({ cod: s.cod_parceiro, nome: s.parceiro_nome })
                            }
                            className="text-left font-bold text-slate-900 dark:text-white hover:text-indigo-600 cursor-pointer"
                          >
                            {s.parceiro_nome}
                          </button>
                        </td>
                        <td className="py-3 px-3 text-slate-600 dark:text-slate-300">
                          {s.filial_nome}
                        </td>
                        <td className="py-3 px-3 text-right font-mono font-semibold text-slate-800 dark:text-slate-200">
                          {fmtInt(s.qtd_exemplares)}
                        </td>
                        <td className="py-3 px-3 text-right font-mono font-bold text-slate-900 dark:text-white">
                          {fmtBRL(s.valor_nf)}
                        </td>
                        <td className="py-3 px-3.5 text-right">
                          <span className={`inline-flex px-2 py-0.5 rounded-md border text-xs font-bold ${fb.cls}`}>
                            {fb.label}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                  {data.recent_settlements.length === 0 && (
                    <tr>
                      <td colSpan={7} className="py-10 text-center text-sm text-slate-500">
                        Nenhum acerto registrado neste período.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}

          {/* ── SUB-ABA 3: RANKING DE ITENS MAIS ACERTADOS CONSIGNADOS ── */}
          {subTab === 'items' && (
            <div className="space-y-3">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <p className="text-[13px] text-slate-600 dark:text-slate-300">
                  Títulos com maior volume acertado em contratos de <strong>{data.contract_label}</strong>.
                </p>
                <div className="relative w-full sm:w-72">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={itemSearch}
                    onChange={(e) => setItemSearch(e.target.value)}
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
                      <th className="py-3 px-3">Editora / {data.partner_label}</th>
                      <th className="py-3 px-3 text-right">Qtd Acertada</th>
                      <th className="py-3 px-3 text-right">Valor Acertado</th>
                      <th className="py-3 px-3 text-right">Preço Méd.</th>
                      <th className="py-3 px-3 text-right">Desc. %</th>
                      <th className="py-3 px-3.5 text-right">Saldo Consig. Aberto</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                    {filteredItems.map((it, idx) => (
                      <tr
                        key={it.cod_item}
                        className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40"
                      >
                        <td className="py-3 px-3.5 max-w-[300px]">
                          <p className="font-bold text-slate-900 dark:text-white line-clamp-1">
                            <span className="text-xs font-mono text-slate-400 mr-1.5">#{idx + 1}</span>
                            {it.titulo}
                          </p>
                          <p className="text-xs font-mono text-slate-500">
                            {it.isbn || `Cód. ${it.cod_item}`} · {it.qtd_acertos}{' '}
                            {it.qtd_acertos === 1 ? 'acerto' : 'acertos'}
                          </p>
                        </td>
                        <td className="py-3 px-3 max-w-[200px]">
                          <p className="text-slate-800 dark:text-slate-200 truncate">{it.editora}</p>
                          {it.parceiro_principal && (
                            <p className="text-xs text-slate-500 truncate">{it.parceiro_principal}</p>
                          )}
                        </td>
                        <td className="py-3 px-3 text-right font-mono font-bold text-slate-900 dark:text-white">
                          {fmtInt(it.qtd_acertada)}
                        </td>
                        <td className="py-3 px-3 text-right font-mono font-bold text-slate-900 dark:text-white">
                          {fmtBRL(it.valor_acertado)}
                        </td>
                        <td className="py-3 px-3 text-right font-mono text-slate-700 dark:text-slate-200">
                          {fmtBRL(it.preco_medio)}
                        </td>
                        <td className="py-3 px-3 text-right font-mono text-slate-700 dark:text-slate-200">
                          {fmtPct(it.desconto_pct, 1)}
                        </td>
                        <td className="py-3 px-3.5 text-right font-mono">
                          <span className="inline-flex px-2 py-0.5 rounded-md bg-indigo-50 dark:bg-indigo-500/15 text-indigo-700 dark:text-indigo-300 border border-indigo-200/70 dark:border-indigo-500/30 text-xs font-bold">
                            {fmtInt(it.saldo_consignado_aberto)} un
                          </span>
                        </td>
                      </tr>
                    ))}
                    {filteredItems.length === 0 && (
                      <tr>
                        <td colSpan={7} className="py-10 text-center text-sm text-slate-500">
                          Nenhum item consignado acertado neste período.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      ) : null}
    </div>
  );
}
