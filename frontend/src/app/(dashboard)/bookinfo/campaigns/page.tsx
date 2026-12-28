'use client';

import { useState, useEffect, useCallback, useRef } from 'react';
import Link from 'next/link';
import * as XLSX from 'xlsx';
import { toast } from 'sonner';
import { getToken } from '@/lib/auth';
import {
  FileSpreadsheet,
  Upload,
  CheckCircle2,
  Clock,
  Trash2,
  ChevronDown,
  ChevronUp,
  RotateCcw,
  Download,
  ExternalLink,
  Search,
  Building2,
  Package,
  Layers,
  X,
  AlertCircle,
  Loader2,
  RefreshCw,
} from 'lucide-react';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
const MAX_FILE_BYTES = 10 * 1024 * 1024; // 10 MB (AGENTS.md Regra 1)

interface CampaignSummary {
  id: number;
  name: string;
  filename?: string | null;
  status: 'EM_ANDAMENTO' | 'FINALIZADA';
  notes?: string | null;
  total_rows: number;
  total_cnpjs: number;
  reconciled_cnpjs: number;
  pending_cnpjs: number;
  total_items: number;
  reconciled_items: number;
  total_units: number;
  reconciled_units: number;
  pending_units: number;
  progress_pct: number;
  linked_orders_count: number;
  created_at?: string | null;
  finished_at?: string | null;
}

interface CampaignCnpjItem {
  id: number;
  isbn13: string;
  title?: string | null;
  expected_qty: number;
  reconciled_qty: number;
  pending_qty: number;
  source_rows: number;
  status: 'PENDENTE' | 'PARCIAL' | 'CONCILIADO';
}

interface CampaignCnpjGroup {
  cnpj: string;
  customer_name: string;
  has_erp_customer: boolean;
  total_items: number;
  reconciled_items: number;
  total_units: number;
  reconciled_units: number;
  pending_units: number;
  status: 'PENDENTE' | 'PARCIAL' | 'CONCILIADO';
  reconciled_orders: {
    id: number;
    order_external_id: string;
    pedido_cliente?: string | null;
    matched_isbns: number;
    matched_units: number;
    reconciled_at?: string | null;
  }[];
  items: CampaignCnpjItem[];
}

function formatCnpj(cnpj: string) {
  const clean = (cnpj || '').replace(/\D/g, '');
  if (clean.length === 14) {
    return clean.replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})/, '$1.$2.$3/$4-$5');
  }
  return cnpj;
}

