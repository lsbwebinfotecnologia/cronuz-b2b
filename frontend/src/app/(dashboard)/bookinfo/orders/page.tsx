'use client';

import { useState, useEffect } from 'react';
import { getToken } from '@/lib/auth';
import { Layers, Search, Eye, Calendar, Filter, ArchiveX, CloudDownload, Loader2, DollarSign, Users, ShoppingBag, ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, Globe, X, RefreshCw, ArrowUpDown, FileSpreadsheet } from 'lucide-react';
import Link from 'next/link';
import { toast } from 'sonner';

export default function BookinfoOrdersPage() {
  const [orders, setOrders] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [syncingCnpj, setSyncingCnpj] = useState<string | null>(null);
  const [ackingOrderId, setAckingOrderId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const formatCnpj = (cnpj: string) => {
    if (!cnpj) return '';
    const clean = cnpj.replace(/\D/g, '');
    if (clean.length === 14) {
      return clean.replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})/, "$1.$2.$3/$4-$5");
    }
    return cnpj;
  };

  const parseBookinfoDate = (dateStr: string | null | undefined): Date | null => {
    if (!dateStr) return null;
    if (dateStr.includes('/')) {
      const parts = dateStr.split(' ');
      const dateParts = parts[0].split('/');
      if (dateParts.length === 3) {
        const day = parseInt(dateParts[0], 10);
        const month = parseInt(dateParts[1], 10) - 1;
        const year = parseInt(dateParts[2], 10);
        if (parts[1]) {
          const timeParts = parts[1].split(':');
          return new Date(year, month, day, parseInt(timeParts[0]||'0'), parseInt(timeParts[1]||'0'), parseInt(timeParts[2]||'0'));
        }
        return new Date(year, month, day);
      }
    }
    const d = new Date(dateStr);
    return isNaN(d.getTime()) ? null : d;
  };

  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [orderDir, setOrderDir] = useState<'desc' | 'asc'>('desc');
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(50);
  const [totalElements, setTotalElements] = useState(0);

  // Busca direta na API Bookinfo (CNPJ ou Nº Pedido Cliente, combinada com o Status)
  const [apiSearchInput, setApiSearchInput] = useState('');
  const [activeApiQuery, setActiveApiQuery] = useState<{ mode: 'cnpj' | 'pedido_cliente'; value: string } | null>(null);
  const [apiScanMeta, setApiScanMeta] = useState<{ scanned: number; available: number; truncated: boolean } | null>(null);
  const [activeCampaignCnpjs, setActiveCampaignCnpjs] = useState<Record<string, { campaign_id: number; campaign_name: string; pending_units: number; total_units: number }[]>>({});
  const [activeCampaignsCount, setActiveCampaignsCount] = useState<number>(0);
  const [campaignsModuleEnabled, setCampaignsModuleEnabled] = useState<boolean>(false);

  useEffect(() => {
    const loadActiveCampaigns = async () => {
      try {
        const token = getToken();
        const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/bookinfo/campaigns/active-cnpjs`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (res.ok) {
          const data = await res.json();
          setCampaignsModuleEnabled(Boolean(data.module_enabled));
          setActiveCampaignCnpjs(data.cnpjs || {});
          setActiveCampaignsCount(Number(data.active_campaigns_count || 0));
        }
      } catch (_) {}
    };
    loadActiveCampaigns();
  }, []);

  const fetchOrders = async (
    targetPage = page,
    targetPageSize = pageSize,
    targetStatus = statusFilter,
    targetApiQuery = activeApiQuery,
    forceRefresh = false,
    targetOrderDir = orderDir
  ) => {
    setLoading(true);
    setError(null);
    try {
      const token = getToken();
      const params = new URLSearchParams({
        pagina: String(targetPage),
        tamanho: String(targetPageSize),
        order_dir: targetOrderDir,
      });
      if (targetStatus && targetStatus !== 'ALL') {
        params.set('status', targetStatus);
      }
      if (targetApiQuery?.value) {
        if (targetApiQuery.mode === 'cnpj') {
          params.set('cnpj', targetApiQuery.value);
        } else {
          params.set('pedido_cliente', targetApiQuery.value);
        }
      }
      if (forceRefresh) {
        params.set('refresh', 'true');
      }

      const url = `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/bookinfo/orders?${params.toString()}`;
      
      const res = await fetch(url, {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      
      if (!res.ok) {
        let errorMsg = 'Falha ao buscar pedidos da Bookinfo';
        try {
          const errData = await res.json();
          if (errData.detail) errorMsg = errData.detail;
        } catch (_) {}
        throw new Error(errorMsg);
      }
      
      const data = await res.json();
      setOrders(data.itens || []);
      const parsedTotal = Number(data.total);
      setTotalElements(!Number.isNaN(parsedTotal) ? parsedTotal : (data.itens?.length || 0));
      if (targetApiQuery?.value) {
        setApiScanMeta({
          scanned: Number(data.api_total_scanned || 0),
          available: Number(data.api_total_available || 0),
          truncated: Boolean(data.api_truncated),
        });
      } else {
        setApiScanMeta(null);
      }
    } catch (err: any) {
      setError(err.message || 'Erro desconhecido');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchOrders(page, pageSize, statusFilter, activeApiQuery, false, orderDir);
  }, [page, pageSize, statusFilter, activeApiQuery, orderDir]);

  const handleTriggerApiSearch = (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const trimmed = apiSearchInput.trim();
    if (!trimmed) {
      if (activeApiQuery) {
        setActiveApiQuery(null);
        setPage(0);
      }
      return;
    }
    const digitsOnly = trimmed.replace(/\D/g, '');
    const looksLikeCnpj = /^[\d.\-\/\s]+$/.test(trimmed) && digitsOnly.length >= 4;
    const nextQuery: { mode: 'cnpj' | 'pedido_cliente'; value: string } = looksLikeCnpj
      ? { mode: 'cnpj', value: digitsOnly }
      : { mode: 'pedido_cliente', value: trimmed };

    setPage(0);
    // Se já era a mesma busca ativa, força refresh direto na API
    if (activeApiQuery && activeApiQuery.mode === nextQuery.mode && activeApiQuery.value === nextQuery.value) {
      fetchOrders(0, pageSize, statusFilter, nextQuery, true, orderDir);
    } else {
      setActiveApiQuery(nextQuery);
    }
  };

  const handleClearApiSearch = () => {
    setApiSearchInput('');
    setActiveApiQuery(null);
    setApiScanMeta(null);
    setPage(0);
  };

  const handleSyncCustomer = async (cnpj: string, fallbackName?: string) => {
    if (!cnpj) return;
    setSyncingCnpj(cnpj);
    
    try {
      const token = getToken();
      const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/bookinfo/customers/sync`, {
        method: 'POST',
        headers: { 
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({ cnpj, fallback_name: fallbackName })
      });
      
      const data = await res.json();
      
      if (!res.ok) {
        const errorMsg = typeof data.detail === 'string' ? data.detail : (data.message || 'Erro ao sincronizar cliente');
        throw new Error(errorMsg);
      }
      
      toast.success(data.message || 'Cliente sincronizado!');
      fetchOrders(); // refresh table
    } catch (err: any) {
      toast.error(err.message || 'Falha na comunicação com o Horus');
    } finally {
      setSyncingCnpj(null);
    }
  };

  const handleAcknowledgeOrder = async (orderId: string) => {
    if (!orderId) return;
    setAckingOrderId(orderId);
    
    try {
      const token = getToken();
      const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/bookinfo/orders/${orderId}/acknowledge`, {
        method: 'POST',
        headers: { 
          'Authorization': `Bearer ${token}`
        }
      });
      
      const data = await res.json();
      
      if (!res.ok) {
        throw new Error(data.detail || 'Erro ao sincronizar pedido');
      }
      
      toast.success(data.message || 'Pedido sincronizado com sucesso!');
      fetchOrders(page, pageSize, statusFilter, activeApiQuery, true); // refresh table bypassing scan cache
    } catch (err: any) {
      toast.error(err.message || 'Falha ao sincronizar pedido');
    } finally {
      setAckingOrderId(null);
    }
  };

  const filteredOrders = orders.filter(order => {
    const query = searchTerm.toLowerCase().trim();
    const queryDigits = query.replace(/\D/g, '');
    const orderCnpjDigits = String(order.cnpjComprador || '').replace(/\D/g, '');
    const matchesSearch = !query || 
      order.pedidoCliente?.toLowerCase().includes(query) || 
      order.nomeComprador?.toLowerCase().includes(query) || 
      order.cnpjComprador?.includes(query) ||
      (queryDigits.length >= 4 && orderCnpjDigits.includes(queryDigits)) ||
      String(order.id || '').includes(query) ||
      String(order.horus_pedido_venda || '').toLowerCase().includes(query) ||
      String(order.numeroPedidoERP || '').toLowerCase().includes(query) ||
      String(order.local_status || '').toLowerCase().includes(query);
      
    // Server-side handles status now, but we keep this for legacy ALL fallback if needed
    const matchesStatus = statusFilter === 'ALL' || order.status === statusFilter;
    
    return matchesSearch && matchesStatus;
  });

  return (
    <div className="p-8 max-w-7xl mx-auto">
      <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4 mb-8">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2 text-slate-900 dark:text-white">
            <Layers className="h-6 w-6 text-indigo-500" />
            Integração Bookinfo
          </h1>
          <p className="text-slate-500 dark:text-slate-400 mt-1">
            Gestão e Sincronização de Pedidos B2B
          </p>
        </div>

        {campaignsModuleEnabled && (
          <Link
            href="/bookinfo/campaigns"
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl border border-indigo-200 dark:border-indigo-800 bg-indigo-50/70 dark:bg-indigo-950/40 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-100 dark:hover:bg-indigo-900/50 text-[13px] font-bold transition shadow-xs"
          >
            <FileSpreadsheet className="w-4 h-4" />
            <span>Campanhas (Planilhas)</span>
            {activeCampaignsCount > 0 && (
              <span className="px-2 py-0.5 rounded-full bg-indigo-600 text-white text-xs font-bold">
                {activeCampaignsCount} ativa{activeCampaignsCount > 1 ? 's' : ''}
              </span>
            )}
          </Link>
        )}

      </div>

      {/* Quick Dashboard */}
      {!loading && !error && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6 mb-8">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm flex items-center gap-4">
            <div className="w-12 h-12 rounded-full bg-indigo-50 dark:bg-indigo-500/10 flex items-center justify-center text-indigo-600 dark:text-indigo-400">
              <ShoppingBag className="w-6 h-6" />
            </div>
            <div>
              <p className="text-sm font-medium text-slate-500 dark:text-slate-400">Total na Tela</p>
              <h3 className="text-2xl font-bold text-slate-900 dark:text-white">{filteredOrders.length}</h3>
            </div>
          </div>

          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm flex items-center gap-4">
            <div className="w-12 h-12 rounded-full bg-violet-50 dark:bg-violet-500/10 flex items-center justify-center text-violet-600 dark:text-violet-400">
              <Layers className="w-6 h-6" />
            </div>
            <div>
              <p className="text-sm font-medium text-slate-500 dark:text-slate-400">Com Pedido Hórus</p>
              <h3 className="text-2xl font-bold text-slate-900 dark:text-white">
                {filteredOrders.filter(o => o.horus_pedido_venda || (o.numeroPedidoERP && o.numeroPedidoERP !== 'Pendente')).length}
              </h3>
            </div>
          </div>
          
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm flex items-center gap-4">
            <div className="w-12 h-12 rounded-full bg-rose-50 dark:bg-rose-500/10 flex items-center justify-center text-rose-600 dark:text-rose-400">
              <Users className="w-6 h-6" />
            </div>
            <div>
              <p className="text-sm font-medium text-slate-500 dark:text-slate-400">Pendentes (Sinc. Cliente)</p>
              <h3 className="text-2xl font-bold text-slate-900 dark:text-white">{filteredOrders.filter(o => !o.enable).length}</h3>
            </div>
          </div>

          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm flex items-center gap-4">
            <div className="w-12 h-12 rounded-full bg-emerald-50 dark:bg-emerald-500/10 flex items-center justify-center text-emerald-600 dark:text-emerald-400">
              <DollarSign className="w-6 h-6" />
            </div>
            <div>
              <p className="text-sm font-medium text-slate-500 dark:text-slate-400">Faturamento (Tela)</p>
              <h3 className="text-2xl font-bold text-slate-900 dark:text-white">
                R$ {filteredOrders.reduce((acc, curr) => acc + (curr.valorTotal || 0), 0).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}
              </h3>
            </div>
          </div>
        </div>
      )}

      {error ? (
        <div className="bg-rose-50 border border-rose-200 text-rose-600 rounded-xl p-6 flex flex-col items-center justify-center text-center">
            <ArchiveX className="w-10 h-10 mb-2 opacity-50" />
            <h3 className="font-semibold text-lg">Erro na Integração</h3>
            <p className="text-sm mt-1 mb-4 max-w-xl">{error}</p>
            <div className="flex flex-wrap items-center justify-center gap-3">
              <button 
                  onClick={() => fetchOrders()}
                  className="px-4 py-2 bg-rose-600 text-white rounded-lg hover:bg-rose-700 text-sm font-medium transition"
              >
                  Tentar Novamente
              </button>
              {error.toLowerCase().includes('token') && (
                <Link
                  href="/settings/bookinfo"
                  className="px-4 py-2 bg-white border border-rose-300 text-rose-700 rounded-lg hover:bg-rose-100 text-sm font-medium transition"
                >
                  Ir para Configurações Bookinfo
                </Link>
              )}
            </div>
        </div>
      ) : (
        <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden flex flex-col h-[calc(100vh-220px)]">
          {/* Toolbar */}
          <div className="p-4 border-b border-slate-200 dark:border-slate-800 space-y-3 bg-slate-50/50 dark:bg-slate-800/20">
            <div className="flex flex-col lg:flex-row gap-3 justify-between items-stretch lg:items-center">
              {/* Busca Direta na API Bookinfo (CNPJ ou Nº Pedido Cliente + Status) */}
              <form onSubmit={handleTriggerApiSearch} className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 flex-1">
                <div className="relative flex-1 min-w-0">
                  <Globe className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-indigo-500" />
                  <input
                    type="text"
                    placeholder="Consultar direto na API Bookinfo por CNPJ ou Nº pedido..."
                    value={apiSearchInput}
                    onChange={(e) => setApiSearchInput(e.target.value)}
                    className="w-full pl-9 pr-8 py-2 bg-white dark:bg-slate-950 border border-indigo-200 dark:border-indigo-800/70 rounded-lg text-[13px] focus:ring-2 focus:ring-indigo-500/25 focus:border-indigo-500 transition-all dark:text-white"
                  />
                  {apiSearchInput && (
                    <button
                      type="button"
                      onClick={handleClearApiSearch}
                      title="Limpar consulta da API"
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 cursor-pointer"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  )}
                </div>

                <div className="relative sm:w-48 shrink-0">
                  <Filter className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
                  <select
                    value={statusFilter}
                    onChange={(e) => {
                      setStatusFilter(e.target.value);
                      setPage(0);
                    }}
                    className="w-full pl-9 pr-8 py-2 bg-white dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-lg text-[13px] appearance-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all dark:text-white cursor-pointer"
                  >
                    <option value="ALL">Todos os Status</option>
                    <option value="NOVO">Novo</option>
                    <option value="AGUARDANDO_PROCESSAMENTO">Aguardando Avaliação</option>
                    <option value="RECEBIDO">Recebido / Sincronizado</option>
                    <option value="PROCESSADO">Processado</option>
                    <option value="FATURADO">Faturado</option>
                    <option value="CONCLUIDO">Concluído</option>
                    <option value="RECUSADO">Recusado</option>
                  </select>
                </div>

                <div className="relative sm:w-48 shrink-0">
                  <ArrowUpDown className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
                  <select
                    value={orderDir}
                    onChange={(e) => {
                      setOrderDir(e.target.value as 'desc' | 'asc');
                      setPage(0);
                    }}
                    title="Ordenação dos pedidos por data de criação"
                    className="w-full pl-9 pr-8 py-2 bg-white dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-lg text-[13px] appearance-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all dark:text-white cursor-pointer"
                  >
                    <option value="desc">Mais recentes primeiro</option>
                    <option value="asc">Mais antigos primeiro</option>
                  </select>
                </div>

                <button
                  type="submit"
                  disabled={loading}
                  className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-semibold transition shadow-xs disabled:opacity-50 cursor-pointer shrink-0"
                >
                  {loading && activeApiQuery ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />}
                  <span>Buscar na API</span>
                </button>
              </form>

              {/* Filtro instantâneo na página atual (mantido intacto) */}
              <div className="relative w-full lg:w-72 shrink-0">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
                <input
                  type="text"
                  placeholder="Filtrar itens nesta página..."
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  className="w-full pl-9 pr-4 py-2 bg-white dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-lg text-[13px] focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all dark:text-white"
                />
              </div>
            </div>

            {/* Banner de Status quando Busca Direta na API está ativa */}
            {activeApiQuery && (
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 px-3.5 py-2 rounded-xl bg-indigo-50/80 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-800/70 text-xs">
                <div className="flex flex-wrap items-center gap-2 text-indigo-900 dark:text-indigo-200">
                  <Globe className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
                  <span className="font-bold">
                    Consulta API Bookinfo:
                  </span>
                  <span className="font-mono px-2 py-0.5 rounded bg-white dark:bg-slate-900 border border-indigo-200 dark:border-indigo-800 font-semibold">
                    {activeApiQuery.mode === 'cnpj'
                      ? `CNPJ ${formatCnpj(activeApiQuery.value)}`
                      : `Pedido Cliente: ${activeApiQuery.value}`}
                  </span>
                  <span>•</span>
                  <span>
                    Status: <strong>{statusFilter === 'ALL' ? 'Todos' : statusFilter}</strong>
                  </span>
                  {!loading && apiScanMeta && (
                    <>
                      <span>•</span>
                      <span>
                        <strong>{totalElements}</strong> encontrado(s)
                        {activeApiQuery.mode === 'cnpj' && apiScanMeta.scanned > 0 && (
                          <> (varridos <strong>{apiScanMeta.scanned}</strong> de <strong>{apiScanMeta.available}</strong> na API)</>
                        )}
                      </span>
                      {apiScanMeta.truncated && (
                        <span className="text-amber-700 dark:text-amber-300 font-semibold">
                          • Limite de varredura (1.500 pedidos) atingido — filtre por um Status específico para busca completa.
                        </span>
                      )}
                    </>
                  )}
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    disabled={loading}
                    onClick={() => fetchOrders(page, pageSize, statusFilter, activeApiQuery, true)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white dark:bg-slate-900 border border-indigo-200 dark:border-indigo-800 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-100 dark:hover:bg-indigo-900/40 font-semibold transition cursor-pointer disabled:opacity-50"
                    title="Atualizar dados direto na Bookinfo ignorando cache"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
                    <span>Atualizar</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleClearApiSearch}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 font-semibold transition cursor-pointer"
                  >
                    <X className="w-3.5 h-3.5" />
                    <span>Voltar à listagem</span>
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Table */}
          <div className="flex-1 overflow-auto bg-white dark:bg-slate-900">
            <table className="w-full text-left text-sm whitespace-nowrap">
              <thead className="sticky top-0 bg-slate-50 dark:bg-slate-800 z-10 shadow-sm">
                <tr>
                  <th className="px-6 py-4 font-semibold text-slate-600 dark:text-slate-300">Cliente & Pedido</th>
                  <th className="px-6 py-4 font-semibold text-slate-600 dark:text-slate-300">Resumo da Compra</th>
                  <th className="px-6 py-4 font-semibold text-slate-600 dark:text-slate-300">Status da Integração</th>
                  <th className="px-6 py-4 font-semibold text-slate-600 dark:text-slate-300 text-right">Ação</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/50">
                {loading ? (
                  Array.from({ length: 5 }).map((_, i) => (
                    <tr key={i} className="animate-pulse">
                      <td className="px-6 py-4">
                        <div className="h-4 bg-slate-200 dark:bg-slate-800 rounded w-48 mb-2"></div>
                        <div className="h-3 bg-slate-100 dark:bg-slate-800/50 rounded w-64"></div>
                      </td>
                      <td className="px-6 py-4">
                         <div className="h-4 bg-slate-200 dark:bg-slate-800 rounded w-32 mb-2"></div>
                         <div className="h-3 bg-slate-100 dark:bg-slate-800/50 rounded w-24"></div>
                      </td>
                      <td className="px-6 py-4">
                         <div className="h-6 bg-slate-200 dark:bg-slate-800 rounded w-24 mb-2"></div>
                         <div className="h-4 bg-slate-100 dark:bg-slate-800/50 rounded w-32"></div>
                      </td>
                      <td className="px-6 py-4 text-right"><div className="h-8 bg-slate-200 dark:bg-slate-800 rounded-lg w-28 ml-auto"></div></td>
                    </tr>
                  ))
                ) : filteredOrders.length > 0 ? (
                  filteredOrders.map((order, i) => (
                    <tr key={i} className="hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors group">
                      {/* COL 1: Cliente & Identificadores */}
                      <td className="px-6 py-4">
                        <div className="font-semibold text-slate-900 dark:text-white text-base flex flex-wrap items-center gap-2">
                            <span>{order.nomeComprador || 'Não informado'}</span>
                            {(() => {
                              const cnpjDigits = String(order.cnpjComprador || '').replace(/\D/g, '');
                              const matchedCamps = cnpjDigits ? activeCampaignCnpjs[cnpjDigits] : undefined;
                              if (!matchedCamps || matchedCamps.length === 0) return null;
                              const titleTip = matchedCamps.map((c) => `${c.campaign_name} (${c.pending_units}/${c.total_units} un. pend.)`).join(' | ');
                              return (
                                <span
                                  title={titleTip}
                                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-bold bg-indigo-100 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800"
                                >
                                  <FileSpreadsheet className="w-3.5 h-3.5" />
                                  {matchedCamps.length === 1 ? 'Campanha Ativa' : `${matchedCamps.length} Campanhas Ativas`}
                                </span>
                              );
                            })()}
                        </div>
                        <div className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 mb-2 flex flex-col sm:flex-row sm:items-center gap-2">
                            <span>CNPJ: {formatCnpj(order.cnpjComprador)}</span>
                            {!order.enable && (
                               <button
                                  onClick={() => handleSyncCustomer(order.cnpjComprador, order.nomeComprador)}
                                  disabled={syncingCnpj === order.cnpjComprador}
                                  className="inline-flex items-center gap-1.5 px-2 py-0.5 text-[10px] font-semibold rounded bg-emerald-50 text-emerald-700 hover:bg-emerald-100 dark:bg-emerald-500/10 dark:text-emerald-400 transition-colors border border-emerald-200 dark:border-emerald-500/20 w-fit"
                               >
                                  {syncingCnpj === order.cnpjComprador ? <Loader2 className="w-3 h-3 animate-spin" /> : <CloudDownload className="w-3 h-3" />}
                                  Sincronizar Cliente do ERP
                               </button>
                            )}
                        </div>
                        <div className="flex flex-wrap items-center gap-2 text-xs font-medium text-slate-500 bg-slate-100 dark:bg-slate-800/50 px-2.5 py-1.5 rounded-md w-fit border border-slate-200/50 dark:border-slate-800">
                            <span className="text-slate-700 dark:text-slate-300 flex items-center gap-1.5">Bookinfo <span className="font-bold">#{order.id}</span></span>
                            
                            {order.enable && ['NOVO', 'AGUARDANDO_PROCESSAMENTO'].includes(order.status) && (
                               <button
                                 onClick={() => handleAcknowledgeOrder(order.id)}
                                 disabled={ackingOrderId === order.id}
                                 className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-indigo-50 text-indigo-700 hover:bg-indigo-100 dark:bg-indigo-500/10 dark:text-indigo-400 transition-colors ml-1 border border-indigo-200 dark:border-indigo-500/20"
                               >
                                 {ackingOrderId === order.id ? <Loader2 className="w-3 h-3 animate-spin" /> : <ArchiveX className="w-3 h-3" />}
                                 Receber Pedido
                               </button>
                            )}
                            
                            <span className="text-slate-300 dark:text-slate-600">|</span>
                            {order.horus_pedido_venda || (order.numeroPedidoERP && order.numeroPedidoERP !== 'Pendente') ? (
                                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded font-bold text-[11px] bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-500/30">
                                    Hórus #{order.horus_pedido_venda || order.numeroPedidoERP}
                                </span>
                            ) : (
                                <span className="text-slate-400 dark:text-slate-500 text-xs">
                                    Hórus <span className="italic font-normal">Pendente</span>
                                </span>
                            )}
                            {order.pedidoCliente && (
                                <>
                                    <span className="text-slate-300 dark:text-slate-600">|</span>
                                    <span>Ref: <span className="font-bold">{order.pedidoCliente}</span></span>
                                </>
                            )}
                        </div>
                      </td>
                      
                      {/* COL 2: Resumo Financeiro & Data */}
                      <td className="px-6 py-4">
                        <div className="font-bold text-slate-900 dark:text-white flex items-baseline gap-1.5">
                            R$ {(order.valorTotal || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}
                        </div>
                        <div className="text-xs text-slate-500 mt-1 flex flex-col gap-1">
                            <span className="inline-flex items-center gap-1"><Layers className="w-3.5 h-3.5" /> {(order.itens || []).length} itens solicitados</span>
                            <span className="inline-flex items-center gap-1 text-slate-400"><Calendar className="w-3.5 h-3.5" /> {parseBookinfoDate(order.dataCriacao) ? parseBookinfoDate(order.dataCriacao)!.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : 'Data inválida'}</span>
                        </div>
                      </td>

                      {/* COL 3: Status da Integração & Situação Local */}
                      <td className="px-6 py-4">
                        <div className="flex flex-col gap-1.5 items-start">
                            {/* Badges Bookinfo */}
                            <div className="flex flex-wrap items-center gap-1.5">
                                {order.badge ? (
                                  <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold bg-${order.badge.slug}-100 text-${order.badge.slug}-700 dark:bg-${order.badge.slug}-500/10 dark:text-${order.badge.slug}-400 ring-1 ring-inset ring-${order.badge.slug}-500/20`}>
                                    {order.badge.label}
                                  </span>
                                ) : (
                                   <span className="text-slate-500 text-xs">{order.status}</span>
                                )}
                                {order.compraConsignacao === 'S' ? (
                                     <span className="inline-flex items-center px-2 py-0.5 rounded-md text-[10px] font-semibold bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-500">
                                       Consignado
                                     </span>
                                ) : (
                                     <span className="inline-flex items-center px-2 py-0.5 rounded-md text-[10px] font-semibold bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-400">
                                       Venda
                                     </span>
                                )}
                            </div>

                            {/* Situação Local / Hórus */}
                            {order.horus_pedido_venda || (order.numeroPedidoERP && order.numeroPedidoERP !== 'Pendente') ? (
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span className="inline-flex items-center gap-1 text-[11px] font-bold text-violet-700 dark:text-violet-300 bg-violet-50 dark:bg-violet-500/10 px-2 py-0.5 rounded border border-violet-200 dark:border-violet-500/20">
                                    <span className="w-1.5 h-1.5 rounded-full bg-violet-600"></span>
                                    Hórus #{order.horus_pedido_venda || order.numeroPedidoERP}
                                  </span>
                                  {order.local_status && (
                                    <span className={`inline-flex items-center px-2 py-0.5 rounded text-[10px] font-semibold border ${
                                      order.local_status === 'ANALISADO'
                                        ? 'bg-purple-50 text-purple-700 border-purple-200 dark:bg-purple-500/10 dark:text-purple-400 dark:border-purple-500/20'
                                        : order.local_status === 'PROCESSADO'
                                        ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-500/10 dark:text-emerald-400 dark:border-emerald-500/20'
                                        : order.local_status === 'SENT_TO_HORUS'
                                        ? 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-500/10 dark:text-blue-400 dark:border-blue-500/20'
                                        : order.local_status === 'INVOICED'
                                        ? 'bg-emerald-100 text-emerald-800 border-emerald-300 dark:bg-emerald-900/40 dark:text-emerald-400'
                                        : order.local_status === 'CANCELLED'
                                        ? 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-500/10 dark:text-rose-400 dark:border-rose-500/20'
                                        : order.local_status === 'CONCLUIDO'
                                        ? 'bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-300'
                                        : 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-400'
                                    }`}>
                                      {order.local_status === 'ANALISADO'
                                        ? 'Analisado no Horus'
                                        : order.local_status === 'PROCESSADO'
                                        ? 'Processado Local'
                                        : order.local_status === 'SENT_TO_HORUS'
                                        ? 'Integrado Horus'
                                        : order.local_status === 'INVOICED'
                                        ? 'Faturado'
                                        : order.local_status === 'CANCELLED'
                                        ? 'Cancelado Local'
                                        : order.local_status === 'CONCLUIDO'
                                        ? 'Concluído'
                                        : order.local_status}
                                    </span>
                                  )}
                                </div>
                            ) : order.validated_items_erp || order.local_status === 'ANALISADO' ? (
                                <div className="flex items-center gap-1.5 text-purple-700 dark:text-purple-400 text-xs font-medium bg-purple-50 dark:bg-purple-500/10 px-2 py-0.5 rounded border border-purple-200 dark:border-purple-500/20">
                                  <span className="w-1.5 h-1.5 rounded-full bg-purple-500"></span>
                                  Itens Analisados no Hórus (Sem Pedido ERP)
                                </div>
                            ) : order.local_status ? (
                                <div className="flex items-center gap-1.5 text-slate-600 dark:text-slate-400 text-[11px] font-medium bg-slate-100 dark:bg-slate-800 px-2 py-0.5 rounded border border-slate-200 dark:border-slate-700">
                                  <span className="w-1.5 h-1.5 rounded-full bg-slate-400"></span>
                                  Situação Local: {order.local_status}
                                </div>
                            ) : null}
                            
                            {/* Customer Sync Status */}
                            {order.enable ? (
                              <div className="flex items-center gap-1.5 text-emerald-600 dark:text-emerald-400 text-xs font-medium bg-emerald-50 dark:bg-emerald-500/10 px-2 py-0.5 rounded border border-emerald-100 dark:border-emerald-500/20">
                                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500"></span>
                                Cliente Vinculado (Horus)
                              </div>
                            ) : (
                              <div className="flex items-center gap-1.5 text-rose-500 dark:text-rose-400 text-xs font-medium bg-rose-50 dark:bg-rose-500/10 px-2 py-0.5 rounded border border-rose-100 dark:border-rose-500/20">
                                <span className="w-1.5 h-1.5 rounded-full bg-rose-500"></span>
                                Cliente Pendente
                              </div>
                            )}
                        </div>
                      </td>

                      {/* COL 4: Ações */}
                      <td className="px-6 py-4 text-right">
                          <Link 
                            href={`/bookinfo/orders/${order.id}`}
                            className="inline-flex items-center justify-center gap-2 px-4 py-2 text-sm font-semibold rounded-lg transition-all bg-white border border-slate-200 text-slate-700 hover:bg-slate-50 hover:text-indigo-600 hover:border-indigo-200 dark:bg-slate-800 dark:border-slate-700 dark:text-slate-300 dark:hover:text-indigo-400 dark:hover:border-indigo-500/50"
                          >
                            <Eye className="w-4 h-4" />
                            Detalhar
                          </Link>
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={4} className="px-6 py-12 text-center text-slate-500 dark:text-slate-400">
                      Nenhum pedido encontrado.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          {/* Rodapé de Paginação */}
          {totalElements > 0 && (
            <div className="p-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/40 flex flex-col sm:flex-row items-center justify-between gap-4 select-none">
              <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500 dark:text-slate-400">
                <span>
                  Mostrando <span className="font-semibold text-slate-700 dark:text-slate-200">{(page * pageSize) + 1}</span> a{' '}
                  <span className="font-semibold text-slate-700 dark:text-slate-200">{Math.min((page + 1) * pageSize, totalElements)}</span> de{' '}
                  <span className="font-semibold text-slate-700 dark:text-slate-200">{totalElements}</span> pedidos
                </span>

                <div className="flex items-center gap-1.5 border-l border-slate-200 dark:border-slate-700 pl-3">
                  <span>Itens por página:</span>
                  <select
                    value={pageSize}
                    onChange={(e) => {
                      setPageSize(Number(e.target.value));
                      setPage(0);
                    }}
                    className="bg-white dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded px-2 py-1 text-xs text-slate-700 dark:text-slate-200 font-medium cursor-pointer"
                  >
                    <option value={25}>25</option>
                    <option value={50}>50</option>
                    <option value={100}>100</option>
                  </select>
                </div>
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  onClick={() => setPage(0)}
                  disabled={page === 0 || loading}
                  title="Primeira Página"
                  className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed transition"
                >
                  <ChevronsLeft className="w-4 h-4" />
                </button>
                <button
                  onClick={() => setPage(prev => Math.max(0, prev - 1))}
                  disabled={page === 0 || loading}
                  title="Página Anterior"
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed transition"
                >
                  <ChevronLeft className="w-4 h-4" />
                  <span className="hidden sm:inline">Anterior</span>
                </button>

                <span className="px-3 py-1 text-xs font-semibold text-slate-700 dark:text-slate-300 bg-slate-100 dark:bg-slate-800 rounded-lg border border-slate-200 dark:border-slate-700">
                  Página {page + 1} de {Math.max(1, Math.ceil(totalElements / pageSize))}
                </span>

                <button
                  onClick={() => setPage(prev => Math.min(Math.max(0, Math.ceil(totalElements / pageSize) - 1), prev + 1))}
                  disabled={page >= Math.ceil(totalElements / pageSize) - 1 || loading}
                  title="Próxima Página"
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed transition"
                >
                  <span className="hidden sm:inline">Próxima</span>
                  <ChevronRight className="w-4 h-4" />
                </button>
                <button
                  onClick={() => setPage(Math.max(0, Math.ceil(totalElements / pageSize) - 1))}
                  disabled={page >= Math.ceil(totalElements / pageSize) - 1 || loading}
                  title="Última Página"
                  className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed transition"
                >
                  <ChevronsRight className="w-4 h-4" />
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
