'use client';

import { useState, useEffect, useCallback } from 'react';
import Link from 'next/link';
import { toast } from 'sonner';
import { getToken } from '@/lib/auth';
import {
  FileSpreadsheet,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Layers,
  Plus,
  RotateCcw,
  RefreshCw,
  Loader2,
  Package,
  Clock,
} from 'lucide-react';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

interface ConfrontItem {
  isbn13: string;
  title: string;
  expected_qty: number;
  reconciled_other_orders_qty: number;
  target_remaining_qty: number;
  order_qty: number;
  diff: number;
  match_status:
    | 'CONFERE'
    | 'DIVERGENCIA_QTD'
    | 'FALTANDO_NO_PEDIDO'
    | 'EXTRA_NO_PEDIDO'
    | 'JA_CONCILIADO_OUTRO_PEDIDO';
  order_item_id?: number | null;
  partner_situation?: string | null;
  available_qty?: number | null;
}

interface CampaignConfrontation {
  campaign_id: number;
  campaign_name: string;
  filename?: string | null;
  status: string;
  is_order_reconciled: boolean;
  order_reconciled_at?: string | null;
  cnpj_total_expected_units: number;
  cnpj_total_reconciled_units: number;
  cnpj_total_pending_units: number;
  summary: {
    matched_exact: number;
    qty_divergent: number;
    missing_in_order: number;
    extra_in_order: number;
    already_reconciled_other: number;
  };
  reconciled_orders: {
    order_external_id: string;
    pedido_cliente?: string | null;
    matched_isbns: number;
    matched_units: number;
    reconciled_at?: string | null;
  }[];
  items: ConfrontItem[];
}

interface OtherPendingOrder {
  order_id: string;
  pedido_cliente?: string | null;
  status: string;
  horus_pedido_venda?: string | null;
  data_criacao?: string | null;
  valor_total: number;
  total_itens: number;
  reconciled_campaign_ids: number[];
  is_reconciled: boolean;
}

interface BookinfoCampaignConfrontPanelProps {
  orderId: string;
  cnpj: string;
  refreshKey?: number;
  canAddMissingItem?: boolean;
  onQuickSearchIsbn?: (isbn: string) => void;
}

const MATCH_BADGE: Record<ConfrontItem['match_status'], { label: string; cls: string }> = {
  CONFERE: {
    label: 'Confere',
    cls: 'bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800',
  },
  DIVERGENCIA_QTD: {
    label: 'Divergência Qtd',
    cls: 'bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800',
  },
  FALTANDO_NO_PEDIDO: {
    label: 'Faltando no Pedido',
    cls: 'bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-800',
  },
  EXTRA_NO_PEDIDO: {
    label: 'Extra (Fora da Planilha)',
    cls: 'bg-purple-100 text-purple-800 border-purple-200 dark:bg-purple-950/50 dark:text-purple-300 dark:border-purple-800',
  },
  JA_CONCILIADO_OUTRO_PEDIDO: {
    label: 'Já Conciliado (Outro Pedido)',
    cls: 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700',
  },
};