export default function BookinfoCampaignsPage() {
  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);
  const [activeCount, setActiveCount] = useState(0);
  const [finishedCount, setFinishedCount] = useState(0);
  const [statusFilter, setStatusFilter] = useState<'EM_ANDAMENTO' | 'FINALIZADA' | 'ALL'>('EM_ANDAMENTO');
  const [loading, setLoading] = useState(true);

  // Upload Modal
  const [showUploadModal, setShowUploadModal] = useState(false);
  const [campaignName, setCampaignName] = useState('');
  const [campaignNotes, setCampaignNotes] = useState('');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Detalhes da Campanha selecionada
  const [selectedCampaignId, setSelectedCampaignId] = useState<number | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailCampaign, setDetailCampaign] = useState<CampaignSummary | null>(null);
  const [detailCnpjs, setDetailCnpjs] = useState<CampaignCnpjGroup[]>([]);
  const [detailSearch, setDetailSearch] = useState('');
  const [expandedCnpjs, setExpandedCnpjs] = useState<Record<string, boolean>>({});
  const [updatingStatusId, setUpdatingStatusId] = useState<number | null>(null);
  const [deletingId, setDeletingId] = useState<number | null>(null);

  const fetchCampaigns = useCallback(async (targetStatus = statusFilter) => {
    setLoading(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/campaigns?status=${targetStatus}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Falha ao carregar campanhas.');
      }
      const data = await res.json();
      setCampaigns(data.campaigns || []);
      setActiveCount(Number(data.active_count || 0));
      setFinishedCount(Number(data.finished_count || 0));
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao buscar campanhas.');
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    fetchCampaigns(statusFilter);
  }, [statusFilter, fetchCampaigns]);

  const fetchCampaignDetail = useCallback(async (campId: number) => {
    setSelectedCampaignId(campId);
    setDetailLoading(true);
    setDetailSearch('');
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/campaigns/${campId}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Falha ao carregar detalhes da campanha.');
      }
      const data = await res.json();
      setDetailCampaign(data.campaign || null);
      setDetailCnpjs(data.cnpjs || []);
      setExpandedCnpjs({});
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao abrir detalhes da campanha.');
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const handleDownloadTemplate = () => {
    const sampleRows = [
      {
        CNPJ: '12.345.678/0001-90',
        Cliente: 'Livraria Exemplo Ltda',
        ISBN: '9788535914849',
        Titulo: 'Exemplo de Livro 01',
        Quantidade: 10,
      },
      {
        CNPJ: '12.345.678/0001-90',
        Cliente: 'Livraria Exemplo Ltda',
        ISBN: '9788535914849',
        Titulo: 'Exemplo de Livro 01',
        Quantidade: 5,
      },
      {
        CNPJ: '98.765.432/0001-10',
        Cliente: 'Livraria Parceira S/A',
        ISBN: '9786555601234',
        Titulo: 'Exemplo de Livro 02',
        Quantidade: 8,
      },
    ];
    const ws = XLSX.utils.json_to_sheet(sampleRows);
    ws['!cols'] = [{ wch: 22 }, { wch: 28 }, { wch: 18 }, { wch: 32 }, { wch: 12 }];
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, 'Campanha_Consolidada');
    XLSX.writeFile(wb, 'modelo_campanha_bookinfo.xlsx');
  };

  const handleSelectFile = (file: File | null) => {
    setUploadError(null);
    if (!file) {
      setSelectedFile(null);
      return;
    }
    const lower = file.name.toLowerCase();
    if (!lower.endsWith('.xlsx') && !lower.endsWith('.csv')) {
      setUploadError('Formato inválido. Selecione uma planilha .xlsx ou .csv.');
      setSelectedFile(null);
      return;
    }
    if (file.size > MAX_FILE_BYTES) {
      setUploadError('O arquivo excede o limite máximo permitido de 10 MB para planilhas.');
      setSelectedFile(null);
      return;
    }
    setSelectedFile(file);
    if (!campaignName.trim()) {
      const base = file.name.replace(/\.(xlsx|csv)$/i, '').replace(/[_-]+/g, ' ').trim();
      setCampaignName(base);
    }
  };

  const handleUploadSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFile) {
      setUploadError('Selecione uma planilha (.xlsx ou .csv).');
      return;
    }
    if (selectedFile.size > MAX_FILE_BYTES) {
      setUploadError('O arquivo excede o limite máximo permitido de 10 MB para planilhas.');
      return;
    }
    if (!campaignName.trim()) {
      setUploadError('Informe um nome para identificar esta campanha.');
      return;
    }

    setUploading(true);
    setUploadError(null);
    try {
      const token = getToken();
      const formData = new FormData();
      formData.append('file', selectedFile);
      formData.append('name', campaignName.trim());
      if (campaignNotes.trim()) {
        formData.append('notes', campaignNotes.trim());
      }

      const res = await fetch(`${API}/bookinfo/campaigns/upload`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        body: formData,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || 'Falha ao importar planilha da campanha.');
      }

      toast.success(data.message || 'Campanha importada com sucesso!');
      if (Number(data.skipped_rows || 0) > 0) {
        toast.info(`${data.skipped_rows} linha(s) incompleta(s) ou sem quantidade foram ignoradas.`);
      }
      setShowUploadModal(false);
      setCampaignName('');
      setCampaignNotes('');
      setSelectedFile(null);
      setStatusFilter('EM_ANDAMENTO');
      await fetchCampaigns('EM_ANDAMENTO');
      if (data.campaign?.id) {
        await fetchCampaignDetail(data.campaign.id);
      }
    } catch (err: any) {
      setUploadError(err?.message || 'Erro ao processar planilha.');
    } finally {
      setUploading(false);
    }
  };

  const handleToggleStatus = async (camp: CampaignSummary) => {
    const nextStatus = camp.status === 'EM_ANDAMENTO' ? 'FINALIZADA' : 'EM_ANDAMENTO';
    const confirmMsg =
      nextStatus === 'FINALIZADA'
        ? `Finalizar a campanha "${camp.name}"?\n\nPedidos desses CNPJs passarão a seguir o fluxo normal sem confrontar com esta planilha.`
        : `Reabrir a campanha "${camp.name}" como EM ANDAMENTO?\n\nEla voltará a confrontar automaticamente os pedidos desses CNPJs.`;
    if (!window.confirm(confirmMsg)) return;

    setUpdatingStatusId(camp.id);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/campaigns/${camp.id}/status`, {
        method: 'PATCH',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ status: nextStatus }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Falha ao atualizar status da campanha.');
      toast.success(data.message || 'Status atualizado!');
      await fetchCampaigns(statusFilter);
      if (selectedCampaignId === camp.id) {
        await fetchCampaignDetail(camp.id);
      }
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao alterar status.');
    } finally {
      setUpdatingStatusId(null);
    }
  };

  const handleDeleteCampaign = async (camp: CampaignSummary) => {
    if (!window.confirm(`Excluir definitivamente a campanha "${camp.name}" e todo o seu histórico de conciliação?`)) {
      return;
    }
    setDeletingId(camp.id);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/campaigns/${camp.id}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Falha ao excluir campanha.');
      toast.success(data.message || 'Campanha excluída.');
      if (selectedCampaignId === camp.id) {
        setSelectedCampaignId(null);
        setDetailCampaign(null);
        setDetailCnpjs([]);
      }
      await fetchCampaigns(statusFilter);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao excluir campanha.');
    } finally {
      setDeletingId(null);
    }
  };

  const filteredDetailCnpjs = detailCnpjs.filter((g) => {
    if (!detailSearch.trim()) return true;
    const q = detailSearch.trim().toLowerCase();
    const qDigits = q.replace(/\D/g, '');
    return (
      g.customer_name.toLowerCase().includes(q) ||
      (qDigits && g.cnpj.includes(qDigits)) ||
      g.items.some((it) => it.isbn13.includes(qDigits || q) || (it.title || '').toLowerCase().includes(q))
    );
  });

  return (
    <div className="p-4 sm:p-6 md:p-8 max-w-7xl mx-auto space-y-6">
      {/* Cabeçalho — Ação primária única no topo */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-xs font-semibold text-indigo-600 dark:text-indigo-400 mb-1">
            <Link href="/bookinfo/orders" className="hover:underline">
              Bookinfo Hub
            </Link>
            <span>/</span>
            <span>Campanhas Consolidadas</span>
          </div>
          <h1 className="text-xl sm:text-2xl font-bold text-slate-900 dark:text-white flex items-center gap-2.5">
            <FileSpreadsheet className="w-6 h-6 text-indigo-600 dark:text-indigo-400 shrink-0" />
            <span>Campanhas Bookinfo (Planilhas Consolidadas)</span>
          </h1>
          <p className="text-[13px] sm:text-sm text-slate-500 dark:text-slate-400 mt-1">
            Suba planilhas consolidadas (CNPJ + ISBN + Quantidade). Múltiplas campanhas podem rodar ao mesmo tempo e são confrontadas automaticamente ao abrir pedidos Bookinfo.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 shrink-0">
          <button
            type="button"
            onClick={handleDownloadTemplate}
            className="inline-flex items-center gap-2 px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 text-[13px] font-semibold transition cursor-pointer"
          >
            <Download className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
            <span>Modelo Excel</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setUploadError(null);
              setSelectedFile(null);
              setCampaignName('');
              setCampaignNotes('');
              setShowUploadModal(true);
            }}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 active:scale-[0.98] text-white text-[13px] font-bold shadow-sm transition cursor-pointer"
          >
            <Upload className="w-4 h-4" />
            <span>Nova Campanha (Planilha)</span>
          </button>
        </div>
      </div>

      {/* Abas de Status */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 dark:border-slate-800 pb-3">
        <div className="flex items-center gap-2 overflow-x-auto">
          <button
            type="button"
            onClick={() => setStatusFilter('EM_ANDAMENTO')}
            className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-xl text-[13px] font-bold transition cursor-pointer whitespace-nowrap ${
              statusFilter === 'EM_ANDAMENTO'
                ? 'bg-indigo-600 text-white shadow-sm'
                : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'
            }`}
          >
            <Clock className="w-4 h-4" />
            <span>Em Andamento</span>
            <span className={`px-2 py-0.5 rounded-full text-xs font-bold ${
              statusFilter === 'EM_ANDAMENTO' ? 'bg-white/20 text-white' : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200'
            }`}>
              {activeCount}
            </span>
          </button>

          <button
            type="button"
            onClick={() => setStatusFilter('FINALIZADA')}
            className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-xl text-[13px] font-bold transition cursor-pointer whitespace-nowrap ${
              statusFilter === 'FINALIZADA'
                ? 'bg-emerald-600 text-white shadow-sm'
                : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'
            }`}
          >
            <CheckCircle2 className="w-4 h-4" />
            <span>Finalizadas</span>
            <span className={`px-2 py-0.5 rounded-full text-xs font-bold ${
              statusFilter === 'FINALIZADA' ? 'bg-white/20 text-white' : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200'
            }`}>
              {finishedCount}
            </span>
          </button>

          <button
            type="button"
            onClick={() => setStatusFilter('ALL')}
            className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-xl text-[13px] font-bold transition cursor-pointer whitespace-nowrap ${
              statusFilter === 'ALL'
                ? 'bg-slate-900 dark:bg-slate-100 text-white dark:text-slate-900 shadow-sm'
                : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'
            }`}
          >
            <Layers className="w-4 h-4" />
            <span>Todas ({activeCount + finishedCount})</span>
          </button>
        </div>

        <button
          type="button"
          onClick={() => fetchCampaigns(statusFilter)}
          disabled={loading}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 text-[13px] font-semibold transition cursor-pointer disabled:opacity-50"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          <span>Atualizar</span>
        </button>
      </div>

      {/* Lista de Campanhas */}
      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {[1, 2].map((n) => (
            <div key={n} className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-5 animate-pulse space-y-3">
              <div className="h-5 w-48 bg-slate-200 dark:bg-slate-800 rounded" />
              <div className="h-3.5 w-64 bg-slate-100 dark:bg-slate-800/60 rounded" />
              <div className="h-2.5 w-full bg-slate-100 dark:bg-slate-800 rounded-full" />
            </div>
          ))}
        </div>
      ) : campaigns.length === 0 ? (
        <div className="bg-white dark:bg-slate-900 border border-dashed border-slate-300 dark:border-slate-700 rounded-2xl p-10 text-center space-y-2">
          <FileSpreadsheet className="w-10 h-10 text-slate-400 mx-auto" />
          <h3 className="text-base font-bold text-slate-800 dark:text-slate-100">
            {statusFilter === 'EM_ANDAMENTO'
              ? 'Nenhuma campanha em andamento'
              : statusFilter === 'FINALIZADA'
              ? 'Nenhuma campanha finalizada ainda'
              : 'Nenhuma campanha cadastrada'}
          </h3>
          <p className="text-[13px] text-slate-500 dark:text-slate-400 max-w-md mx-auto">
            Use o botão <strong>&quot;Nova Campanha (Planilha)&quot;</strong> no topo para importar uma planilha consolidada (CNPJ, ISBN e Quantidade).
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {campaigns.map((camp) => {
            const isSelected = selectedCampaignId === camp.id;
            const isActive = camp.status === 'EM_ANDAMENTO';
            return (
              <div
                key={camp.id}
                className={`bg-white dark:bg-slate-900 rounded-2xl border p-5 transition-all flex flex-col justify-between gap-4 ${
                  isSelected
                    ? 'border-indigo-500 ring-2 ring-indigo-500/20 shadow-md'
                    : 'border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700 shadow-sm'
                }`}
              >
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="text-base font-bold text-slate-900 dark:text-white truncate">
                          {camp.name}
                        </h3>
                        <span
                          className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-bold border ${
                            isActive
                              ? 'bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-950/50 dark:text-indigo-300 dark:border-indigo-800'
                              : 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800'
                          }`}
                        >
                          {isActive ? <Clock className="w-3.5 h-3.5" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
                          {isActive ? 'Em Andamento' : 'Finalizada'}
                        </span>
                      </div>
                      <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 truncate">
                        Arquivo: <span className="font-mono">{camp.filename || '—'}</span>
                        {camp.created_at && (
                          <> • Criada em {new Date(camp.created_at).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })}</>
                        )}
                      </p>
                      {camp.notes && (
                        <p className="text-xs text-slate-600 dark:text-slate-300 mt-1 line-clamp-2">
                          {camp.notes}
                        </p>
                      )}
                    </div>
                  </div>

                  {/* Barra de Progresso */}
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs font-semibold">
                      <span className="text-slate-600 dark:text-slate-300">Progresso da Conciliação</span>
                      <span className="text-indigo-600 dark:text-indigo-400 font-bold">
                        {camp.progress_pct.toFixed(1)}% ({camp.reconciled_units}/{camp.total_units} un.)
                      </span>
                    </div>
                    <div className="w-full h-2.5 bg-slate-100 dark:bg-slate-800 rounded-full overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all duration-300 ${
                          camp.progress_pct >= 100 ? 'bg-emerald-500' : 'bg-indigo-600'
                        }`}
                        style={{ width: `${Math.min(100, camp.progress_pct)}%` }}
                      />
                    </div>
                  </div>

                  {/* Métricas */}
                  <div className="grid grid-cols-3 gap-2 pt-1">
                    <div className="bg-slate-50 dark:bg-slate-800/50 rounded-xl p-2.5 border border-slate-100 dark:border-slate-800">
                      <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 block">CNPJs</span>
                      <span className="text-sm font-bold text-slate-900 dark:text-white">
                        {camp.reconciled_cnpjs}/{camp.total_cnpjs}
                      </span>
                    </div>
                    <div className="bg-slate-50 dark:bg-slate-800/50 rounded-xl p-2.5 border border-slate-100 dark:border-slate-800">
                      <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 block">ISBNs</span>
                      <span className="text-sm font-bold text-slate-900 dark:text-white">
                        {camp.reconciled_items}/{camp.total_items}
                      </span>
                    </div>
                    <div className="bg-slate-50 dark:bg-slate-800/50 rounded-xl p-2.5 border border-slate-100 dark:border-slate-800">
                      <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 block">Pedidos</span>
                      <span className="text-sm font-bold text-slate-900 dark:text-white">
                        {camp.linked_orders_count}
                      </span>
                    </div>
                  </div>
                </div>

                {/* Rodapé de Ações */}
                <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-100 dark:border-slate-800">
                  <button
                    type="button"
                    onClick={() => fetchCampaignDetail(camp.id)}
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-800 dark:text-slate-100 text-[13px] font-semibold transition cursor-pointer"
                  >
                    <Building2 className="w-4 h-4 text-indigo-500" />
                    <span>{isSelected ? 'Recarregar CNPJs' : 'Ver CNPJs e Itens'}</span>
                  </button>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={updatingStatusId === camp.id}
                      onClick={() => handleToggleStatus(camp)}
                      className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-[13px] font-bold transition cursor-pointer disabled:opacity-50 ${
                        isActive
                          ? 'bg-emerald-600 hover:bg-emerald-700 text-white shadow-sm'
                          : 'bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800'
                      }`}
                    >
                      {updatingStatusId === camp.id ? (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      ) : isActive ? (
                        <CheckCircle2 className="w-4 h-4" />
                      ) : (
                        <RotateCcw className="w-4 h-4" />
                      )}
                      <span>{isActive ? 'Finalizar Campanha' : 'Reabrir'}</span>
                    </button>

                    <button
                      type="button"
                      disabled={deletingId === camp.id}
                      onClick={() => handleDeleteCampaign(camp)}
                      className="p-2 rounded-xl border border-rose-200 dark:border-rose-900/60 text-rose-600 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-950/40 transition cursor-pointer disabled:opacity-50"
                      title="Excluir campanha"
                    >
                      {deletingId === camp.id ? <Loader2 className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />}
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Painel Detalhado da Campanha Selecionada (CNPJs & ISBNs) */}
      {selectedCampaignId && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl shadow-sm overflow-hidden">
          <div className="p-4 sm:p-5 border-b border-slate-200 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-slate-50/70 dark:bg-slate-800/40">
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <Package className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
                <span>Detalhamento por CNPJ — {detailCampaign?.name || 'Carregando...'}</span>
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Clique em um CNPJ para ver os ISBNs consolidados da planilha, o saldo conciliado e os pedidos Bookinfo vinculados.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={detailSearch}
                  onChange={(e) => setDetailSearch(e.target.value)}
                  placeholder="Filtrar CNPJ, cliente ou ISBN..."
                  className="pl-9 pr-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/40 w-full sm:w-64"
                />
              </div>
              <button
                type="button"
                onClick={() => {
                  setSelectedCampaignId(null);
                  setDetailCampaign(null);
                  setDetailCnpjs([]);
                }}
                className="p-2 rounded-xl text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer"
                title="Fechar detalhamento"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
          </div>

          {detailLoading ? (
            <div className="p-10 flex items-center justify-center gap-2 text-[13px] text-slate-500">
              <Loader2 className="w-5 h-5 animate-spin text-indigo-600" />
              <span>Carregando CNPJs da campanha...</span>
            </div>
          ) : filteredDetailCnpjs.length === 0 ? (
            <div className="p-8 text-center text-[13px] text-slate-500">
              Nenhum CNPJ encontrado com esse filtro.
            </div>
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {filteredDetailCnpjs.map((grp) => {
                const isOpen = Boolean(expandedCnpjs[grp.cnpj]);
                const badgeCls =
                  grp.status === 'CONCILIADO'
                    ? 'bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800'
                    : grp.status === 'PARCIAL'
                    ? 'bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800'
                    : 'bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700';

                return (
                  <div key={grp.cnpj} className="bg-white dark:bg-slate-900">
                    <button
                      type="button"
                      onClick={() => setExpandedCnpjs((prev) => ({ ...prev, [grp.cnpj]: !prev[grp.cnpj] }))}
                      className="w-full px-4 sm:px-5 py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-slate-50 dark:hover:bg-slate-800/40 transition text-left cursor-pointer"
                    >
                      <div className="space-y-1 min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-bold text-slate-900 dark:text-white">
                            {grp.customer_name}
                          </span>
                          <span className="font-mono text-xs px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700">
                            {formatCnpj(grp.cnpj)}
                          </span>
                          <span className={`text-xs font-bold px-2.5 py-0.5 rounded-full border ${badgeCls}`}>
                            {grp.status === 'CONCILIADO' ? 'Conciliado' : grp.status === 'PARCIAL' ? 'Parcial' : 'Pendente'}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500 dark:text-slate-400">
                          <span>
                            ISBNs: <strong className="text-slate-700 dark:text-slate-200">{grp.reconciled_items}/{grp.total_items}</strong>
                          </span>
                          <span>
                            Unidades: <strong className="text-slate-700 dark:text-slate-200">{grp.reconciled_units}/{grp.total_units}</strong>
                            {grp.pending_units > 0 && (
                              <span className="text-amber-600 dark:text-amber-400 font-semibold ml-1">
                                ({grp.pending_units} pendente{grp.pending_units > 1 ? 's' : ''})
                              </span>
                            )}
                          </span>
                          {grp.reconciled_orders.length > 0 && (
                            <span>
                              Pedidos conciliados: <strong className="text-indigo-600 dark:text-indigo-400">{grp.reconciled_orders.length}</strong>
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        <Link
                          href={`/bookinfo/orders`}
                          onClick={(e) => e.stopPropagation()}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-indigo-200 dark:border-indigo-800 bg-indigo-50/70 dark:bg-indigo-950/40 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-100 text-xs font-semibold transition"
                          title="Ir para Pedidos Bookinfo"
                        >
                          <ExternalLink className="w-3.5 h-3.5" />
                          <span>Pedidos</span>
                        </Link>
                        {isOpen ? <ChevronUp className="w-5 h-5 text-slate-400" /> : <ChevronDown className="w-5 h-5 text-slate-400" />}
                      </div>
                    </button>

                    {isOpen && (
                      <div className="px-4 sm:px-5 pb-4 space-y-3 bg-slate-50/50 dark:bg-slate-950/30">
                        {grp.reconciled_orders.length > 0 && (
                          <div className="flex flex-wrap items-center gap-2 pt-2">
                            <span className="text-xs font-bold text-slate-500">Pedidos Bookinfo conciliados:</span>
                            {grp.reconciled_orders.map((ord) => (
                              <Link
                                key={ord.id}
                                href={`/bookinfo/orders/${ord.order_external_id}`}
                                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white dark:bg-slate-900 border border-indigo-200 dark:border-indigo-800 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-50 text-xs font-semibold transition"
                              >
                                <span>Bookinfo #{ord.order_external_id}</span>
                                <span className="text-slate-400">({ord.matched_units} un.)</span>
                                <ExternalLink className="w-3 h-3" />
                              </Link>
                            ))}
                          </div>
                        )}

                        <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
                          <table className="w-full text-left border-collapse">
                            <thead className="bg-slate-50 dark:bg-slate-800/70 border-b border-slate-200 dark:border-slate-800">
                              <tr className="text-xs font-bold text-slate-600 dark:text-slate-300">
                                <th className="px-3.5 py-2.5">ISBN</th>
                                <th className="px-3.5 py-2.5">Título</th>
                                <th className="px-3.5 py-2.5 text-center">Linhas Planilha</th>
                                <th className="px-3.5 py-2.5 text-right">Previsto</th>
                                <th className="px-3.5 py-2.5 text-right">Conciliado</th>
                                <th className="px-3.5 py-2.5 text-right">Pendente</th>
                                <th className="px-3.5 py-2.5 text-center">Status</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                              {grp.items.map((it) => (
                                <tr key={it.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                                  <td className="px-3.5 py-2.5 font-mono text-slate-700 dark:text-slate-200 whitespace-nowrap">
                                    {it.isbn13}
                                  </td>
                                  <td className="px-3.5 py-2.5 text-slate-800 dark:text-slate-100">
                                    {it.title || '—'}
                                  </td>
                                  <td className="px-3.5 py-2.5 text-center text-slate-500">
                                    {it.source_rows}
                                  </td>
                                  <td className="px-3.5 py-2.5 text-right font-mono font-bold text-slate-900 dark:text-white">
                                    {it.expected_qty}
                                  </td>
                                  <td className="px-3.5 py-2.5 text-right font-mono font-semibold text-emerald-700 dark:text-emerald-400">
                                    {it.reconciled_qty}
                                  </td>
                                  <td className="px-3.5 py-2.5 text-right font-mono font-semibold text-amber-700 dark:text-amber-400">
                                    {it.pending_qty}
                                  </td>
                                  <td className="px-3.5 py-2.5 text-center">
                                    <span
                                      className={`inline-flex px-2 py-0.5 rounded-full text-xs font-bold border ${
                                        it.status === 'CONCILIADO'
                                          ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800'
                                          : it.status === 'PARCIAL'
                                          ? 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800'
                                          : 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700'
                                      }`}
                                    >
                                      {it.status === 'CONCILIADO' ? 'OK' : it.status === 'PARCIAL' ? 'Parcial' : 'Pendente'}
                                    </span>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Modal: Nova Campanha (Upload de Planilha) */}
      {showUploadModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl shadow-2xl w-full max-w-lg overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Upload className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
                <h3 className="text-base font-bold text-slate-900 dark:text-white">
                  Nova Campanha (Planilha Consolidada)
                </h3>
              </div>
              <button
                type="button"
                disabled={uploading}
                onClick={() => setShowUploadModal(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleUploadSubmit} className="p-5 space-y-4">
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                  Nome da Campanha *
                </label>
                <input
                  type="text"
                  required
                  value={campaignName}
                  onChange={(e) => setCampaignName(e.target.value)}
                  placeholder="Ex: Campanha Volta às Aulas 2027 — Lote 1"
                  className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500/40"
                />
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                  Arquivo da Planilha (.xlsx ou .csv — Máx. 10 MB) *
                </label>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".xlsx,.csv"
                  onChange={(e) => handleSelectFile(e.target.files?.[0] || null)}
                  className="hidden"
                />
                <div
                  onClick={() => fileInputRef.current?.click()}
                  className="border-2 border-dashed border-slate-300 dark:border-slate-700 hover:border-indigo-500 dark:hover:border-indigo-400 rounded-2xl p-5 text-center cursor-pointer transition bg-slate-50/70 dark:bg-slate-950/40"
                >
                  <FileSpreadsheet className="w-8 h-8 text-indigo-500 mx-auto mb-2" />
                  {selectedFile ? (
                    <div className="space-y-1">
                      <p className="text-[13px] font-bold text-slate-900 dark:text-white break-all">
                        {selectedFile.name}
                      </p>
                      <p className="text-xs text-slate-500">
                        {(selectedFile.size / (1024 * 1024)).toFixed(2)} MB • Clique para trocar
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-1">
                      <p className="text-[13px] font-semibold text-slate-700 dark:text-slate-200">
                        Clique para selecionar a planilha Excel (.xlsx) ou CSV (.csv)
                      </p>
                      <p className="text-xs text-slate-500 dark:text-slate-400">
                        Colunas obrigatórias: <strong>CNPJ</strong>, <strong>ISBN</strong> e <strong>Quantidade</strong> (opcionais: Título, Cliente).
                      </p>
                    </div>
                  )}
                </div>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                  Observações (opcional)
                </label>
                <textarea
                  rows={2}
                  value={campaignNotes}
                  onChange={(e) => setCampaignNotes(e.target.value)}
                  placeholder="Ex: Livrarias da rede parceira com pedidos divididos por filial..."
                  className="w-full px-3.5 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500/40"
                />
              </div>

              <div className="rounded-xl bg-indigo-50/70 dark:bg-indigo-950/30 border border-indigo-100 dark:border-indigo-900/50 p-3 text-xs text-indigo-800 dark:text-indigo-200 space-y-1">
                <p className="font-bold">Como funciona a consolidação:</p>
                <p>
                  • Se o mesmo <strong>CNPJ + ISBN</strong> aparecer em várias linhas da planilha, as quantidades são somadas automaticamente.
                </p>
                <p>
                  • A campanha inicia como <strong>Em Andamento</strong> e confrontará os pedidos abertos na Bookinfo até você finalizá-la.
                </p>
              </div>

              {uploadError && (
                <div className="flex items-start gap-2 p-3 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-xs font-semibold text-rose-700 dark:text-rose-300">
                  <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>{uploadError}</span>
                </div>
              )}

              <div className="flex items-center justify-end gap-2.5 pt-2">
                <button
                  type="button"
                  disabled={uploading}
                  onClick={() => setShowUploadModal(false)}
                  className="px-4 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 text-[13px] font-semibold transition cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={uploading || !selectedFile}
                  className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold shadow-sm transition cursor-pointer disabled:opacity-50"
                >
                  {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
                  <span>{uploading ? 'Importando...' : 'Importar e Iniciar Campanha'}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
