'use client';

import { useState, useEffect, useCallback } from 'react';
import Link from 'next/link';
import { motion, AnimatePresence } from 'framer-motion';
import {
  RefreshCw, Loader2, CheckCircle2, AlertTriangle,
  PackageSearch, ChevronLeft, ChevronRight,
  ChevronDown, ChevronUp, Clock, Send, Filter,
  Settings2, Zap, ZapOff, Save, ExternalLink, ShoppingBag,
} from 'lucide-react';
import { getToken } from '@/lib/auth';
import { toast } from 'sonner';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

interface OrderSyncDetailItem {
  order_id: number;
  external_order_id: string;
  external_reference: string | null;
  erdos_credential_id?: number | null;
  erdos_credential_label?: string | null;
  receive_status: 'new' | 'updated' | 'recovered' | 'existing_pending';
  horus_status: 'sent_ok' | 'sent_partial' | 'error' | 'skipped';
  horus_pedido_remessa?: string | null;
  horus_pedido_venda?: string | null;
  message?: string | null;
}

interface OrderSyncLog {
  id: number;
  triggered_by: 'manual' | 'scheduler';
  status: 'ok' | 'partial' | 'no_items' | 'error';
  credentials_checked: number;
  orders_received: number;
  orders_updated: number;
  orders_sent_horus: number;
  orders_partial_horus: number;
  orders_failed: number;
  details_payload?: {
    orders?: OrderSyncDetailItem[];
    by_credential?: Array<{
      credential_id?: number;
      label: string;
      hub_total: number;
      synced: number;
      updated?: number;
    }>;
    receive_errors?: Array<{ credential?: string; order?: string; error: string }>;
  } | null;
  error_msg: string | null;
  executed_at: string;
  erdos_credential_id?: number | null;
  erdos_credential_label?: string | null;
}

interface OrderSyncLogsResponse {
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  logs: OrderSyncLog[];
}

interface OrderSyncConfig {
  order_sync_enabled: boolean;
  order_sync_interval_min: number;
  order_auto_send_horus: boolean;
  order_sync_last_run: string | null;
}

export interface CredentialOption {
  id: number;
  label: string;
  is_primary: boolean;
  is_active: boolean;
}

const LOG_STATUS_CONFIG = {
  ok:       { label: 'Sucesso',       bg: 'bg-emerald-50 dark:bg-emerald-900/20', text: 'text-emerald-600 dark:text-emerald-400', border: 'border-emerald-200 dark:border-emerald-800/40', icon: CheckCircle2 },
  partial:  { label: 'Parcial',       bg: 'bg-amber-50 dark:bg-amber-900/20',     text: 'text-amber-600 dark:text-amber-400',     border: 'border-amber-200 dark:border-amber-800/40',     icon: AlertTriangle },
  no_items: { label: 'Sem novidades', bg: 'bg-slate-50 dark:bg-slate-800/50',     text: 'text-slate-500 dark:text-slate-400',     border: 'border-slate-200 dark:border-slate-700',         icon: PackageSearch },
  error:    { label: 'Erro',          bg: 'bg-rose-50 dark:bg-rose-900/20',       text: 'text-rose-600 dark:text-rose-400',       border: 'border-rose-200 dark:border-rose-800/40',        icon: AlertTriangle },
};