export function BookinfoCampaignConfrontPanel({
  orderId,
  cnpj,
  refreshKey = 0,
  canAddMissingItem = false,
  onQuickSearchIsbn,
}: BookinfoCampaignConfrontPanelProps) {
  const [loading, setLoading] = useState(false);
  const [hasActiveCampaigns, setHasActiveCampaigns] = useState(false);
  const [campaigns, setCampaigns] = useState<CampaignConfrontation[]>([]);
  const [otherPendingOrders, setOtherPendingOrders] = useState<OtherPendingOrder[]>([]);
  const [activeCampaignId, setActiveCampaignId] = useState<number | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>('ALL');
  const [collapsed, setCollapsed] = useState(false);
  const [reconciling, setReconciling] = useState(false);

  const cleanCnpj = (cnpj || '').replace(/\D/g, '');

  const fetchConfrontation = useCallback(async () => {
    if (!orderId || !cleanCnpj) return;
    setLoading(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${API}/bookinfo/campaigns/confront/${encodeURIComponent(orderId)}?cnpj=${encodeURIComponent(cleanCnpj)}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (!res.ok) return;
      const data = await res.json();
      const hasAny = Boolean(data.has_active_campaigns && (data.campaigns || []).length > 0);
      setHasActiveCampaigns(hasAny);
      setCampaigns(data.campaigns || []);
      setOtherPendingOrders(data.other_pending_orders || []);
      if (hasAny) {
        setActiveCampaignId((prev) => {
          const exists = (data.campaigns || []).some((c: CampaignConfrontation) => c.campaign_id === prev);
          return exists ? prev : data.campaigns[0].campaign_id;
        });
      }
    } catch (err) {
      console.error('Erro ao confrontar campanhas Bookinfo:', err);
    } finally {
      setLoading(false);
    }
  }, [orderId, cleanCnpj]);

  useEffect(() => {
    fetchConfrontation();
  }, [fetchConfrontation, refreshKey]);

  if (!hasActiveCampaigns) {
    return null;
  }

  const activeCamp = campaigns.find((c) => c.campaign_id === activeCampaignId) || campaigns[0];
  if (!activeCamp) return null;

  const filteredRows = activeCamp.items.filter((it) => {
    if (statusFilter === 'ALL') return true;
    return it.match_status === statusFilter;
  });

  const handleReconcile = async () => {
    setReconciling(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${API}/bookinfo/campaigns/${activeCamp.campaign_id}/reconcile-order/${encodeURIComponent(orderId)}?cnpj=${encodeURIComponent(cleanCnpj)}`,
        {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
        }
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Falha ao conciliar pedido na campanha.');
      toast.success(data.message || 'Pedido conciliado na campanha!');
      await fetchConfrontation();
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao conciliar pedido.');
    } finally {
      setReconciling(false);
    }
  };

  const handleUndoReconcile = async () => {
    setReconciling(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${API}/bookinfo/campaigns/${activeCamp.campaign_id}/reconcile-order/${encodeURIComponent(orderId)}`,
        {
          method: 'DELETE',
          headers: { Authorization: `Bearer ${token}` },
        }
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Falha ao desfazer conciliação.');
      toast.success(data.message || 'Conciliação desfeita.');
      await fetchConfrontation();
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao desfazer conciliação.');
    } finally {
      setReconciling(false);
    }
  };

  const pendingOtherCount = otherPendingOrders.filter((o) => !o.is_reconciled).length;
  const pctCnpj =
    activeCamp.cnpj_total_expected_units > 0
      ? Math.min(100, Math.round((activeCamp.cnpj_total_reconciled_units / activeCamp.cnpj_total_expected_units) * 100))
      : 0;

  return (
    <div className="bg-white dark:bg-slate-900 border-2 border-indigo-200 dark:border-indigo-800/80 rounded-2xl shadow-sm overflow-hidden">
      {/* Barra Superior do Painel de Confronto */}
      <div className="px-4 sm:px-5 py-3.5 bg-indigo-50/80 dark:bg-indigo-950/40 border-b border-indigo-200/80 dark:border-indigo-900/60 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div className="flex items-start sm:items-center gap-3 min-w-0">
          <div className="p-2 rounded-xl bg-indigo-600 text-white shrink-0 shadow-xs">
            <FileSpreadsheet className="w-5 h-5" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm sm:text-base font-bold text-slate-900 dark:text-white">
                Confronto de Campanha Ativa (Planilha Consolidada)
              </h3>
              <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-bold bg-indigo-100 text-indigo-800 dark:bg-indigo-900/70 dark:text-indigo-200 border border-indigo-200 dark:border-indigo-700">
                {campaigns.length} {campaigns.length === 1 ? 'campanha em andamento' : 'campanhas simultâneas'}
              </span>
              {activeCamp.is_order_reconciled && (
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800">
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  Pedido Conciliado
                </span>
              )}
            </div>
            <p className="text-xs text-slate-600 dark:text-slate-300 mt-0.5">
              CNPJ localizado na planilha consolidada. Progresso deste cliente na campanha:{' '}
              <strong>
                {activeCamp.cnpj_total_reconciled_units}/{activeCamp.cnpj_total_expected_units} un. ({pctCnpj}%)
              </strong>
              {activeCamp.cnpj_total_pending_units > 0 && (
                <span className="text-amber-700 dark:text-amber-300 font-semibold ml-1">
                  • {activeCamp.cnpj_total_pending_units} un. pendente(s)
                </span>
              )}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={fetchConfrontation}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white dark:bg-slate-900 border border-indigo-200 dark:border-indigo-800 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-50 text-xs font-bold transition cursor-pointer disabled:opacity-50"
            title="Recalcular confronto com a planilha"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>Atualizar</span>
          </button>

          <Link
            href="/bookinfo/campaigns"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-bold transition"
          >
            <Layers className="w-3.5 h-3.5 text-indigo-500" />
            <span>Gerenciar Campanhas</span>
          </Link>

          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            className="p-1.5 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
            title={collapsed ? 'Expandir confronto' : 'Recolher confronto'}
          >
            {collapsed ? <ChevronDown className="w-4 h-4" /> : <ChevronUp className="w-4 h-4" />}
          </button>
        </div>
      </div>

      {!collapsed && (
        <div className="p-4 sm:p-5 space-y-4">
          {/* Seletor de Múltiplas Campanhas Simultâneas */}
          {campaigns.length > 1 && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold text-slate-500 dark:text-slate-400">Campanha:</span>
              {campaigns.map((camp) => (
                <button
                  key={camp.campaign_id}
                  type="button"
                  onClick={() => {
                    setActiveCampaignId(camp.campaign_id);
                    setStatusFilter('ALL');
                  }}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-[13px] font-bold transition cursor-pointer border ${
                    camp.campaign_id === activeCamp.campaign_id
                      ? 'bg-indigo-600 text-white border-indigo-600 shadow-xs'
                      : 'bg-slate-50 dark:bg-slate-800 text-slate-700 dark:text-slate-200 border-slate-200 dark:border-slate-700 hover:bg-slate-100'
                  }`}
                >
                  <span>{camp.campaign_name}</span>
                  {camp.is_order_reconciled && <CheckCircle2 className="w-3.5 h-3.5" />}
                </button>
              ))}
            </div>
          )}

          {/* Alerta Crítico: Outros Pedidos Pendentes para o Mesmo CNPJ */}
          {otherPendingOrders.length > 0 ? (
            <div className="rounded-xl border border-amber-300 dark:border-amber-700/80 bg-amber-50/90 dark:bg-amber-950/30 p-3.5 space-y-2.5">
              <div className="flex items-start gap-2.5">
                <AlertTriangle className="w-5 h-5 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
                <div className="space-y-0.5">
                  <p className="text-[13px] font-bold text-amber-900 dark:text-amber-200">
                    Este CNPJ possui mais {otherPendingOrders.length} pedido(s) em aberto na Bookinfo para confrontar
                    {pendingOtherCount > 0 ? ` (${pendingOtherCount} ainda pendente(s) de conciliação)` : ' (todos já conciliados)'}:
                  </p>
                  <p className="text-xs text-amber-800/90 dark:text-amber-300/90">
                    Itens marcados como &quot;Faltando no Pedido&quot; abaixo podem estar distribuídos em um dos pedidos listados ao lado.
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap gap-2 pl-7">
                {otherPendingOrders.map((other) => (
                  <Link
                    key={other.order_id}
                    href={`/bookinfo/orders/${other.order_id}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-xl border text-xs font-semibold transition ${
                      other.is_reconciled
                        ? 'bg-emerald-50 border-emerald-200 text-emerald-800 hover:bg-emerald-100 dark:bg-emerald-950/40 dark:border-emerald-800 dark:text-emerald-300'
                        : 'bg-white border-amber-300 text-slate-800 hover:bg-amber-100/70 dark:bg-slate-900 dark:border-amber-700 dark:text-slate-100'
                    }`}
                  >
                    <span className="font-bold">Bookinfo #{other.order_id}</span>
                    {other.pedido_cliente && (
                      <span className="text-slate-500 dark:text-slate-400">Ref: {other.pedido_cliente}</span>
                    )}
                    <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                      {other.status}
                    </span>
                    {other.data_criacao && (
                      <span className="text-slate-500 dark:text-slate-400">{other.data_criacao}</span>
                    )}
                    {other.is_reconciled ? (
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                    ) : (
                      <Clock className="w-3.5 h-3.5 text-amber-600" />
                    )}
                    <ExternalLink className="w-3.5 h-3.5 opacity-70" />
                  </Link>
                ))}
              </div>
            </div>
          ) : (
            <div className="rounded-xl border border-emerald-200 dark:border-emerald-800/60 bg-emerald-50/70 dark:bg-emerald-950/20 px-3.5 py-2.5 flex items-center gap-2 text-xs font-semibold text-emerald-800 dark:text-emerald-300">
              <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
              <span>Não há outros pedidos pendentes na fila para este CNPJ no momento.</span>
            </div>
          )}

          {/* Barra de Resumo, Filtros & Ação de Conciliação */}
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              {[
                { key: 'ALL', label: 'Todos', count: activeCamp.items.length, cls: 'bg-slate-100 text-slate-800 border-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:border-slate-700' },
                { key: 'FALTANDO_NO_PEDIDO', label: 'Faltando no Pedido', count: activeCamp.summary.missing_in_order, cls: MATCH_BADGE.FALTANDO_NO_PEDIDO.cls },
                { key: 'DIVERGENCIA_QTD', label: 'Divergência Qtd', count: activeCamp.summary.qty_divergent, cls: MATCH_BADGE.DIVERGENCIA_QTD.cls },
                { key: 'EXTRA_NO_PEDIDO', label: 'Extras', count: activeCamp.summary.extra_in_order, cls: MATCH_BADGE.EXTRA_NO_PEDIDO.cls },
                { key: 'CONFERE', label: 'Conferem', count: activeCamp.summary.matched_exact, cls: MATCH_BADGE.CONFERE.cls },
              ].map((pill) => (
                <button
                  key={pill.key}
                  type="button"
                  onClick={() => setStatusFilter(pill.key)}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs font-bold transition cursor-pointer ${pill.cls} ${
                    statusFilter === pill.key ? 'ring-2 ring-indigo-500 ring-offset-1 dark:ring-offset-slate-900' : 'opacity-85 hover:opacity-100'
                  }`}
                >
                  <span>{pill.label}</span>
                  <span className="px-1.5 py-0.5 rounded-md bg-white/60 dark:bg-black/20 font-extrabold">
                    {pill.count}
                  </span>
                </button>
              ))}
            </div>

            <div className="flex items-center gap-2 shrink-0">
              {activeCamp.is_order_reconciled ? (
                <button
                  type="button"
                  disabled={reconciling}
                  onClick={handleUndoReconcile}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-amber-300 dark:border-amber-700 bg-amber-50 hover:bg-amber-100 dark:bg-amber-950/40 text-amber-800 dark:text-amber-300 text-[13px] font-bold transition cursor-pointer disabled:opacity-50"
                >
                  {reconciling ? <Loader2 className="w-4 h-4 animate-spin" /> : <RotateCcw className="w-4 h-4" />}
                  <span>Desfazer Conciliação</span>
                </button>
              ) : (
                <button
                  type="button"
                  disabled={reconciling}
                  onClick={handleReconcile}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-[13px] font-bold shadow-sm transition cursor-pointer disabled:opacity-50"
                >
                  {reconciling ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
                  <span>Conciliar Pedido na Campanha</span>
                </button>
              )}
            </div>
          </div>

          {/* Tabela de Confronto Item a Item */}
          <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800">
            <table className="w-full text-left border-collapse">
              <thead className="bg-slate-50 dark:bg-slate-800/70 border-b border-slate-200 dark:border-slate-800">
                <tr className="text-xs font-bold text-slate-600 dark:text-slate-300">
                  <th className="px-3.5 py-2.5">ISBN</th>
                  <th className="px-3.5 py-2.5">Título</th>
                  <th className="px-3.5 py-2.5 text-right">Planilha</th>
                  <th className="px-3.5 py-2.5 text-right">Outros Ped.</th>
                  <th className="px-3.5 py-2.5 text-right">Saldo Alvo</th>
                  <th className="px-3.5 py-2.5 text-right">Neste Pedido</th>
                  <th className="px-3.5 py-2.5 text-right">Diferença</th>
                  <th className="px-3.5 py-2.5 text-center">Situação</th>
                  {canAddMissingItem && onQuickSearchIsbn && (
                    <th className="px-3.5 py-2.5 text-right">Ação</th>
                  )}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                {filteredRows.length === 0 ? (
                  <tr>
                    <td colSpan={canAddMissingItem ? 9 : 8} className="px-4 py-6 text-center text-slate-500">
                      <Package className="w-5 h-5 mx-auto mb-1 opacity-50" />
                      Nenhum item nesta categoria de filtro.
                    </td>
                  </tr>
                ) : (
                  filteredRows.map((row) => {
                    const badge = MATCH_BADGE[row.match_status];
                    return (
                      <tr key={row.isbn13} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                        <td className="px-3.5 py-2.5 font-mono text-slate-700 dark:text-slate-200 whitespace-nowrap">
                          {row.isbn13}
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-800 dark:text-slate-100 max-w-xs truncate" title={row.title}>
                          {row.title}
                        </td>
                        <td className="px-3.5 py-2.5 text-right font-mono font-semibold text-slate-700 dark:text-slate-200">
                          {row.expected_qty}
                        </td>
                        <td className="px-3.5 py-2.5 text-right font-mono text-slate-500 dark:text-slate-400">
                          {row.reconciled_other_orders_qty}
                        </td>
                        <td className="px-3.5 py-2.5 text-right font-mono font-bold text-indigo-700 dark:text-indigo-300">
                          {row.target_remaining_qty}
                        </td>
                        <td className="px-3.5 py-2.5 text-right font-mono font-bold text-slate-900 dark:text-white">
                          {row.order_qty}
                        </td>
                        <td
                          className={`px-3.5 py-2.5 text-right font-mono font-bold ${
                            row.diff === 0
                              ? 'text-emerald-600 dark:text-emerald-400'
                              : row.diff < 0
                              ? 'text-rose-600 dark:text-rose-400'
                              : 'text-amber-600 dark:text-amber-400'
                          }`}
                        >
                          {row.diff > 0 ? `+${row.diff}` : row.diff}
                        </td>
                        <td className="px-3.5 py-2.5 text-center whitespace-nowrap">
                          <span className={`inline-flex px-2.5 py-0.5 rounded-full text-xs font-bold border ${badge.cls}`}>
                            {badge.label}
                          </span>
                        </td>
                        {canAddMissingItem && onQuickSearchIsbn && (
                          <td className="px-3.5 py-2.5 text-right whitespace-nowrap">
                            {row.match_status === 'FALTANDO_NO_PEDIDO' ? (
                              <button
                                type="button"
                                onClick={() => onQuickSearchIsbn(row.isbn13)}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold transition cursor-pointer"
                                title="Buscar este ISBN na API do Hórus para acrescentar ao pedido"
                              >
                                <Plus className="w-3.5 h-3.5" />
                                <span>Adicionar</span>
                              </button>
                            ) : (
                              <span className="text-slate-300 dark:text-slate-700">—</span>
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
        </div>
      )}
    </div>
  );
}
