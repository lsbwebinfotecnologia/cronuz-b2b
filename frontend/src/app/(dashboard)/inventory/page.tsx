'use client';

import { useState, useEffect, useMemo, useCallback } from 'react';
import Link from 'next/link';
import { motion } from 'framer-motion';
import {
  Boxes,
  Plus,
  CheckCircle2,
  Clock,
  FileText,
  ScanBarcode,
  Loader2,
  Layers,
  Search,
  Building2,
  Ban,
  ShieldCheck,
  MapPin,
  X,
  ArrowUpRight,
  AlertTriangle,
} from 'lucide-react';
import { getToken, getUser } from '@/lib/auth';
import { toast } from 'sonner';

type InventoryStatusType = 'EM_ANDAMENTO' | 'AUDITANDO' | 'FINALIZADO' | 'CANCELADO';
type StatusFilterType = 'EM_ANDAMENTO' | 'FINALIZADO' | 'AUDITANDO' | 'CANCELADO' | 'ALL';

interface InventoryItem {
  id: number;
  company_id: number;
  code: string;
  name: string;
  status: InventoryStatusType;
  description?: string;
  total_expected_skus: number;
  total_scanned_items: number;
  total_sessions: number;
  open_sessions: number;
  branch_name?: string | null;
  cod_local_estoque?: string | null;
  created_at: string;
  finalized_at?: string;
}

interface IsbnShelfMatch {
  isbn: string;
  location: string;
  quantity: number;
  count_1: number;
  count_2: number;
  count_3: number;
  has_divergence: boolean;
  operators?: string | null;
  last_scanned_at?: string | null;
  title?: string | null;
}

interface IsbnInventoryMatch {
  inventory_id: number;
  code: string;
  name: string;
  status: InventoryStatusType;
  branch_name?: string | null;
  cod_local_estoque?: string | null;
  created_at?: string | null;
  finalized_at?: string | null;
  total_quantity: number;
  shelves_count: number;
  has_divergence: boolean;
  shelves: IsbnShelfMatch[];
}

interface IsbnSearchResponse {
  query: string;
  normalized_isbn: string;
  status_filter: string;
  searched_inventories_count: number;
  total_inventories_found: number;
  total_shelves: number;
  total_quantity: number;
  matched_isbns?: string[];
  item?: {
    isbn: string;
    title: string;
    publisher?: string | null;
    category?: string | null;
  } | null;
  inventories: IsbnInventoryMatch[];
}