const RECEIVE_STATUS_LABELS: Record<string, { label: string; cls: string }> = {
  new:              { label: 'Novo',         cls: 'bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-900/30 dark:text-indigo-300 dark:border-indigo-700/40' },
  updated:          { label: 'Atualizado',   cls: 'bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-900/30 dark:text-sky-300 dark:border-sky-700/40' },
  recovered:        { label: 'Recuperado',   cls: 'bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-900/30 dark:text-violet-300 dark:border-violet-700/40' },
  existing_pending: { label: 'Já pendente',  cls: 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700' },
};

const HORUS_STATUS_LABELS: Record<string, { label: string; cls: string }> = {
  sent_ok:      { label: 'Enviado OK',  cls: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-900/30 dark:text-emerald-300 dark:border-emerald-700/40' },
  sent_partial: { label: 'Parcial',     cls: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-900/30 dark:text-amber-300 dark:border-amber-700/40' },
  error:        { label: 'Erro Hórus',  cls: 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-900/30 dark:text-rose-300 dark:border-rose-700/40' },
  skipped:      { label: 'Pulado',      cls: 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700' },
};

export default function OrderSyncTab({
  companyId,
  credentials,
}: {
  companyId?: number;
  credentials: CredentialOption[];
}) {
  const [data, setData] = useState<OrderSyncLogsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [currentPage, setCurrentPage] = useState(1);
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [credFilter, setCredFilter] = useState<string>('');
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [syncCredId, setSyncCredId] = useState<string>('');

  const [config, setConfig] = useState<OrderSyncConfig | null>(null);
  const [configLoading, setConfigLoading] = useState(false);
  const [intervalInput, setIntervalInput] = useState<string>('30');
  const [savingConfig, setSavingConfig] = useState(false);

  const fetchLogs = useCallback(async (page = 1) => {
    if (!companyId) return;
    setLoading(true);
    try {
      const token = getToken();
      const params = new URLSearchParams({ page: String(page), page_size: '15' });
      if (statusFilter) params.set('status', statusFilter);
      if (credFilter) params.set('erdos_credential_id', credFilter);
      const res = await fetch(`${API_URL}/dropship/orders/${companyId}/sync-logs?${params}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        setData(await res.json());
        setCurrentPage(page);
      }
    } catch {
      toast.error('Erro ao carregar logs de pedidos.');
    } finally {
      setLoading(false);
    }
  }, [companyId, statusFilter, credFilter]);

  const fetchConfig = useCallback(async () => {
    if (!companyId) return;
    setConfigLoading(true);
    try {
      const token = getToken();
      const res = await fetch(`${API_URL}/dropship/orders/${companyId}/sync-config`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const cfg: OrderSyncConfig = await res.json();
        setConfig(cfg);
        setIntervalInput(String(cfg.order_sync_interval_min));
      }
    } catch {
      // silencioso
    } finally {
      setConfigLoading(false);
    }
  }, [companyId]);

  useEffect(() => { fetchLogs(1); }, [fetchLogs]);
  useEffect(() => { fetchConfig(); }, [fetchConfig]);

  const handleManualSyncAndSend = async () => {
    if (!companyId) return;
    setSyncing(true);
    try {
      const token = getToken();
      const params = new URLSearchParams({
        send_to_horus: String(config?.order_auto_send_horus ?? true),
      });
      if (syncCredId) params.set('erdos_credential_id', syncCredId);

      const res = await fetch(`${API_URL}/dropship/orders/${companyId}/sync-and-send?${params}`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      const result = await res.json();
      if (res.ok) {
        if (result.status === 'already_running') {
          toast.info(result.message || 'Já existe uma sincronização em andamento.');
        } else if (result.status === 'no_items') {
          toast.info('Nenhum pedido novo ou pendente encontrado nesta verificação.');
        } else if (result.status === 'error') {
          toast.error(`Falha na execução: ${result.orders_failed || 0} pedido(s) com erro.`);
        } else if (result.status === 'partial') {
          toast.warning(
            `Concluído com alertas: ${result.orders_received} recebido(s), ` +
            `${result.orders_sent_horus} enviado(s) ao Hórus, ${result.orders_failed} falha(s).`
          );
        } else {
          toast.success(
            `Sincronizado! ${result.orders_received} recebido(s) · ${result.orders_sent_horus} enviado(s) ao Hórus.`
          );
        }
        fetchLogs(1);
        fetchConfig();
      } else {
        toast.error(result.detail || 'Erro ao sincronizar pedidos.');
      }
    } catch {
      toast.error('Erro de conexão.');
    } finally {
      setSyncing(false);
    }
  };

  const patchConfig = async (payload: Partial<OrderSyncConfig>, successMsg: string) => {
    if (!companyId) return;
    setSavingConfig(true);
    try {
      const token = getToken();
      const res = await fetch(`${API_URL}/dropship/orders/${companyId}/sync-config`, {
        method: 'PATCH',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        const updated: OrderSyncConfig = await res.json();
        setConfig(updated);
        setIntervalInput(String(updated.order_sync_interval_min));
        toast.success(successMsg);
      } else {
        const err = await res.json();
        toast.error(err.detail || 'Erro ao salvar configuração.');
      }
    } catch {
      toast.error('Erro ao atualizar configuração.');
    } finally {
      setSavingConfig(false);
    }
  };

  const handleSaveInterval = async () => {
    const val = parseInt(intervalInput, 10);
    if (isNaN(val) || val < 1) {
      toast.error('Intervalo mínimo é 1 minuto.');
      return;
    }
    await patchConfig({ order_sync_interval_min: val }, `Intervalo de pedidos atualizado para ${val} min.`);
  };

  const formatDate = (iso: string) => {
    try {
      return new Date(iso).toLocaleString('pt-BR', {
        timeZone: 'America/Sao_Paulo',
        dateStyle: 'short',
        timeStyle: 'short',
      });
    } catch {
      return iso;
    }
  };

  const totalPages = data?.total_pages ?? 1;

  return (
    <div className="space-y-4">
      {/* Barra de ação da aba Pedidos */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4">
        <div>
          <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
            <ShoppingBag className="w-4 h-4 text-violet-600 dark:text-violet-400" />
            Sincronização de Pedidos (Hub-Erdos → Cronuz → Hórus ERP)
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            Recebe novos pedidos dos tokens ativos e envia automaticamente os pendentes ao Hórus ERP.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => fetchLogs(currentPage)}
            disabled={loading}
            className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-medium text-slate-600 dark:text-slate-300 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl hover:bg-slate-50 dark:hover:bg-slate-700 transition-all"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Atualizar
          </button>

          {credentials.length > 1 && (
            <select
              value={syncCredId}
              onChange={(e) => setSyncCredId(e.target.value)}
              disabled={syncing}
              className="px-3 py-2 text-[13px] font-semibold bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl text-slate-800 dark:text-slate-200 focus:outline-none cursor-pointer"
            >
              <option value="">Todos os Tokens Ativos</option>
              {credentials.map(c => (
                <option key={c.id} value={c.id}>
                  {c.label} {c.is_primary ? '⭐' : ''}
                </option>
              ))}
            </select>
          )}

          <button
            onClick={handleManualSyncAndSend}
            disabled={syncing}
            className="flex items-center gap-1.5 px-4 py-2 text-[13px] font-semibold text-white bg-gradient-to-r from-violet-600 to-indigo-600 hover:from-violet-700 hover:to-indigo-700 rounded-xl shadow-sm shadow-violet-500/25 transition-all disabled:opacity-60 whitespace-nowrap"
          >
            {syncing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
            {syncing
              ? 'Sincronizando...'
              : (config?.order_auto_send_horus ?? true)
                ? 'Sincronizar e Enviar Agora'
                : 'Sincronizar Pedidos Agora'}
          </button>
        </div>
      </div>

      {/* Painel de Configuração da Automação de Pedidos */}
      <motion.div
        initial={{ opacity: 0, y: 6 }}
        animate={{ opacity: 1, y: 0 }}
        className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-5"
      >
        <div className="flex flex-wrap items-center gap-2 mb-4">
          <Settings2 className="w-4 h-4 text-slate-500 dark:text-slate-400" />
          <span className="text-sm font-semibold text-slate-800 dark:text-slate-200">
            Automação de Recebimento e Envio ao Hórus
          </span>
          {config?.order_sync_last_run && (
            <span className="ml-auto text-xs text-slate-500 dark:text-slate-400 flex items-center gap-1">
              <Clock className="w-3.5 h-3.5" />
              Última verificação: {formatDate(config.order_sync_last_run)}
            </span>
          )}
        </div>

        <div className="flex flex-col lg:flex-row lg:items-center gap-4 flex-wrap">
          {/* Toggle ativo/inativo */}
          <button
            onClick={() => config && patchConfig(
              { order_sync_enabled: !config.order_sync_enabled },
              !config.order_sync_enabled
                ? 'Automação de pedidos ativada!'
                : 'Automação de pedidos desativada.'
            )}
            disabled={savingConfig || configLoading || !config}
            className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-[13px] font-semibold border transition-all disabled:opacity-50 ${
              config?.order_sync_enabled
                ? 'bg-emerald-50 dark:bg-emerald-900/20 text-emerald-700 dark:text-emerald-400 border-emerald-200 dark:border-emerald-800/40 hover:bg-emerald-100'
                : 'bg-slate-50 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-700 hover:bg-slate-100'
            }`}
          >
            {savingConfig ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : config?.order_sync_enabled ? (
              <Zap className="w-4 h-4" />
            ) : (
              <ZapOff className="w-4 h-4" />
            )}
            {config?.order_sync_enabled ? 'Auto-sync Ativo' : 'Auto-sync Inativo'}
          </button>

          <div className="hidden lg:block w-px h-8 bg-slate-200 dark:bg-slate-700" />

          {/* Intervalo */}
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold text-slate-600 dark:text-slate-400 whitespace-nowrap">
              Intervalo (min):
            </span>
            <input
              type="number"
              min={1}
              max={1440}
              value={intervalInput}
              onChange={e => setIntervalInput(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && handleSaveInterval()}
              className="w-20 px-2.5 py-1.5 text-sm font-mono font-semibold text-center text-slate-800 dark:text-slate-200 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            />
            <button
              onClick={handleSaveInterval}
              disabled={savingConfig || intervalInput === String(config?.order_sync_interval_min)}
              className="flex items-center gap-1.5 px-3 py-1.5 text-[13px] font-semibold text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition-all disabled:opacity-40 disabled:pointer-events-none"
            >
              {savingConfig ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
              Salvar
            </button>
          </div>

          <div className="hidden lg:block w-px h-8 bg-slate-200 dark:bg-slate-700" />

          {/* Toggle envio automático ao Hórus */}
          <label className="flex items-center gap-2.5 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={config?.order_auto_send_horus ?? true}
              disabled={savingConfig || !config}
              onChange={(e) => patchConfig(
                { order_auto_send_horus: e.target.checked },
                e.target.checked
                  ? 'Envio automático para o Hórus ativado.'
                  : 'Modo somente recebimento ativado (envio ao Hórus manual).'
              )}
              className="w-4 h-4 rounded border-slate-300 text-violet-600 focus:ring-violet-500"
            />
            <span className="text-[13px] font-medium text-slate-700 dark:text-slate-300">
              Enviar automaticamente ao Hórus após receber
            </span>
          </label>
        </div>
      </motion.div>

      {/* Cards Resumo */}
      {data && data.total > 0 && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {[
            { label: 'Total de execuções', value: data.total, color: 'text-slate-900 dark:text-white' },
            {
              label: 'Recebidos (pág. atual)',
              value: data.logs.reduce((acc, l) => acc + (l.orders_received || 0), 0),
              color: 'text-indigo-600 dark:text-indigo-400',
            },
            {
              label: 'Enviados ao Hórus (pág.)',
              value: data.logs.reduce((acc, l) => acc + (l.orders_sent_horus || 0) + (l.orders_partial_horus || 0), 0),
              color: 'text-emerald-600 dark:text-emerald-400',
            },
            {
              label: 'Falhas registradas (pág.)',
              value: data.logs.reduce((acc, l) => acc + (l.orders_failed || 0), 0),
              color: 'text-rose-600 dark:text-rose-400',
            },
          ].map(card => (
            <div key={card.label} className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4 text-center">
              <p className={`text-2xl font-bold ${card.color}`}>{card.value}</p>
              <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 mt-0.5">{card.label}</p>
            </div>
          ))}
        </div>
      )}

      {/* Filtros */}
      <div className="flex items-center gap-4 flex-wrap">
        <div className="flex items-center gap-2 flex-wrap">
          <Filter className="w-3.5 h-3.5 text-slate-400 shrink-0" />
          <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">Status:</span>
          {(['', 'ok', 'partial', 'no_items', 'error'] as const).map(s => (
            <button
              key={s}
              onClick={() => { setStatusFilter(s); setCurrentPage(1); }}
              className={`px-3 py-1.5 rounded-lg text-[13px] font-semibold border transition-all ${
                statusFilter === s
                  ? 'bg-indigo-600 text-white border-indigo-600 shadow-sm'
                  : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-700 hover:border-indigo-400'
              }`}
            >
              {s === '' ? 'Todos' : LOG_STATUS_CONFIG[s].label}
            </button>
          ))}
        </div>

        {credentials.length > 0 && (
          <div className="flex items-center gap-2 flex-wrap sm:border-l sm:border-slate-200 sm:dark:border-slate-800 sm:pl-4">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">Token / Parceiro:</span>
            <button
              onClick={() => { setCredFilter(''); setCurrentPage(1); }}
              className={`px-3 py-1.5 rounded-lg text-[13px] font-semibold border transition-all ${
                credFilter === ''
                  ? 'bg-violet-600 text-white border-violet-600 shadow-sm'
                  : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-700 hover:border-violet-400'
              }`}
            >
              Todos os Tokens
            </button>
            {credentials.map(c => (
              <button
                key={c.id}
                onClick={() => { setCredFilter(String(c.id)); setCurrentPage(1); }}
                className={`px-3 py-1.5 rounded-lg text-[13px] font-semibold border transition-all ${
                  credFilter === String(c.id)
                    ? 'bg-violet-600 text-white border-violet-600 shadow-sm'
                    : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-700 hover:border-violet-400'
                }`}
              >
                {c.label} {c.is_primary ? '⭐' : ''}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Lista de Logs de Pedidos */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/50">
          <p className="text-sm font-semibold text-slate-800 dark:text-slate-200">
            {data?.total ?? 0} execução(ões) de pedidos registrada(s)
          </p>
        </div>

        {loading ? (
          <div className="flex items-center justify-center h-40">
            <Loader2 className="w-6 h-6 animate-spin text-violet-500" />
          </div>
        ) : !data || data.logs.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 py-16 text-center px-4">
            <div className="w-12 h-12 rounded-2xl bg-slate-100 dark:bg-slate-800 flex items-center justify-center">
              <ShoppingBag className="w-6 h-6 text-slate-400" />
            </div>
            <p className="text-sm font-medium text-slate-500 dark:text-slate-400">
              Nenhuma execução de pedidos registrada ainda — clique em &quot;Sincronizar e Enviar Agora&quot; ou ative o Auto-sync.
            </p>
          </div>
        ) : (
          <div className="divide-y divide-slate-100 dark:divide-slate-800">
            {data.logs.map(entry => {
              const cfg = LOG_STATUS_CONFIG[entry.status] ?? LOG_STATUS_CONFIG.error;
              const Icon = cfg.icon;
              const isExpanded = expandedId === entry.id;
              const ordersList = entry.details_payload?.orders ?? [];
              const byCred = entry.details_payload?.by_credential ?? [];
              const recErrors = entry.details_payload?.receive_errors ?? [];

              return (
                <div key={entry.id}>
                  <button
                    onClick={() => setExpandedId(isExpanded ? null : entry.id)}
                    className="w-full flex flex-wrap sm:flex-nowrap items-center gap-3 px-5 py-4 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors text-left"
                  >
                    <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold border shrink-0 ${cfg.bg} ${cfg.text} ${cfg.border}`}>
                      <Icon className="w-3.5 h-3.5" />
                      {cfg.label}
                    </span>

                    <div className="flex flex-wrap items-center gap-2 text-[13px] font-medium text-slate-700 dark:text-slate-300">
                      <span className="px-2 py-0.5 rounded-md bg-indigo-50 dark:bg-indigo-900/20 text-indigo-700 dark:text-indigo-300 text-xs font-semibold">
                        +{entry.orders_received} recebido(s)
                      </span>
                      <span className="px-2 py-0.5 rounded-md bg-emerald-50 dark:bg-emerald-900/20 text-emerald-700 dark:text-emerald-300 text-xs font-semibold">
                        {entry.orders_sent_horus + entry.orders_partial_horus} enviado(s) Hórus
                      </span>
                      {entry.orders_failed > 0 && (
                        <span className="px-2 py-0.5 rounded-md bg-rose-50 dark:bg-rose-900/20 text-rose-700 dark:text-rose-300 text-xs font-semibold">
                          {entry.orders_failed} erro(s)
                        </span>
                      )}
                    </div>

                    <span className={`px-2 py-0.5 rounded-md text-xs font-semibold shrink-0 ${
                      entry.triggered_by === 'scheduler'
                        ? 'bg-violet-50 dark:bg-violet-900/20 text-violet-600 dark:text-violet-400 border border-violet-200 dark:border-violet-800/40'
                        : 'bg-blue-50 dark:bg-blue-900/20 text-blue-600 dark:text-blue-400 border border-blue-200 dark:border-blue-800/40'
                    }`}>
                      {entry.triggered_by === 'scheduler' ? '⏱ Auto' : '👤 Manual'}
                    </span>

                    {entry.erdos_credential_label && (
                      <span className="px-2 py-0.5 rounded-md text-xs font-semibold shrink-0 bg-violet-100 dark:bg-violet-900/30 text-violet-700 dark:text-violet-300 border border-violet-200 dark:border-violet-700/40">
                        {entry.erdos_credential_label}
                      </span>
                    )}

                    <div className="flex items-center gap-1 text-xs text-slate-500 dark:text-slate-400 sm:ml-auto shrink-0">
                      <Clock className="w-3.5 h-3.5" />
                      {formatDate(entry.executed_at)}
                    </div>

                    <div className="text-slate-400 shrink-0">
                      {isExpanded ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                    </div>
                  </button>

                  <AnimatePresence initial={false}>
                    {isExpanded && (
                      <motion.div
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: 'auto', opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.2 }}
                        className="overflow-hidden"
                      >
                        <div className="px-5 pb-5 pt-2 space-y-4 bg-slate-50/50 dark:bg-slate-950/30">
                          {entry.error_msg && (
                            <div className="bg-rose-50 dark:bg-rose-900/10 border border-rose-200 dark:border-rose-800/40 rounded-xl p-3">
                              <p className="text-xs font-semibold text-rose-700 dark:text-rose-400 mb-1">Resumo de erro</p>
                              <p className="text-[13px] text-rose-600 dark:text-rose-300 font-mono break-words">{entry.error_msg}</p>
                            </div>
                          )}

                          {recErrors.length > 0 && (
                            <div className="bg-amber-50 dark:bg-amber-900/10 border border-amber-200 dark:border-amber-800/40 rounded-xl p-3 space-y-1">
                              <p className="text-xs font-semibold text-amber-700 dark:text-amber-400">Ocorrências no recebimento Hub-Erdos</p>
                              {recErrors.map((reErr, idx) => (
                                <p key={idx} className="text-[13px] text-amber-700 dark:text-amber-300 font-mono">
                                  [{reErr.credential || 'Geral'}{reErr.order ? ` · ${reErr.order}` : ''}] {reErr.error}
                                </p>
                              ))}
                            </div>
                          )}

                          {byCred.length > 0 && (
                            <div className="flex flex-wrap gap-2">
                              {byCred.map((bc, idx) => (
                                <div
                                  key={idx}
                                  className="px-3 py-2 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 text-xs"
                                >
                                  <span className="font-bold text-slate-800 dark:text-slate-200">{bc.label}</span>
                                  <span className="text-slate-500 dark:text-slate-400 ml-2">
                                    Hub: {bc.hub_total} · Novos: {bc.synced} · Atualizados: {bc.updated ?? 0}
                                  </span>
                                </div>
                              ))}
                            </div>
                          )}

                          {ordersList.length > 0 ? (
                            <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
                              <table className="w-full text-[13px]">
                                <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700">
                                  <tr>
                                    <th className="text-left px-3 py-2.5 text-xs font-bold text-slate-500 dark:text-slate-400">Pedido</th>
                                    <th className="text-left px-3 py-2.5 text-xs font-bold text-slate-500 dark:text-slate-400">Token</th>
                                    <th className="text-left px-3 py-2.5 text-xs font-bold text-slate-500 dark:text-slate-400">Recebimento</th>
                                    <th className="text-left px-3 py-2.5 text-xs font-bold text-slate-500 dark:text-slate-400">Hórus ERP</th>
                                    <th className="text-left px-3 py-2.5 text-xs font-bold text-slate-500 dark:text-slate-400">Retorno / Detalhe</th>
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                                  {ordersList.map((ord) => {
                                    const recMeta = RECEIVE_STATUS_LABELS[ord.receive_status] || RECEIVE_STATUS_LABELS.existing_pending;
                                    const horusMeta = HORUS_STATUS_LABELS[ord.horus_status] || HORUS_STATUS_LABELS.skipped;
                                    return (
                                      <tr key={ord.order_id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                                        <td className="px-3 py-2.5 whitespace-nowrap">
                                          <Link
                                            href={`/orders/dropship/${ord.order_id}`}
                                            className="inline-flex items-center gap-1 font-semibold text-indigo-600 dark:text-indigo-400 hover:underline"
                                          >
                                            {ord.external_reference || `#${ord.order_id}`}
                                            <ExternalLink className="w-3 h-3" />
                                          </Link>
                                        </td>
                                        <td className="px-3 py-2.5 text-slate-600 dark:text-slate-300 whitespace-nowrap">
                                          {ord.erdos_credential_label || '—'}
                                        </td>
                                        <td className="px-3 py-2.5 whitespace-nowrap">
                                          <span className={`inline-flex px-2 py-0.5 rounded-md text-xs font-semibold border ${recMeta.cls}`}>
                                            {recMeta.label}
                                          </span>
                                        </td>
                                        <td className="px-3 py-2.5 whitespace-nowrap">
                                          <span className={`inline-flex px-2 py-0.5 rounded-md text-xs font-semibold border ${horusMeta.cls}`}>
                                            {horusMeta.label}
                                          </span>
                                        </td>
                                        <td className="px-3 py-2.5 text-slate-600 dark:text-slate-300 max-w-md break-words">
                                          {ord.message || '—'}
                                        </td>
                                      </tr>
                                    );
                                  })}
                                </tbody>
                              </table>
                            </div>
                          ) : (
                            !entry.error_msg && (
                              <p className="text-[13px] text-slate-400 italic">Nenhum pedido movimentado nesta rodada.</p>
                            )
                          )}
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>
              );
            })}
          </div>
        )}

        {/* Paginação */}
        {totalPages > 1 && (
          <div className="flex items-center justify-between px-5 py-3 border-t border-slate-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/30">
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Pág. <span className="font-semibold text-slate-700 dark:text-slate-300">{currentPage}</span> de{' '}
              <span className="font-semibold text-slate-700 dark:text-slate-300">{totalPages}</span>
            </p>
            <div className="flex items-center gap-1">
              <button
                onClick={() => fetchLogs(Math.max(1, currentPage - 1))}
                disabled={currentPage === 1}
                className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-200 dark:hover:bg-slate-700 disabled:opacity-30 disabled:pointer-events-none transition-all"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              {Array.from({ length: Math.min(totalPages, 7) }, (_, i) => i + 1).map(p => (
                <button
                  key={p}
                  onClick={() => fetchLogs(p)}
                  className={`min-w-[28px] h-7 px-2 rounded-lg text-xs font-semibold transition-all ${
                    currentPage === p
                      ? 'bg-indigo-600 text-white shadow-sm'
                      : 'text-slate-600 dark:text-slate-400 hover:bg-slate-200 dark:hover:bg-slate-700'
                  }`}
                >
                  {p}
                </button>
              ))}
              <button
                onClick={() => fetchLogs(Math.min(totalPages, currentPage + 1))}
                disabled={currentPage === totalPages}
                className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-200 dark:hover:bg-slate-700 disabled:opacity-30 disabled:pointer-events-none transition-all"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