export default function InventoryListPage() {
  const [inventories, setInventories] = useState<InventoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  // Padrão: exibe somente os inventários em andamento
  const [statusFilter, setStatusFilter] = useState<StatusFilterType>('EM_ANDAMENTO');
  const [searchQuery, setSearchQuery] = useState('');

  // Pesquisa rápida de ISBN nos inventários do status filtrado
  const [isbnInput, setIsbnInput] = useState('');
  const [activeIsbnQuery, setActiveIsbnQuery] = useState('');
  const [searchingIsbn, setSearchingIsbn] = useState(false);
  const [isbnResult, setIsbnResult] = useState<IsbnSearchResponse | null>(null);

  const user = getUser();
  const companyId = user?.company_id;

  const runIsbnSearch = useCallback(
    async (isbnTerm: string, targetStatus: StatusFilterType) => {
      const cleanTerm = isbnTerm.trim();
      if (!companyId || !cleanTerm) return;
      setSearchingIsbn(true);
      try {
        const token = getToken();
        const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
        const params = new URLSearchParams({
          isbn: cleanTerm,
          status_filter: targetStatus,
        });
        const res = await fetch(
          `${baseUrl}/companies/${companyId}/inventory/search-isbn?${params.toString()}`,
          {
            headers: { Authorization: `Bearer ${token}` },
          }
        );
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || 'Erro ao pesquisar ISBN nos inventários.');
        }
        const data: IsbnSearchResponse = await res.json();
        setIsbnResult(data);
        setActiveIsbnQuery(cleanTerm);
      } catch (err: any) {
        toast.error(err.message || 'Falha ao consultar ISBN.');
      } finally {
        setSearchingIsbn(false);
      }
    },
    [companyId]
  );

  // Atualiza automaticamente a pesquisa de ISBN quando o usuário troca a aba de status
  useEffect(() => {
    if (activeIsbnQuery) {
      runIsbnSearch(activeIsbnQuery, statusFilter);
    }
  }, [statusFilter, activeIsbnQuery, runIsbnSearch]);

  function handleIsbnSearchSubmit(e: React.FormEvent) {
    e.preventDefault();
    const clean = isbnInput.trim();
    if (!clean) {
      toast.info('Digite ou bipe um ISBN para pesquisar.');
      return;
    }
    runIsbnSearch(clean, statusFilter);
  }

  function handleClearIsbnSearch() {
    setIsbnInput('');
    setActiveIsbnQuery('');
    setIsbnResult(null);
  }

  const statusFilterLabel = useMemo(() => {
    switch (statusFilter) {
      case 'EM_ANDAMENTO':
        return 'Em Andamento';
      case 'FINALIZADO':
        return 'Finalizados';
      case 'AUDITANDO':
        return 'Auditando';
      case 'CANCELADO':
        return 'Cancelados';
      default:
        return 'Todos';
    }
  }, [statusFilter]);

  useEffect(() => {
    async function fetchInventories() {
      if (!companyId) return;
      try {
        const token = getToken();
        const res = await fetch(
          `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/companies/${companyId}/inventory`,
          {
            headers: { Authorization: `Bearer ${token}` },
          }
        );
        if (res.ok) {
          const data = await res.json();
          setInventories(data);
        } else {
          toast.error('Erro ao carregar inventários.');
        }
      } catch {
        toast.error('Falha de conexão com a API.');
      } finally {
        setLoading(false);
      }
    }
    fetchInventories();
  }, [companyId]);

  const activeCount = inventories.filter((i) => i.status === 'EM_ANDAMENTO').length;
  const finalizedCount = inventories.filter((i) => i.status === 'FINALIZADO').length;
  const auditingCount = inventories.filter((i) => i.status === 'AUDITANDO').length;
  const canceledCount = inventories.filter((i) => i.status === 'CANCELADO').length;

  const filteredInventories = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return inventories.filter((inv) => {
      if (statusFilter !== 'ALL' && inv.status !== statusFilter) return false;
      if (!q) return true;
      return (
        inv.name.toLowerCase().includes(q) ||
        inv.code.toLowerCase().includes(q) ||
        (inv.description && inv.description.toLowerCase().includes(q)) ||
        (inv.branch_name && inv.branch_name.toLowerCase().includes(q))
      );
    });
  }, [inventories, statusFilter, searchQuery]);

  function getStatusMeta(status: InventoryStatusType) {
    switch (status) {
      case 'EM_ANDAMENTO':
        return {
          label: 'Em Andamento',
          className:
            'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20',
          pulse: true,
        };
      case 'AUDITANDO':
        return {
          label: 'Auditando',
          className:
            'bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20',
          pulse: false,
        };
      case 'CANCELADO':
        return {
          label: 'Cancelado',
          className:
            'bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20',
          pulse: false,
        };
      default:
        return {
          label: 'Finalizado',
          className:
            'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700',
          pulse: false,
        };
    }
  }

  return (
    <div className="p-4 sm:p-8 space-y-6 max-w-7xl mx-auto">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-2xl bg-teal-500/10 text-teal-600 dark:text-teal-400 border border-teal-500/20">
              <Boxes className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
                Módulo de Inventário
              </h1>
              <p className="text-sm text-slate-500 dark:text-slate-400">
                Gestão e contagem física de estoque com auditoria e suporte offline.
              </p>
            </div>
          </div>
        </div>

        <Link
          href="/inventory/new"
          className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-teal-600 hover:bg-teal-700 text-white font-medium shadow-sm transition-colors text-sm"
        >
          <Plus className="h-4 w-4" />
          Novo Inventário
        </Link>
      </div>

      {/* KPI Cards (clicáveis para filtrar rapidamente) */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <button
          type="button"
          onClick={() => setStatusFilter('EM_ANDAMENTO')}
          className={`text-left p-5 rounded-2xl border shadow-sm flex items-center justify-between transition-all ${
            statusFilter === 'EM_ANDAMENTO'
              ? 'border-teal-500 ring-2 ring-teal-500/20 bg-teal-50/70 dark:bg-teal-950/30'
              : 'border-teal-100 dark:border-teal-500/20 bg-teal-50/40 dark:bg-teal-950/15 hover:border-teal-300'
          }`}
        >
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-teal-600 dark:text-teal-400">
              Em Andamento
            </p>
            <p className="text-2xl font-bold text-teal-950 dark:text-teal-200 mt-1">{activeCount}</p>
          </div>
          <div className="p-3 rounded-xl bg-teal-500/20 text-teal-600 dark:text-teal-400">
            <Clock className="h-5 w-5" />
          </div>
        </button>

        <button
          type="button"
          onClick={() => setStatusFilter('FINALIZADO')}
          className={`text-left p-5 rounded-2xl border shadow-sm flex items-center justify-between transition-all ${
            statusFilter === 'FINALIZADO'
              ? 'border-indigo-500 ring-2 ring-indigo-500/20 bg-indigo-50/50 dark:bg-indigo-950/25'
              : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:border-slate-300'
          }`}
        >
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Finalizados</p>
            <p className="text-2xl font-bold text-slate-900 dark:text-white mt-1">{finalizedCount}</p>
          </div>
          <div className="p-3 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
            <CheckCircle2 className="h-5 w-5" />
          </div>
        </button>

        <button
          type="button"
          onClick={() => setStatusFilter('ALL')}
          className={`text-left p-5 rounded-2xl border shadow-sm flex items-center justify-between transition-all ${
            statusFilter === 'ALL'
              ? 'border-slate-500 ring-2 ring-slate-500/20 bg-slate-50 dark:bg-slate-800/70'
              : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:border-slate-300'
          }`}
        >
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Total Criados</p>
            <p className="text-2xl font-bold text-slate-900 dark:text-white mt-1">{inventories.length}</p>
          </div>
          <div className="p-3 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
            <Layers className="h-5 w-5" />
          </div>
        </button>
      </div>

      {/* Barra de Filtros por Status e Busca (Mobile First) */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 p-3 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-xs">
        <div className="flex items-center gap-1.5 overflow-x-auto pb-1 md:pb-0">
          <button
            type="button"
            onClick={() => setStatusFilter('EM_ANDAMENTO')}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-[13px] font-semibold whitespace-nowrap transition-colors ${
              statusFilter === 'EM_ANDAMENTO'
                ? 'bg-teal-600 text-white shadow-xs'
                : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
            }`}
          >
            <Clock className="h-3.5 w-3.5" />
            Em Andamento ({activeCount})
          </button>

          <button
            type="button"
            onClick={() => setStatusFilter('FINALIZADO')}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-[13px] font-semibold whitespace-nowrap transition-colors ${
              statusFilter === 'FINALIZADO'
                ? 'bg-indigo-600 text-white shadow-xs'
                : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
            }`}
          >
            <CheckCircle2 className="h-3.5 w-3.5" />
            Finalizados ({finalizedCount})
          </button>

          {auditingCount > 0 && (
            <button
              type="button"
              onClick={() => setStatusFilter('AUDITANDO')}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-[13px] font-semibold whitespace-nowrap transition-colors ${
                statusFilter === 'AUDITANDO'
                  ? 'bg-amber-600 text-white shadow-xs'
                  : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              Auditando ({auditingCount})
            </button>
          )}

          {canceledCount > 0 && (
            <button
              type="button"
              onClick={() => setStatusFilter('CANCELADO')}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-[13px] font-semibold whitespace-nowrap transition-colors ${
                statusFilter === 'CANCELADO'
                  ? 'bg-rose-600 text-white shadow-xs'
                  : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
              }`}
            >
              <Ban className="h-3.5 w-3.5" />
              Cancelados ({canceledCount})
            </button>
          )}

          <button
            type="button"
            onClick={() => setStatusFilter('ALL')}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-[13px] font-semibold whitespace-nowrap transition-colors ${
              statusFilter === 'ALL'
                ? 'bg-slate-800 dark:bg-slate-100 text-white dark:text-slate-900 shadow-xs'
                : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
            }`}
          >
            Todos ({inventories.length})
          </button>
        </div>

        <div className="relative w-full md:w-72">
          <Search className="h-4 w-4 absolute left-3 top-2.5 text-slate-400" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Buscar por nome, código ou filial..."
            className="w-full pl-9 pr-3 py-2 text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800/60 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-teal-500"
          />
        </div>
      </div>

      {/* Pesquisa Rápida por ISBN nos Inventários Filtrados */}
      <div className="rounded-2xl border border-indigo-200/80 dark:border-indigo-900/60 bg-white dark:bg-slate-900 shadow-xs overflow-hidden">
        <form
          onSubmit={handleIsbnSearchSubmit}
          className="p-3 sm:p-4 flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5 bg-indigo-50/40 dark:bg-indigo-950/20"
        >
          <div className="flex items-center gap-2 shrink-0">
            <div className="p-2 rounded-xl bg-indigo-600/10 text-indigo-600 dark:text-indigo-400">
              <ScanBarcode className="h-4 w-4" />
            </div>
            <div className="leading-tight">
              <div className="text-xs font-bold text-slate-800 dark:text-slate-100">
                Rastrear ISBN
              </div>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                Em: <strong className="text-indigo-600 dark:text-indigo-400">{statusFilterLabel}</strong>
              </div>
            </div>
          </div>

          <div className="relative flex-1">
            <input
              type="text"
              value={isbnInput}
              onChange={(e) => setIsbnInput(e.target.value)}
              placeholder="Digite ou bipe o ISBN para ver em quais inventários, prateleiras e quantidades foi contado..."
              className="w-full pl-3.5 pr-9 py-2.5 text-[13px] font-mono rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
            {(isbnInput || isbnResult) && (
              <button
                type="button"
                onClick={handleClearIsbnSearch}
                title="Limpar pesquisa de ISBN"
                className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>

          <button
            type="submit"
            disabled={searchingIsbn || !isbnInput.trim()}
            className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-[13px] font-semibold shadow-xs transition-colors shrink-0"
          >
            {searchingIsbn ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Search className="h-4 w-4" />
            )}
            <span>{searchingIsbn ? 'Buscando...' : 'Pesquisar ISBN'}</span>
          </button>
        </form>

        {/* Resultados da Pesquisa de ISBN */}
        {isbnResult && (
          <div className="p-4 border-t border-indigo-100 dark:border-slate-800 space-y-4">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pb-3 border-b border-slate-100 dark:border-slate-800">
              <div className="min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-mono text-xs font-bold px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-800 dark:text-slate-200">
                    ISBN: {isbnResult.item?.isbn || isbnResult.normalized_isbn}
                  </span>
                  <span className="text-xs font-semibold px-2.5 py-1 rounded-lg bg-indigo-50 dark:bg-indigo-950/50 text-indigo-700 dark:text-indigo-300">
                    Filtro: {statusFilterLabel} ({isbnResult.searched_inventories_count} inventário{isbnResult.searched_inventories_count === 1 ? '' : 's'})
                  </span>
                </div>
                {isbnResult.item?.title && (
                  <h3 className="text-sm sm:text-base font-bold text-slate-900 dark:text-white mt-1.5">
                    {isbnResult.item.title}
                  </h3>
                )}
                {isbnResult.item?.publisher && (
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    {isbnResult.item.publisher}
                    {isbnResult.item.category ? ` · ${isbnResult.item.category}` : ''}
                  </p>
                )}
              </div>

              <div className="flex items-center gap-2 sm:gap-3 flex-wrap shrink-0">
                <div className="px-3.5 py-2 rounded-xl bg-teal-50 dark:bg-teal-950/40 border border-teal-200/70 dark:border-teal-800 text-center">
                  <div className="text-xs font-semibold text-teal-700 dark:text-teal-300">Total Contado</div>
                  <div className="text-base font-bold text-teal-900 dark:text-teal-100">
                    {isbnResult.total_quantity.toLocaleString('pt-BR')} un.
                  </div>
                </div>
                <div className="px-3.5 py-2 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700 text-center">
                  <div className="text-xs font-semibold text-slate-500 dark:text-slate-400">Inventários</div>
                  <div className="text-base font-bold text-slate-900 dark:text-white">
                    {isbnResult.total_inventories_found}
                  </div>
                </div>
                <div className="px-3.5 py-2 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700 text-center">
                  <div className="text-xs font-semibold text-slate-500 dark:text-slate-400">Prateleiras</div>
                  <div className="text-base font-bold text-slate-900 dark:text-white">
                    {isbnResult.total_shelves}
                  </div>
                </div>
              </div>
            </div>

            {isbnResult.inventories.length === 0 ? (
              <div className="py-5 px-4 rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-dashed border-slate-200 dark:border-slate-700 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="text-[13px] text-slate-600 dark:text-slate-300">
                  Nenhuma contagem encontrada para o ISBN{' '}
                  <strong className="font-mono text-slate-900 dark:text-white">
                    {isbnResult.normalized_isbn || isbnResult.query}
                  </strong>{' '}
                  nos inventários com status <strong>{statusFilterLabel}</strong>.
                </div>
                {statusFilter !== 'ALL' && (
                  <button
                    type="button"
                    onClick={() => setStatusFilter('ALL')}
                    className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-900 dark:bg-slate-100 dark:hover:bg-white text-white dark:text-slate-900 text-xs font-bold whitespace-nowrap transition-colors"
                  >
                    Pesquisar em Todos os Inventários
                  </button>
                )}
              </div>
            ) : (
              <div className="space-y-2.5">
                {isbnResult.inventories.map((invMatch) => {
                  const stMeta = getStatusMeta(invMatch.status);
                  return (
                    <div
                      key={invMatch.inventory_id}
                      className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/30 space-y-2.5"
                    >
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-xs font-mono font-bold text-teal-700 dark:text-teal-400 bg-teal-500/10 px-2 py-0.5 rounded-md">
                            {invMatch.code}
                          </span>
                          <span className="text-sm font-bold text-slate-900 dark:text-white">
                            {invMatch.name}
                          </span>
                          {invMatch.branch_name && (
                            <span className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 dark:text-indigo-400 bg-indigo-500/10 px-2 py-0.5 rounded-md">
                              <Building2 className="h-3 w-3" />
                              {invMatch.branch_name}
                              {invMatch.cod_local_estoque ? ` · L${invMatch.cod_local_estoque}` : ''}
                            </span>
                          )}
                          <span
                            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold ${stMeta.className}`}
                          >
                            {stMeta.label}
                          </span>
                        </div>

                        <div className="flex items-center gap-3 shrink-0">
                          <span className="text-sm font-bold text-teal-700 dark:text-teal-400">
                            {invMatch.total_quantity.toLocaleString('pt-BR')} un.
                          </span>
                          <Link
                            href={`/inventory/${invMatch.inventory_id}`}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 hover:border-indigo-400 text-xs font-semibold text-indigo-600 dark:text-indigo-400 transition-colors"
                          >
                            <span>Abrir</span>
                            <ArrowUpRight className="h-3.5 w-3.5" />
                          </Link>
                        </div>
                      </div>

                      <div className="flex flex-wrap gap-2">
                        {invMatch.shelves.map((sh, sIdx) => (
                          <div
                            key={`${invMatch.inventory_id}-${sh.isbn}-${sh.location}-${sIdx}`}
                            className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-xl border text-[13px] ${
                              sh.has_divergence
                                ? 'bg-amber-50 dark:bg-amber-950/30 border-amber-300 dark:border-amber-700'
                                : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700'
                            }`}
                          >
                            <MapPin className="h-3.5 w-3.5 text-indigo-500 shrink-0" />
                            <span className="font-mono font-bold text-slate-800 dark:text-slate-100">
                              {sh.location}
                            </span>
                            <span className="px-2 py-0.5 rounded-md bg-teal-500/10 text-teal-700 dark:text-teal-300 font-bold text-xs">
                              {sh.quantity.toLocaleString('pt-BR')} un.
                            </span>
                            {sh.has_divergence && (
                              <span
                                title={`Divergência entre contagens (1ª: ${sh.count_1}, 2ª: ${sh.count_2})`}
                                className="inline-flex items-center gap-1 text-xs font-semibold text-amber-700 dark:text-amber-400"
                              >
                                <AlertTriangle className="h-3.5 w-3.5" />
                                Div.
                              </span>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Lista de Inventários */}
      {loading ? (
        <div className="flex flex-col items-center justify-center h-64 gap-3">
          <Loader2 className="h-8 w-8 animate-spin text-teal-600" />
          <p className="text-sm text-slate-500">Carregando inventários...</p>
        </div>
      ) : filteredInventories.length === 0 ? (
        <div className="p-12 text-center rounded-2xl border border-dashed border-slate-300 dark:border-slate-800 bg-white/50 dark:bg-slate-900/50 space-y-2">
          <div className="inline-flex p-4 rounded-full bg-teal-500/10 text-teal-600 mb-2">
            <Boxes className="h-8 w-8" />
          </div>
          <h3 className="text-base font-bold text-slate-900 dark:text-white">
            {inventories.length === 0
              ? 'Nenhum inventário criado ainda'
              : statusFilter === 'EM_ANDAMENTO'
              ? 'Nenhum inventário em andamento no momento'
              : statusFilter === 'FINALIZADO'
              ? 'Nenhum inventário finalizado encontrado'
              : 'Nenhum inventário encontrado para este filtro'}
          </h3>
          <p className="text-sm text-slate-500 dark:text-slate-400 max-w-md mx-auto">
            {inventories.length === 0
              ? 'Clique em "Novo Inventário" no topo para abrir o primeiro inventário.'
              : statusFilter === 'EM_ANDAMENTO' && finalizedCount > 0
              ? `Você possui ${finalizedCount} inventário(s) finalizado(s). Clique na aba "Finalizados" acima para consultá-los.`
              : 'Altere o filtro de status ou limpe o campo de busca para visualizar outros inventários.'}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {filteredInventories.map((inv) => {
            const isEmAndamento = inv.status === 'EM_ANDAMENTO';
            const statusMeta = getStatusMeta(inv.status);
            return (
              <motion.div
                key={inv.id}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm overflow-hidden flex flex-col justify-between hover:shadow-md transition-shadow"
              >
                <div className="p-5 space-y-4">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="text-xs font-mono font-bold text-teal-600 dark:text-teal-400 bg-teal-500/10 px-2 py-0.5 rounded-md">
                          {inv.code}
                        </span>
                        {inv.branch_name && (
                          <span className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 dark:text-indigo-400 bg-indigo-500/10 px-2 py-0.5 rounded-md">
                            <Building2 className="h-3 w-3" />
                            {inv.branch_name}
                            {inv.cod_local_estoque ? ` · L${inv.cod_local_estoque}` : ''}
                          </span>
                        )}
                      </div>
                      <h3 className="font-bold text-slate-900 dark:text-white text-base mt-2 line-clamp-1">
                        {inv.name}
                      </h3>
                      {inv.description && (
                        <p className="text-xs text-slate-500 dark:text-slate-400 line-clamp-2 mt-1">
                          {inv.description}
                        </p>
                      )}
                    </div>

                    <span
                      className={`shrink-0 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold ${statusMeta.className}`}
                    >
                      {statusMeta.pulse && (
                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />
                      )}
                      {statusMeta.label}
                    </span>
                  </div>

                  {/* Métricas do Inventário */}
                  <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-100 dark:border-slate-800/80 text-xs">
                    <div>
                      <span className="text-slate-400">SKUs na Base:</span>
                      <p className="font-bold text-slate-800 dark:text-slate-200 text-sm">
                        {inv.total_expected_skus.toLocaleString('pt-BR')}
                      </p>
                    </div>
                    <div>
                      <span className="text-slate-400">Peças Bipadas:</span>
                      <p className="font-bold text-teal-600 dark:text-teal-400 text-sm">
                        {inv.total_scanned_items.toLocaleString('pt-BR')}
                      </p>
                    </div>
                    <div>
                      <span className="text-slate-400">Sessões:</span>
                      <p className="font-semibold text-slate-700 dark:text-slate-300">
                        {inv.total_sessions} ({inv.open_sessions} ativas)
                      </p>
                    </div>
                    <div>
                      <span className="text-slate-400">
                        {inv.status === 'FINALIZADO' && inv.finalized_at ? 'Finalizado em:' : 'Data de Abertura:'}
                      </span>
                      <p className="font-semibold text-slate-700 dark:text-slate-300">
                        {inv.status === 'FINALIZADO' && inv.finalized_at
                          ? new Date(inv.finalized_at).toLocaleDateString('pt-BR')
                          : new Date(inv.created_at).toLocaleDateString('pt-BR')}
                      </p>
                    </div>
                  </div>
                </div>

                {/* Ações */}
                <div className="p-3 bg-slate-50 dark:bg-slate-800/50 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between gap-2">
                  <Link
                    href={`/inventory/${inv.id}`}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[13px] font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-200 dark:hover:bg-slate-700 transition-colors"
                  >
                    <FileText className="h-3.5 w-3.5" />
                    Painel Gestor
                  </Link>

                  {isEmAndamento ? (
                    <Link
                      href={`/inventory/${inv.id}/count`}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-[13px] font-semibold transition-colors shadow-sm"
                    >
                      <ScanBarcode className="h-3.5 w-3.5" />
                      Bipar / Contar
                    </Link>
                  ) : (
                    <span className="text-xs text-slate-400 font-medium px-2">Somente Leitura</span>
                  )}
                </div>
              </motion.div>
            );
          })}
        </div>
      )}
    </div>
  );
}
