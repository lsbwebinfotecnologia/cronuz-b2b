'use client';

import { useState, useEffect, use, useCallback } from 'react';
import { getToken } from '@/lib/auth';
import { useRouter } from 'next/navigation';
import {
  Layers, ArrowLeft, CheckCircle2, Play, Save, Info, AlertTriangle,
  AlertCircle, ShoppingCart, DollarSign, Wallet, CreditCard, Package,
  Sparkles, RefreshCw, Lock, Clock, ArrowUpDown,
  Search, ArrowUp, ArrowDown, SlidersHorizontal, FileSpreadsheet,
  Send, Check, X, ExternalLink, RotateCcw, XCircle, FileText, Download,
  ShieldCheck, Eye, EyeOff, CloudDownload, Truck, Landmark, Plus, Pencil, Trash2, Zap
} from 'lucide-react';
import Link from 'next/link';
import { toast } from 'sonner';
import * as XLSX from 'xlsx';
import { CurrencyInput } from '@/components/CurrencyInput';
import { BookinfoCampaignConfrontPanel } from '@/components/BookinfoCampaignConfrontPanel';

// ─── Helpers & Constantes ───────────────────────────────────────────────────

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

const SITUATION_LABELS: Record<string, string> = {
  reservado_total: 'Atender Total',
  atendimento_parcial_sem_reserva: 'Atend. Parcial',
  sem_estoque: 'Sem Estoque',
  esgotado: 'Esgotado',
  fora_catalogo: 'Fora de Catálogo',
  item_nao_comercializado: 'Não Comercializado',
  sem_cadastro_erp: 'Sem Cadastro no ERP',
  item_rejeitado: 'Rejeitado',
};

const SITUATION_STYLE: Record<string, string> = {
  reservado_total: 'bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-500/20 dark:text-emerald-400 dark:border-emerald-500/30',
  atendimento_parcial_sem_reserva: 'bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-500/20 dark:text-amber-400 dark:border-amber-500/30',
  sem_estoque: 'bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-500/20 dark:text-rose-400 dark:border-rose-500/30',
  esgotado: 'bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-500/20 dark:text-rose-400 dark:border-rose-500/30',
  fora_catalogo: 'bg-orange-100 text-orange-800 border-orange-200 dark:bg-orange-500/20 dark:text-orange-400 dark:border-orange-500/30',
  item_nao_comercializado: 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700',
  sem_cadastro_erp: 'bg-purple-100 text-purple-800 border-purple-200 dark:bg-purple-900/30 dark:text-purple-400 dark:border-purple-700',
  item_rejeitado: 'bg-red-100 text-red-800 border-red-200 dark:bg-red-900/30 dark:text-red-400 dark:border-red-700',
};

const SITUATION_BORDER: Record<string, string> = {
  reservado_total: 'border-l-4 border-l-emerald-500 dark:border-l-emerald-600',
  atendimento_parcial_sem_reserva: 'border-l-4 border-l-amber-500 dark:border-l-amber-600',
  sem_estoque: 'border-l-4 border-l-rose-500 dark:border-l-rose-600',
  esgotado: 'border-l-4 border-l-rose-500 dark:border-l-rose-600',
  fora_catalogo: 'border-l-4 border-l-orange-500 dark:border-l-orange-600',
  item_nao_comercializado: 'border-l-4 border-l-slate-400 dark:border-l-slate-600',
  sem_cadastro_erp: 'border-l-4 border-l-purple-500 dark:border-l-purple-600',
  item_rejeitado: 'border-l-4 border-l-red-600 dark:border-l-red-700',
};

const HORUS_STATUS_LABELS: Record<string, { label: string; desc: string; style: string }> = {
  LFT: { label: 'LFT - Liberado Faturamento', desc: 'Conferido fisicamente e liberado para faturar', style: 'bg-emerald-100 text-emerald-800 border-emerald-300 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-700' },
  FAT: { label: 'FAT - Faturado', desc: 'Conferido e nota fiscal gerada', style: 'bg-emerald-100 text-emerald-800 border-emerald-300 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-700' },
  DIG: { label: 'DIG - Em Digitação', desc: 'Pedido aguardando liberação para separação', style: 'bg-amber-100 text-amber-800 border-amber-300 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-700' },
  LIB: { label: 'LIB - Liberado Comercial', desc: 'Aprovado pelo comercial, aguardando separação', style: 'bg-blue-100 text-blue-800 border-blue-300 dark:bg-blue-950/40 dark:text-blue-300 dark:border-blue-700' },
  LEX: { label: 'LEX - Em Separação / Expedição', desc: 'Em processo de conferência física no depósito', style: 'bg-indigo-100 text-indigo-800 border-indigo-300 dark:bg-indigo-950/40 dark:text-indigo-300 dark:border-indigo-700' },
  CAN: { label: 'CAN - Cancelado', desc: 'Pedido cancelado no ERP', style: 'bg-rose-100 text-rose-800 border-rose-300 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-700' },
};

function SituationBadge({ situation, manual }: { situation: string; manual?: boolean }) {
  const label = SITUATION_LABELS[situation] || situation;
  const style = SITUATION_STYLE[situation] || 'bg-slate-100 text-slate-600 border-slate-200';
  return (
    <span className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[10px] font-bold border shadow-sm ${style}`}>
      {label}
      {manual && <span className="ml-0.5 text-[9px] opacity-75 font-normal">(manual)</span>}
    </span>
  );
}

function SummaryPill({
  situation,
  count,
  isSelected,
  onClick,
}: {
  situation: string;
  count: number;
  isSelected?: boolean;
  onClick?: () => void;
}) {
  const label = SITUATION_LABELS[situation] || situation;
  const style = SITUATION_STYLE[situation] || 'bg-slate-100 text-slate-600 border-slate-200';
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs font-bold transition-all shadow-sm cursor-pointer select-none active:scale-95 ${style} ${
        isSelected
          ? 'ring-2 ring-indigo-500 ring-offset-2 dark:ring-offset-slate-900 shadow-md scale-105 font-extrabold'
          : 'hover:opacity-90 hover:shadow opacity-85 hover:opacity-100'
      }`}
      title={`Filtrar por ${label}`}
    >
      <span>{label}</span>
      <span className={`font-extrabold text-xs px-1.5 py-0.5 rounded-md ${
        isSelected ? 'bg-indigo-600 text-white dark:bg-indigo-500' : 'bg-white/50 dark:bg-black/20'
      }`}>
        {count}
      </span>
    </button>
  );
}

// ─── Componente Principal ───────────────────────────────────────────────────

export default function BookinfoOrderDetailPage({ params: paramsPromise }: { params: Promise<{ id: string }> }) {
  const params = use(paramsPromise);
  const router = useRouter();

  const [orderData, setOrderData] = useState<any>(null);
  const [loading, setLoading]     = useState(true);
  const [activeTab, setActiveTab] = useState<'HORUS' | 'BOOKINFO' | 'SUGGESTIONS'>('HORUS');

  // Itens analisados (persistidos no BD)
  const [analysedItems, setAnalysedItems] = useState<any[]>([]);
  const [summary, setSummary]             = useState<Record<string, number>>({});
  const [lastAnalysedAt, setLastAnalysedAt] = useState<string | null>(null);

  // Sugestões comerciais
  const [suggestions, setSuggestions]               = useState<any[]>([]);
  const [loadingSuggestions, setLoadingSuggestions] = useState(false);

  // Filtros/Ordenação
  const [sortBy, setSortBy]       = useState<'title' | 'qty' | 'situation' | 'default'>('default');
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('asc');
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedSituation, setSelectedSituation] = useState<string | null>(null);

  // Modais de suporte UX
  const [showNotesModal, setShowNotesModal] = useState(false);
  const [showFinancialModal, setShowFinancialModal] = useState(false);
  const [showSendHorusModal, setShowSendHorusModal] = useState(false);
  const [useOrderDiscountOverride, setUseOrderDiscountOverride] = useState(false);
  const [supervisorPassword, setSupervisorPassword] = useState('');
  const [showSupervisorPassword, setShowSupervisorPassword] = useState(false);
  const [sendHorusError, setSendHorusError] = useState<string | null>(null);
  const [showCancelBookinfoModal, setShowCancelBookinfoModal] = useState(false);
  const [cancelBookinfoReason, setCancelBookinfoReason] = useState('');
  const [cancelBookinfoError, setCancelBookinfoError] = useState<string | null>(null);

  // Modal: Condições Comerciais Padrão no Horus Direct (UCadCliPoliticaDesc)
  const [showHorusPolicyModal, setShowHorusPolicyModal] = useState(false);
  const [loadingHorusPolicy, setLoadingHorusPolicy] = useState(false);
  const [savingHorusPolicy, setSavingHorusPolicy] = useState(false);
  const [horusPolicyError, setHorusPolicyError] = useState<string | null>(null);
  const [horusPolicyMeta, setHorusPolicyMeta] = useState<{ found: boolean; cod_cli?: number; nom_cli?: string } | null>(null);
  const [horusPolicyOptions, setHorusPolicyOptions] = useState<{
    formas_pagto: { cod_forma: number; nom_forma: string }[];
    transportadoras: { cod_transp: number; nom_transp: string }[];
    condicoes_prazo: { code: string; label: string }[];
    tipos_frete: { code: string; label: string }[];
  }>({
    formas_pagto: [],
    transportadoras: [],
    condicoes_prazo: [
      { code: 'DD', label: 'DD — Dias Diretos' },
      { code: 'DF', label: 'DF — Dias Fora' },
      { code: 'FS', label: 'FS — Fora a Semana' },
      { code: 'FD', label: 'FD — Fora a Dezena' },
      { code: 'FQ', label: 'FQ — Fora a Quinzena' },
      { code: 'FM', label: 'FM — Fora o Mês' },
    ],
    tipos_frete: [
      { code: 'E', label: 'Emitente' },
      { code: 'D', label: 'Destinatário' },
      { code: '', label: 'Informar Manualmente' },
    ],
  });
  const [horusPolicyForm, setHorusPolicyForm] = useState({
    vlr_desc_cli: 0,
    cod_forma: '' as string,
    prazo_vencimentos: '',
    condicao_pagamento: 'DD',
    desc_banco: '',
    desc_agencia: '',
    desc_contac: '',
    cod_transp: '' as string,
    tipo_frete: '',
  });
  const [transpSearch, setTranspSearch] = useState('');

  // Modal: Fluxo Sequencial em 1 Clique (Executar Fluxo)
  type FlowStepStatus = 'pending' | 'running' | 'done' | 'skipped' | 'error';
  interface FlowStepItem {
    key: string;
    label: string;
    status: FlowStepStatus;
    detail?: string;
  }
  const [showAutoFlowModal, setShowAutoFlowModal] = useState(false);
  const [autoFlowRunning, setAutoFlowRunning] = useState(false);
  const [autoFlowFinished, setAutoFlowFinished] = useState(false);
  const [autoFlowUseOrderDiscount, setAutoFlowUseOrderDiscount] = useState(false);
  const [autoFlowSupervisorPwd, setAutoFlowSupervisorPwd] = useState('');
  const [autoFlowSteps, setAutoFlowSteps] = useState<FlowStepItem[]>([]);

  // Módulo: Alterar Pedido Origem (Bookinfo) — Busca API Hórus, Adicionar & Editar Item
  const [showAddItemModal, setShowAddItemModal] = useState(false);
  const [horusCatalogQuery, setHorusCatalogQuery] = useState('');
  const [horusCatalogResults, setHorusCatalogResults] = useState<any[]>([]);
  const [searchingHorusCatalog, setSearchingHorusCatalog] = useState(false);
  const [horusCatalogSearched, setHorusCatalogSearched] = useState(false);
  const [horusCatalogError, setHorusCatalogError] = useState<string | null>(null);
  const [addItemDrafts, setAddItemDrafts] = useState<Record<string, { qty: number; discount: number }>>({});
  const [addingItemIsbn, setAddingItemIsbn] = useState<string | null>(null);

  const [editingOriginItem, setEditingOriginItem] = useState<any | null>(null);
  const [editOriginQty, setEditOriginQty] = useState<number>(1);
  const [editOriginDiscount, setEditOriginDiscount] = useState<number>(0);
  const [savingOriginEdit, setSavingOriginEdit] = useState(false);
  const [removingItemId, setRemovingItemId] = useState<number | null>(null);
  const [campaignRefreshKey, setCampaignRefreshKey] = useState<number>(0);

  // Estados de loading por ação
  const [isAnalysing,         setIsAnalysing]         = useState(false);
  const [isAnalysingPost,     setIsAnalysingPost]     = useState(false);
  const [isAcknowledging,     setIsAcknowledging]     = useState(false);
  const [isSyncingCustomer,   setIsSyncingCustomer]   = useState(false);
  const [isSubmitting,        setIsSubmitting]        = useState(false);
  const [isSendingHorus,      setIsSendingHorus]      = useState(false);
  const [isCancellingBookinfo, setIsCancellingBookinfo] = useState(false);
  const [isSendingNfe,        setIsSendingNfe]        = useState(false);
  const [isDownloadingXml,    setIsDownloadingXml]    = useState(false);
  const [isRefreshingStatus,  setIsRefreshingStatus]  = useState(false);
  const [updatingItem,        setUpdatingItem]        = useState<number | null>(null);
  const [isRevalidated,       setIsRevalidated]       = useState(false);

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

  const buildSummary = (items: any[]) => {
    const s: Record<string, number> = {};
    items.forEach(it => {
      const sit = it.partner_situation || 'sem_estoque';
      s[sit] = (s[sit] || 0) + 1;
    });
    setSummary(s);
  };

  // ── Fetch Detalhes do Pedido ──────────────────────────────────────────────
  const fetchOrderDetails = useCallback(async (isSilent = false) => {
    if (!isSilent) setLoading(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}`, {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      if (!res.ok) throw new Error('Falha ao buscar detalhes do pedido');
      const data = await res.json();
      setOrderData(data);
      setCampaignRefreshKey(prev => prev + 1);

      const items: any[] = data.order_internal?.analysed_items || [];
      if (items.length > 0) {
        setAnalysedItems(items);
        buildSummary(items);
        const latest = items.reduce((acc: string, it: any) =>
          it.analysed_at && it.analysed_at > acc ? it.analysed_at : acc, '');
        setLastAnalysedAt(latest || null);
      } else {
        // Se ainda não tem análise, aba padrão fica Bookinfo Original
        setActiveTab(prev => prev === 'SUGGESTIONS' ? 'SUGGESTIONS' : 'BOOKINFO');
      }
    } catch (err: any) {
      toast.error(err.message || 'Erro ao comunicar com o servidor');
    } finally {
      if (!isSilent) setLoading(false);
    }
  }, [params.id]);

  useEffect(() => {
    fetchOrderDetails();
  }, [fetchOrderDetails]);

  // ── Fetch Sugestões ───────────────────────────────────────────────────────
  const fetchSuggestions = useCallback(async () => {
    setLoadingSuggestions(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}/suggestions`, {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      if (res.ok) {
        const data = await res.json();
        setSuggestions(data.suggestions || []);
      }
    } catch (err) {
      console.error('Erro ao buscar sugestões:', err);
    } finally {
      setLoadingSuggestions(false);
    }
  }, [params.id]);

  const handleTabChange = (tab: 'HORUS' | 'BOOKINFO' | 'SUGGESTIONS') => {
    setActiveTab(tab);
    setSelectedSituation(null);
    if (tab !== 'HORUS' && sortBy === 'situation') {
      setSortBy('default');
    }
    if (tab === 'SUGGESTIONS' && suggestions.length === 0) {
      fetchSuggestions();
    }
  };

  // ── Vincular / Sincronizar Cliente do ERP Hórus ──────────────────────────
  const syncCustomerFromErp = async () => {
    const rawCnpj = String(orderData?.customer?.document || orderData?.bookinfo_api?.cnpjComprador || '').replace(/\D/g, '');
    if (!rawCnpj) {
      toast.error('CNPJ do cliente não encontrado neste pedido.');
      return;
    }
    setIsSyncingCustomer(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/customers/sync`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          cnpj: rawCnpj,
          fallback_name: orderData?.bookinfo_api?.nomeComprador || undefined,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || data.message || 'Erro ao vincular cliente no ERP Hórus.');
      toast.success(data.message || 'Cliente vinculado ao ERP Hórus com sucesso!');
      await fetchOrderDetails(true);
    } catch (err: any) {
      toast.error(err.message || 'Falha ao vincular cliente com o Hórus.');
    } finally {
      setIsSyncingCustomer(false);
    }
  };

  // ── Abrir Modal: Condições Comerciais Padrão no Horus Direct ─────────────
  const handleOpenHorusPolicyModal = async () => {
    const rawCnpj = String(orderData?.customer?.document || orderData?.bookinfo_api?.cnpjComprador || '').replace(/\D/g, '');
    if (!rawCnpj) {
      toast.error('CNPJ do cliente não disponível neste pedido.');
      return;
    }
    setShowHorusPolicyModal(true);
    setLoadingHorusPolicy(true);
    setHorusPolicyError(null);
    setTranspSearch('');
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/customers/${rawCnpj}/horus-policy`, {
        headers: { 'Authorization': `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Falha ao consultar condições no Horus Direct.');

      if (data.options) {
        setHorusPolicyOptions(data.options);
      }
      if (data.found && data.policy) {
        const p = data.policy;
        setHorusPolicyMeta({ found: true, cod_cli: p.cod_cli, nom_cli: p.nom_cli });
        setHorusPolicyForm({
          vlr_desc_cli: Number(p.vlr_desc_cli ?? 0),
          cod_forma: p.cod_forma != null ? String(p.cod_forma) : '',
          prazo_vencimentos: p.prazo_vencimentos || '',
          condicao_pagamento: p.condicao_pagamento || 'DD',
          desc_banco: p.desc_banco || '',
          desc_agencia: p.desc_agencia || '',
          desc_contac: p.desc_contac || '',
          cod_transp: p.cod_transp != null ? String(p.cod_transp) : '',
          tipo_frete: p.tipo_frete || '',
        });
      } else {
        setHorusPolicyMeta({ found: false });
        setHorusPolicyError(data.message || 'Cliente não encontrado na tabela CLIENTES do Horus Direct.');
      }
    } catch (err: any) {
      setHorusPolicyMeta({ found: false });
      setHorusPolicyError(err?.message || 'Erro de comunicação com o Horus Direct.');
    } finally {
      setLoadingHorusPolicy(false);
    }
  };

  const saveHorusPolicy = async () => {
    const rawCnpj = String(orderData?.customer?.document || orderData?.bookinfo_api?.cnpjComprador || '').replace(/\D/g, '');
    if (!rawCnpj) return;
    setSavingHorusPolicy(true);
    setHorusPolicyError(null);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/customers/${rawCnpj}/horus-policy`, {
        method: 'PUT',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          vlr_desc_cli: Number(horusPolicyForm.vlr_desc_cli || 0),
          cod_forma: horusPolicyForm.cod_forma ? Number(horusPolicyForm.cod_forma) : null,
          prazo_vencimentos: horusPolicyForm.prazo_vencimentos.trim() || null,
          condicao_pagamento: horusPolicyForm.condicao_pagamento.trim() || null,
          desc_banco: horusPolicyForm.desc_banco.trim() || null,
          desc_agencia: horusPolicyForm.desc_agencia.trim() || null,
          desc_contac: horusPolicyForm.desc_contac.trim() || null,
          cod_transp: horusPolicyForm.cod_transp ? Number(horusPolicyForm.cod_transp) : null,
          tipo_frete: horusPolicyForm.tipo_frete || '',
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Falha ao salvar condições no Horus Direct.');
      toast.success(
        data.message || 'Condições padrão atualizadas no Horus Direct! Se alterou o desconto, clique em Reavaliar Itens.',
        { duration: 7000 }
      );
      setShowHorusPolicyModal(false);
      await fetchOrderDetails(true);
    } catch (err: any) {
      const msg = err?.message || 'Erro ao gravar no Horus Direct.';
      setHorusPolicyError(msg);
      toast.error(msg);
    } finally {
      setSavingHorusPolicy(false);
    }
  };

  // ── Receber Pedido ────────────────────────────────────────────────────────
  const acknowledgeOrder = async () => {
    setIsAcknowledging(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}/acknowledge`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` }
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Não foi possível registrar o recebimento');
      toast.success(data.message || 'Pedido marcado como Recebido!');
      await fetchOrderDetails(true);
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setIsAcknowledging(false);
    }
  };

  // ── Abrir Modal de Envio ao Hórus (escolha de regra comercial + senha supervisor) ──
  const handleOpenSendHorusModal = () => {
    setUseOrderDiscountOverride(false);
    setSupervisorPassword('');
    setShowSupervisorPassword(false);
    setSendHorusError(null);
    setShowSendHorusModal(true);
  };

  // ── Enviar Pedido ao Hórus (Regra Hórus Padrão ou VLR_LIQUIDO com Senha Supervisor) ─
  const sendOrderToHorus = async () => {
    if (useOrderDiscountOverride && !supervisorPassword.trim()) {
      setSendHorusError('Informe a Senha de Supervisor Comercial para enviar com desconto fora da regra do Hórus.');
      return;
    }
    setIsSendingHorus(true);
    setSendHorusError(null);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}/send-horus`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          use_order_discount: useOrderDiscountOverride,
          supervisor_password: useOrderDiscountOverride ? supervisorPassword.trim() : null,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const msg = data.detail || 'Falha ao enviar pedido ao Hórus';
        setSendHorusError(msg);
        toast.error(msg);
        return;
      }
      setShowSendHorusModal(false);
      setSupervisorPassword('');
      setUseOrderDiscountOverride(false);
      if (data.used_order_discount && typeof data.total_net_sent === 'number') {
        const formattedNet = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(data.total_net_sent);
        toast.success(
          `Pedido #${data.horus_order_id} enviado ao Hórus com VLR_LIQUIDO (${data.items_sent || 0} itens • Total líquido: ${formattedNet}).`,
          { duration: 7000 }
        );
      } else {
        toast.success(data.message || 'Pedido enviado ao Hórus com sucesso!');
      }
      await fetchOrderDetails(true);
    } catch (err: any) {
      const msg = err?.message || 'Erro de comunicação ao enviar pedido ao Hórus.';
      setSendHorusError(msg);
      toast.error(msg);
    } finally {
      setIsSendingHorus(false);
    }
  };

  // ── Cancelar / Recusar Pedido na Bookinfo (mesmo se PROCESSADO) ──────────
  const handleOpenCancelBookinfoModal = () => {
    setCancelBookinfoReason('');
    setCancelBookinfoError(null);
    setShowCancelBookinfoModal(true);
  };

  const cancelBookinfoOrder = async () => {
    setIsCancellingBookinfo(true);
    setCancelBookinfoError(null);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}/cancel`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          reason: cancelBookinfoReason.trim() || null,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const msg = data.detail || 'Falha ao cancelar pedido na Bookinfo.';
        setCancelBookinfoError(msg);
        toast.error(msg);
        // Garante sincronização da tela caso os itens já tenham sido atualizados na Bookinfo
        await fetchOrderDetails(true);
        return;
      }
      setShowCancelBookinfoModal(false);
      setCancelBookinfoReason('');
      toast.success(data.message || 'Pedido cancelado/recusado na Bookinfo com sucesso!', { duration: 7000 });
      if (data.bookinfo_note) {
        toast.info(data.bookinfo_note, { duration: 9000 });
      }
      if (data.horus_warning) {
        toast.warning(data.horus_warning, { duration: 10000 });
      }
      await fetchOrderDetails(true);
    } catch (err: any) {
      const msg = err?.message || 'Erro de comunicação ao cancelar pedido na Bookinfo.';
      setCancelBookinfoError(msg);
      toast.error(msg);
    } finally {
      setIsCancellingBookinfo(false);
    }
  };

  // ── Atualizar Status do Hórus em Tempo Real ───────────────────────────────
  const refreshHorusStatus = async () => {
    setIsRefreshingStatus(true);
    try {
      await fetchOrderDetails(true);
      toast.success('Status do Hórus atualizado!');
    } catch (err: any) {
      toast.error('Erro ao atualizar status do pedido.');
    } finally {
      setIsRefreshingStatus(false);
    }
  };

  // ── Analisar / Reavaliar Itens (Catálogo & Estoque Horus) ──────────────────
  const analyseItems = async () => {
    setIsAnalysing(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}/analyse`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` }
      });

      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erro ao analisar itens');

      setAnalysedItems(data.items || []);
      setSummary(data.summary || {});
      const now = new Date().toISOString();
      setLastAnalysedAt(now);
      setActiveTab('HORUS');
      setIsRevalidated(true);

      toast.success(`Análise concluída com sucesso! ${data.analysed} item(ns) consultados no Hórus.`);
      await fetchOrderDetails(true);
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setIsAnalysing(false);
    }
  };

  // ── Analisar Pós-Conferência (NF-e/Expedição Hórus - LFT/FAT) ─────────────
  const analysePostConference = async () => {
    setIsAnalysingPost(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}/analyse-post-conference`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` }
      });

      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erro ao confrontar pós-conferência');

      setAnalysedItems(data.items || []);
      setSummary(data.summary || {});
      const now = new Date().toISOString();
      setLastAnalysedAt(now);
      setActiveTab('HORUS');

      toast.success(`Análise pós-conferência concluída! ${data.analysed} item(ns) confrontado(s) com a conferência.`);
      await fetchOrderDetails(true);
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setIsAnalysingPost(false);
    }
  };

  // ── Fluxo Sequencial Seguro (1 Clique com Barra de Progresso) ─────────────
  const handleOpenAutoFlowModal = () => {
    const postConf = orderData?.settings?.bookinfo_analysis_timing === 'AFTER_CONFERENCE';
    const initialSteps: FlowStepItem[] = postConf
      ? [
          { key: 'link_customer', label: '1. Verificar / Vincular Cliente no ERP Hórus', status: 'pending' },
          { key: 'ack', label: '2. Receber Pedido na Bookinfo', status: 'pending' },
          { key: 'analyse', label: '3. Pré-Analisar Itens na API do Hórus', status: 'pending' },
          { key: 'send_horus', label: '4. Enviar Pedido ao Hórus ERP', status: 'pending' },
        ]
      : [
          { key: 'link_customer', label: '1. Verificar / Vincular Cliente no ERP Hórus', status: 'pending' },
          { key: 'ack', label: '2. Receber Pedido na Bookinfo', status: 'pending' },
          { key: 'analyse', label: '3. Analisar Itens na API do Hórus', status: 'pending' },
          { key: 'process_bookinfo', label: '4. Processar Avaliação na Bookinfo', status: 'pending' },
          { key: 'send_horus', label: '5. Enviar Pedido ao Hórus ERP', status: 'pending' },
        ];
    setAutoFlowSteps(initialSteps);
    setAutoFlowRunning(false);
    setAutoFlowFinished(false);
    setAutoFlowUseOrderDiscount(false);
    setAutoFlowSupervisorPwd('');
    setShowAutoFlowModal(true);
  };

  const runSequentialFlow = async () => {
    if (autoFlowUseOrderDiscount && !autoFlowSupervisorPwd.trim()) {
      toast.error('Informe a Senha de Supervisor Comercial para enviar com desconto do pedido (VLR_LIQUIDO).');
      return;
    }

    const token = getToken();
    const postConf = orderData?.settings?.bookinfo_analysis_timing === 'AFTER_CONFERENCE';
    const updateStep = (key: string, status: FlowStepStatus, detail?: string) => {
      setAutoFlowSteps((prev) => prev.map((s) => (s.key === key ? { ...s, status, detail } : s)));
    };

    setAutoFlowRunning(true);
    setAutoFlowFinished(false);

    try {
      // Recarrega estado fresco do pedido antes de iniciar
      const freshRes = await fetch(`${API}/bookinfo/orders/${params.id}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!freshRes.ok) throw new Error('Falha ao consultar dados atuais do pedido.');
      let latestData = await freshRes.json();
      let currentItems: any[] = latestData?.order_internal?.analysed_items || [];
      const rawCnpj = String(latestData?.customer?.document || latestData?.bookinfo_api?.cnpjComprador || '').replace(/\D/g, '');

      // ETAPA 1: Verificar / Vincular Cliente ERP
      updateStep('link_customer', 'running', 'Verificando vínculo do CNPJ no Hórus...');
      if (latestData?.customer?.id) {
        updateStep('link_customer', 'skipped', `Cliente já vinculado (${latestData.customer.name || rawCnpj}).`);
      } else {
        if (!rawCnpj) {
          updateStep('link_customer', 'error', 'CNPJ do cliente ausente no pedido Bookinfo.');
          return;
        }
        const syncRes = await fetch(`${API}/bookinfo/customers/sync`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
          body: JSON.stringify({
            cnpj: rawCnpj,
            fallback_name: latestData?.bookinfo_api?.nomeComprador || undefined,
          }),
        });
        const syncJson = await syncRes.json().catch(() => ({}));
        if (!syncRes.ok) {
          updateStep('link_customer', 'error', syncJson.detail || syncJson.message || 'Erro ao vincular cliente no Hórus.');
          return;
        }
        updateStep('link_customer', 'done', syncJson.message || 'Cliente vinculado ao ERP Hórus.');
      }

      // ETAPA 2: Receber Pedido na Bookinfo
      const bkStatusNow = String(latestData?.bookinfo_api?.status || '').toUpperCase().trim();
      updateStep('ack', 'running', 'Confirmando recebimento na Bookinfo...');
      if (['NOVO', 'AGUARDANDO_PROCESSAMENTO'].includes(bkStatusNow)) {
        const ackRes = await fetch(`${API}/bookinfo/orders/${params.id}/acknowledge`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
        });
        const ackJson = await ackRes.json().catch(() => ({}));
        if (!ackRes.ok) {
          updateStep('ack', 'error', ackJson.detail || 'Erro ao confirmar recebimento na Bookinfo.');
          return;
        }
        updateStep('ack', 'done', ackJson.message || 'Pedido marcado como RECEBIDO.');
      } else {
        updateStep('ack', 'skipped', `Pedido já está com status ${bkStatusNow || 'RECEBIDO'} na Bookinfo.`);
      }

      // ETAPA 3: Analisar Itens na API do Hórus
      updateStep('analyse', 'running', 'Consultando catálogo, estoque e descontos na API do Hórus...');
      if (currentItems.length > 0) {
        updateStep('analyse', 'skipped', `${currentItems.length} item(ns) já analisados (preservando ajustes manuais).`);
      } else {
        const anRes = await fetch(`${API}/bookinfo/orders/${params.id}/analyse`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
        });
        const anJson = await anRes.json().catch(() => ({}));
        if (!anRes.ok) {
          updateStep('analyse', 'error', anJson.detail || 'Erro ao analisar itens no Hórus.');
          return;
        }
        currentItems = anJson.items || [];
        updateStep('analyse', 'done', `${anJson.analysed || currentItems.length} item(ns) analisados com sucesso.`);
      }

      // ETAPA 4 (Pré-Conferência): Processar Avaliação na Bookinfo
      if (!postConf) {
        const alreadyProc =
          ['PROCESSADO', 'FATURADO', 'CONCLUIDO'].includes(bkStatusNow) &&
          Boolean(latestData?.order_internal?.validated_items_partner);
        updateStep('process_bookinfo', 'running', 'Enviando avaliação dos itens para a Bookinfo...');
        if (alreadyProc) {
          updateStep('process_bookinfo', 'skipped', 'Pedido já processado na Bookinfo.');
        } else {
          const cutSits = ['esgotado', 'fora_catalogo', 'item_nao_comercializado', 'item_rejeitado', 'sem_estoque', 'sem_cadastro_erp'];
          const evalPayload = currentItems.map((ev: any) => {
            const reqQty = Number(ev.qty_requested ?? ev.quantity_requested ?? 0);
            const availQty = Number(ev.available_qty ?? 0);
            const isCut = cutSits.includes(String(ev.partner_situation || '').toLowerCase());
            const effectiveQty = isCut
              ? 0
              : ev.partner_situation === 'atendimento_parcial_sem_reserva'
              ? Math.min(reqQty, availQty)
              : reqQty;
            return {
              isbn13: ev.isbn13 || ev.ean_isbn,
              quantidadeEfetiva: effectiveQty,
              status: String(ev.partner_situation || 'sem_estoque').toUpperCase(),
              descontoEfetivo: Number(ev.partner_discount || 0),
              precoCapa: parseFloat(ev.price_gross || 0),
            };
          });
          const subRes = await fetch(`${API}/bookinfo/orders/${params.id}/evaluate-submit`, {
            method: 'POST',
            headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
            body: JSON.stringify({ items: evalPayload }),
          });
          const subJson = await subRes.json().catch(() => ({}));
          if (!subRes.ok) {
            updateStep('process_bookinfo', 'error', subJson.detail || 'A Bookinfo recusou o processamento da avaliação.');
            return;
          }
          updateStep('process_bookinfo', 'done', 'Avaliação processada na Bookinfo com sucesso.');
        }
      }

      // ETAPA FINAL: Enviar Pedido ao Hórus ERP
      updateStep('send_horus', 'running', 'Transmitindo pedido para o ERP Hórus via API...');
      if (latestData?.order_internal?.horus_pedido_venda) {
        updateStep('send_horus', 'skipped', `Pedido já integrado no Hórus (#${latestData.order_internal.horus_pedido_venda}).`);
      } else {
        const sendRes = await fetch(`${API}/bookinfo/orders/${params.id}/send-horus`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
          body: JSON.stringify({
            use_order_discount: autoFlowUseOrderDiscount,
            supervisor_password: autoFlowUseOrderDiscount ? autoFlowSupervisorPwd.trim() : null,
          }),
        });
        const sendJson = await sendRes.json().catch(() => ({}));
        if (!sendRes.ok) {
          updateStep('send_horus', 'error', sendJson.detail || 'Falha ao enviar pedido ao Hórus ERP.');
          return;
        }
        updateStep(
          'send_horus',
          'done',
          sendJson.message || `Pedido #${sendJson.horus_order_id || ''} enviado ao Hórus!`
        );
      }

      setAutoFlowFinished(true);
      toast.success('Fluxo completo executado com sucesso!');
    } catch (err: any) {
      toast.error(err?.message || 'Erro durante a execução do fluxo.');
    } finally {
      setAutoFlowRunning(false);
      await fetchOrderDetails(true);
    }
  };

  // ── Alterar Pedido Origem (Bookinfo): Pesquisar na API Hórus (Storefront B2B) ──
  const handleOpenAddItemModal = () => {
    setHorusCatalogQuery('');
    setHorusCatalogResults([]);
    setHorusCatalogSearched(false);
    setHorusCatalogError(null);
    setAddItemDrafts({});
    setShowAddItemModal(true);
  };

  const searchHorusCatalog = async (e?: React.FormEvent, overrideQuery?: string) => {
    if (e) e.preventDefault();
    const q = (overrideQuery !== undefined ? overrideQuery : horusCatalogQuery).trim();
    if (q.length < 2) {
      toast.error('Digite pelo menos 2 caracteres (ISBN ou título) para pesquisar na API do Hórus.');
      return;
    }
    setSearchingHorusCatalog(true);
    setHorusCatalogError(null);
    setHorusCatalogSearched(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${API}/bookinfo/orders/${params.id}/horus-catalog-search?q=${encodeURIComponent(q)}&limit=20`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Erro ao pesquisar itens na API do Hórus.');
      const list = Array.isArray(data.items) ? data.items : [];
      setHorusCatalogResults(list);
      const drafts: Record<string, { qty: number; discount: number }> = {};
      list.forEach((it: any) => {
        drafts[it.isbn13] = {
          qty: 1,
          discount: Number(it.discount_allowed || 0),
        };
      });
      setAddItemDrafts(drafts);
    } catch (err: any) {
      setHorusCatalogError(err?.message || 'Falha ao consultar acervo na API do Hórus.');
      setHorusCatalogResults([]);
    } finally {
      setSearchingHorusCatalog(false);
    }
  };

  const handleQuickSearchIsbn = (isbn: string) => {
    setHorusCatalogQuery(isbn);
    setHorusCatalogResults([]);
    setHorusCatalogSearched(false);
    setHorusCatalogError(null);
    setAddItemDrafts({});
    setShowAddItemModal(true);
    void searchHorusCatalog(undefined, isbn);
  };

  const addItemToOrder = async (item: any) => {
    const draft = addItemDrafts[item.isbn13] || { qty: 1, discount: Number(item.discount_allowed || 0) };
    const qty = Math.max(1, Number(draft.qty || 1));
    setAddingItemIsbn(item.isbn13);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}/items/add`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({
          isbn13: item.isbn13,
          quantity: qty,
          partner_discount: Number(draft.discount ?? item.discount_allowed ?? 0),
          name: item.name,
          brand: item.brand,
          price_gross: Number(item.price_gross || 0),
          discount_allowed: Number(item.discount_allowed || 0),
          available_qty: Number(item.available_qty || 0),
          consigned_balance: Number(item.consigned_balance || 0),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Não foi possível adicionar o item.');
      toast.success(data.message || 'Item adicionado ao pedido!');
      setActiveTab('HORUS');
      await fetchOrderDetails(true);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao adicionar item.');
    } finally {
      setAddingItemIsbn(null);
    }
  };

  const handleOpenEditOriginItem = (ev: any) => {
    setEditingOriginItem(ev);
    setEditOriginQty(Number(ev.qty_requested ?? ev.quantity_requested ?? 1));
    setEditOriginDiscount(Number(ev.partner_discount || 0));
  };

  const saveOriginItemEdit = async () => {
    if (!editingOriginItem) return;
    if (editOriginQty < 1) {
      toast.error('A quantidade deve ser no mínimo 1.');
      return;
    }
    setSavingOriginEdit(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}/items/${editingOriginItem.id}/edit`, {
        method: 'PATCH',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({
          quantity: Math.floor(editOriginQty),
          partner_discount: Number(editOriginDiscount || 0),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Erro ao salvar alteração do item.');
      toast.success(data.message || 'Item atualizado com sucesso!');
      setEditingOriginItem(null);
      await fetchOrderDetails(true);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao atualizar item.');
    } finally {
      setSavingOriginEdit(false);
    }
  };

  const removeManualItem = async (itemId: number, itemName: string) => {
    setRemovingItemId(itemId);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}/items/${itemId}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Erro ao remover item manual.');
      toast.success(data.message || `Item '${itemName}' removido.`);
      await fetchOrderDetails(true);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao remover item.');
    } finally {
      setRemovingItemId(null);
    }
  };

  // ── Alterar Situação Manualmente ──────────────────────────────────────────
  const updateSituation = async (itemId: number, isbn: string, newSituation: string) => {
    setUpdatingItem(itemId);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}/items/${itemId}/situation`, {
        method: 'PATCH',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({ situation: newSituation })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erro ao atualizar situação');

      setAnalysedItems(prev => prev.map(it =>
        it.id === itemId ? { ...it, partner_situation: newSituation, sit_manual_change: true } : it
      ));
      buildSummary(analysedItems.map(it =>
        it.id === itemId ? { ...it, partner_situation: newSituation } : it
      ));
      toast.success(`Situação alterada para "${SITUATION_LABELS[newSituation] || newSituation}"`);
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setUpdatingItem(null);
    }
  };

  // ── Enviar Avaliação para Bookinfo ────────────────────────────────────────
  const submitEvaluation = async () => {
    setIsSubmitting(true);
    try {
      const token = getToken();
      const isPostConf = orderData?.settings?.bookinfo_analysis_timing === 'AFTER_CONFERENCE';
      const payload = analysedItems.map(ev => {
        const reqQty = Number(ev.qty_requested ?? ev.quantity_requested ?? 0);
        const availQty = Number(ev.available_qty ?? 0);
        const fulfQty = Number(ev.quantity_fulfilled ?? ev.qty_fulfilled ?? 0);
        const isCut = ['esgotado','fora_catalogo','item_nao_comercializado','item_rejeitado','sem_estoque','sem_cadastro_erp'].includes(ev.partner_situation);
        const effectiveQty = isCut
          ? 0
          : ev.partner_situation === 'atendimento_parcial_sem_reserva'
          ? (isPostConf && fulfQty > 0 ? fulfQty : Math.min(reqQty, availQty))
          : (isPostConf && fulfQty > 0 ? fulfQty : reqQty);

        return {
          isbn13: ev.isbn13 || ev.ean_isbn,
          quantidadeEfetiva: effectiveQty,
          status: (ev.partner_situation || 'sem_estoque').toUpperCase(),
          descontoEfetivo: ev.partner_discount || 0,
          precoCapa: parseFloat(ev.price_gross || 0)
        };
      });

      const res = await fetch(`${API}/bookinfo/orders/${params.id}/evaluate-submit`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: payload })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erro ao enviar avaliação à Bookinfo');
      toast.success('Avaliação processada na Bookinfo com sucesso!');
      setIsRevalidated(false);
      await fetchOrderDetails(true);
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setIsSubmitting(false);
    }
  };

  // ── Enviar XML NF-e e Finalizar Pedido na Bookinfo ────────────────────────
  const sendNfeAndComplete = async () => {
    setIsSendingNfe(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}/send-nfe-and-complete`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` }
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Falha ao enviar XML NF-e e concluir pedido na Bookinfo');
      if (data.status === 'partial_success') {
        toast.info(data.message);
      } else {
        toast.success(data.message || 'XML da NF-e enviado e pedido finalizado com sucesso!');
      }
      await fetchOrderDetails(true);
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setIsSendingNfe(false);
    }
  };

  // ── Baixar XML da NF-e ────────────────────────────────────────────────────
  const downloadInvoiceXml = async () => {
    setIsDownloadingXml(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/bookinfo/orders/${params.id}/invoice-xml`, {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'XML não localizado.');
      if (data.invoice_xml) {
        const xmlData = atob(data.invoice_xml);
        const blob = new Blob([xmlData], { type: 'application/xml' });
        const url = window.URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.setAttribute('download', `NFe_${data.invoice_number || params.id}.xml`);
        document.body.appendChild(link);
        link.click();
        link.parentNode?.removeChild(link);
        window.URL.revokeObjectURL(url);
        toast.success('XML da NF-e baixado com sucesso!');
      } else {
        toast.error('XML não disponível para este pedido.');
      }
    } catch (err: any) {
      toast.error(err.message || 'Falha ao baixar XML.');
    } finally {
      setIsDownloadingXml(false);
    }
  };

  // ── Exportação Excel ──────────────────────────────────────────────────────
  const handleExportExcel = () => {
    try {
      if (activeTab === 'HORUS') {
        if (!analysedItems || analysedItems.length === 0) {
          toast.error('Nenhum item analisado para exportar.');
          return;
        }

        const itemsToExport = filteredSortedItems.length > 0 ? filteredSortedItems : analysedItems;
        const dataToExport = itemsToExport.map((it: any) => {
          const qtyReq = Number(it.qty_requested ?? it.quantity_requested ?? 0);
          const qtyAvail = Number(it.available_qty ?? 0);
          const grossPrice = Number(it.price_gross || 0);
          const propDiscount = Number(it.partner_discount || 0);
          const authDiscount = Number(it.discount_allowed || 0);
          const netPrice = Math.round(grossPrice * (1 - propDiscount / 100) * 100) / 100;
          const netTotal = Math.round(netPrice * qtyReq * 100) / 100;
          const situationLabel = SITUATION_LABELS[it.partner_situation] || it.partner_situation || 'Sem Estoque';

          return {
            'ISBN / EAN': it.isbn13 || it.ean_isbn || '',
            'Título': it.name || 'Item não localizado no Horus',
            'Editora': it.brand && it.brand !== 'ND' ? it.brand : '',
            'Qtd. Pedida': qtyReq,
            'Saldo Hórus': qtyAvail,
            'Saldo Consignado': Number(it.consigned_balance ?? 0),
            'Preço Capa (R$)': grossPrice,
            'Desc. Proposto (%)': propDiscount,
            'Desc. Autorizado (%)': authDiscount,
            'Preço Líquido (R$)': netPrice,
            'Total Líquido (R$)': netTotal,
            'Situação': situationLabel,
            'Detalhes Situação': it.situation_detail || '',
            'Origem Item': it.is_manual_added ? 'Adicionado Manual' : it.manual_edited ? 'Alterado Manual' : 'Original Bookinfo',
            'Qtd. Original': it.original_quantity_requested ?? qtyReq,
            'Desc. Original (%)': it.original_partner_discount ?? propDiscount,
            'Ajuste Manual': it.sit_manual_change || it.manual_edited || it.is_manual_added ? 'Sim' : 'Não',
          };
        });

        const ws = XLSX.utils.json_to_sheet(dataToExport);
        const wb = XLSX.utils.book_new();
        XLSX.utils.book_append_sheet(wb, ws, 'Itens Analisados');
        const orderCode = order.pedidoCliente || order.numero || orderInternal.id || params.id;
        XLSX.writeFile(wb, `Pedido_Bookinfo_${orderCode}_Analise.xlsx`);
        toast.success(`Planilha gerada com sucesso! (${itemsToExport.length} itens)`);
      } else {
        if (!bookinfoItems || bookinfoItems.length === 0) {
          toast.error('Nenhum item do pedido para exportar.');
          return;
        }

        const itemsToExport = filteredBookinfoItems.length > 0 ? filteredBookinfoItems : bookinfoItems;
        const dataToExport = itemsToExport.map((it: any) => {
          const qty = Number(it.quantidade ?? 0);
          const propDiscount = Number(it.descontoProposto || 0);
          const grossPrice = Number(it.precoCapa || 0);
          const netPrice = Number(it.precoLiquido || 0);
          const netTotal = Number(it.totalLiquido || (netPrice * qty));

          return {
            'ISBN / EAN': it.isbn13 || '',
            'Título': it.titulo || it.nome || '',
            'Qtd. Pedida': qty,
            'Desc. Proposto (%)': propDiscount,
            'Preço Capa (R$)': grossPrice,
            'Preço Líquido (R$)': netPrice,
            'Total Líquido (R$)': netTotal,
          };
        });

        const ws = XLSX.utils.json_to_sheet(dataToExport);
        const wb = XLSX.utils.book_new();
        XLSX.utils.book_append_sheet(wb, ws, 'Itens Bookinfo');
        const orderCode = order.pedidoCliente || order.numero || orderInternal.id || params.id;
        XLSX.writeFile(wb, `Pedido_Bookinfo_${orderCode}_Original.xlsx`);
        toast.success(`Planilha gerada com sucesso! (${itemsToExport.length} itens)`);
      }
    } catch (err: any) {
      console.error('Erro ao exportar Excel:', err);
      toast.error('Falha ao exportar planilha Excel.');
    }
  };

  // ── Loading Skeleton ──────────────────────────────────────────────────────
  if (loading || !orderData) {
    return (
      <div className="w-full max-w-[1920px] mx-auto p-4 sm:p-6 lg:p-8 space-y-6 animate-pulse">
        <div className="h-10 bg-slate-200 dark:bg-slate-800 rounded-xl w-72"></div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="h-32 bg-slate-200 dark:bg-slate-800 rounded-2xl"></div>
          <div className="h-32 bg-slate-200 dark:bg-slate-800 rounded-2xl"></div>
          <div className="h-32 bg-slate-200 dark:bg-slate-800 rounded-2xl"></div>
          <div className="h-32 bg-slate-200 dark:bg-slate-800 rounded-2xl"></div>
        </div>
        <div className="h-[500px] bg-slate-200 dark:bg-slate-800 rounded-2xl"></div>
      </div>
    );
  }

  // ── Extração de Dados e Regras de Negócio ──────────────────────────────────
  const order         = orderData.bookinfo_api || {};
  const orderInternal = orderData.order_internal || {};
  const customer      = orderData.customer || {};
  const company       = orderData.company || {};
  const orderSettings = orderData.settings || {};
  const bookinfoItems = order.itens || [];

  const orderStatus           = (order.status || '').toUpperCase().trim();
  const internalStatus        = (orderInternal.status || '').toUpperCase().trim();
  const isPostConference      = orderSettings.bookinfo_analysis_timing === 'AFTER_CONFERENCE';
  const horusPedidoVenda      = orderInternal.horus_pedido_venda;
  const horusStatus           = (orderInternal.horus_status || '').toUpperCase().trim();
  const horusInvoice          = orderInternal.horus_invoice || orderInternal.invoice_number;
  const hasInvoiceXml         = !!orderInternal.has_invoice_xml;
  const isNfeSent             = !!orderInternal.bookinfo_nfe_sent;
  const isHorusConferred      = horusStatus === 'LFT' || horusStatus === 'FAT';
  const isHorusInvoiced       = horusStatus === 'FAT' || hasInvoiceXml || !!horusInvoice;
  const isOrderFullyConcluded = orderStatus === 'CONCLUIDO' || internalStatus === 'CONCLUIDO';
  const isCancelledOnBookinfo = ['RECUSADO', 'CANCELADO'].includes(orderStatus) || internalStatus === 'CANCELLED';
  const canCancelOnBookinfo   = !isCancelledOnBookinfo && !isOrderFullyConcluded && !['FATURADO', 'FINALIZADO', 'ENTREGUE'].includes(orderStatus);
  const horusSendAudit        = orderInternal.horus_send_audit || null;
  const hasAnalysedItems      = analysedItems.length > 0;
  const customerCnpjRaw       = String(customer.document || order.cnpjComprador || '').replace(/\D/g, '');
  const isCustomerLinked      = Boolean(customer.id);
  const needsAcknowledge      = !isCancelledOnBookinfo && ['NOVO', 'AGUARDANDO_PROCESSAMENTO'].includes(orderStatus);
  const hasHorusDirect        = Boolean(orderSettings.horus_sql_enabled);
  const canEditOriginOrder    = Boolean(orderSettings.bookinfo_allow_edit_origin_order) && !horusPedidoVenda && !isCancelledOnBookinfo;
  const canRunAutoFlow        = !isCancelledOnBookinfo && !horusPedidoVenda;
  const manualModifiedCount   = analysedItems.filter((it: any) => it.is_manual_added || it.manual_edited).length;

  // No fluxo de pré-conferência, se o usuário revalidou os itens e ainda não enviou ao Hórus,
  // permitimos reprocessar na Bookinfo com as novas quantidades/situações!
  const isReanalysisPendingSubmit = !isCancelledOnBookinfo && !isPostConference && !horusPedidoVenda && (isRevalidated || (orderInternal.validated_items_partner === false && hasAnalysedItems));

  // Pedidos já avaliados / processados na Bookinfo
  const isCompletedOnBookinfo = !isCancelledOnBookinfo && !isReanalysisPendingSubmit && (
    ['FATURADO', 'CONCLUIDO', 'CANCELADO', 'FINALIZADO', 'ENTREGUE'].includes(orderStatus) ||
    (orderStatus === 'PROCESSADO' && !!orderInternal.validated_items_partner)
  );

  // Lógica de habilitação dos botões
  let canSubmit = false;
  let canSendHorus = false;
  let workflowStepTitle = '';
  let workflowStepDescription = '';

  if (isCancelledOnBookinfo) {
    workflowStepTitle = 'Pedido Cancelado / Recusado na Bookinfo';
    workflowStepDescription = horusPedidoVenda
      ? `Este pedido foi marcado como RECUSADO na Bookinfo e cancelado no Cronuz. Atenção: há o pedido #${horusPedidoVenda} integrado no Hórus ERP — verifique no Hórus caso ainda esteja em aberto.`
      : 'Este pedido foi cancelado/recusado na plataforma Bookinfo e encerrado no Cronuz.';
  } else if (!isCustomerLinked && customerCnpjRaw) {
    workflowStepTitle = 'Etapa Inicial: Vincular Cliente ao ERP Hórus';
    workflowStepDescription = `O CNPJ ${customerCnpjRaw} ainda não está vinculado no Cronuz B2B. Clique em "Vincular Cliente ERP" para importar o cadastro do Hórus e liberar o recebimento e a análise dos itens.`;
  } else if (needsAcknowledge && !hasAnalysedItems) {
    workflowStepTitle = 'Etapa 1: Receber Pedido na Bookinfo & Analisar Itens';
    workflowStepDescription = 'Confirme o recebimento do pedido na Bookinfo (muda para RECEBIDO e espelha no Cronuz) e em seguida clique em "Analisar Itens do Pedido" para consultar estoque e política comercial no Hórus.';
  } else if (isCompletedOnBookinfo) {
    if (!horusPedidoVenda) {
      canSendHorus = true;
      workflowStepTitle = 'Pedido Processado na Bookinfo — Pronto para Envio ao Hórus';
      workflowStepDescription = 'As situações e quantidades foram consolidadas na Bookinfo. Agora você pode enviar o pedido ao Hórus com os dados processados para iniciar o faturamento no ERP.';
    } else if (!isOrderFullyConcluded) {
      if (isHorusInvoiced) {
        workflowStepTitle = `Nota Fiscal Emitida no Hórus${horusInvoice && horusInvoice !== 'Emitida' ? ` (NF-e #${horusInvoice})` : ''} — Pronto para Enviar XML e Finalizar`;
        workflowStepDescription = `O pedido #${horusPedidoVenda} está faturado no Hórus ERP. Clique em "Enviar XML NF-e & Finalizar Pedido" para transmitir o XML da Nota Fiscal à Bookinfo e concluir o pedido.`;
      } else {
        workflowStepTitle = `Pedido Processado na Bookinfo — Aguardando Faturamento (NF-e) no Hórus (#${horusPedidoVenda})`;
        workflowStepDescription = 'O pedido já foi processado na Bookinfo e enviado ao Hórus. Assim que a Nota Fiscal (status FAT com XML) for emitida no ERP, atualize o status e envie o XML para finalizar o pedido.';
      }
    } else {
      workflowStepTitle = 'Pedido Finalizado e Concluído na Bookinfo';
      workflowStepDescription = `Ciclo completo! Pedido integrado ao Hórus (#${horusPedidoVenda})${horusInvoice && horusInvoice !== 'Emitida' ? `, NF-e #${horusInvoice} transmitida` : ''} e finalizado na Bookinfo com sucesso.`;
    }
  } else if (isPostConference) {
    // Modo PÓS-CONFERÊNCIA:
    if (!horusPedidoVenda) {
      canSendHorus = true;
      workflowStepTitle = 'Etapa 1: Pré-Análise & Envio ao ERP Hórus';
      workflowStepDescription = hasAnalysedItems
        ? 'Pré-análise realizada! Agora envie o pedido na íntegra para o Hórus para que o depósito inicie a conferência física.'
        : 'Você pode analisar os itens preliminarmente para verificar catálogo e estoques, e em seguida enviar o pedido ao Hórus na íntegra.';
    } else if (!isHorusConferred) {
      workflowStepTitle = `Etapa 2: Aguardando Conferência Física no Depósito (Hórus: ${horusStatus || 'DIG'})`;
      workflowStepDescription = `O pedido #${horusPedidoVenda} está em processo de separação física. O botão "Processar na Bookinfo" será liberado automaticamente após a conferência e liberação (LFT/FAT) no ERP.`;
    } else {
      canSubmit = hasAnalysedItems;
      workflowStepTitle = `Etapa 3: Pedido Conferido no Hórus (${horusStatus})!`;
      workflowStepDescription = hasAnalysedItems
        ? 'Conferência física finalizada e confrontada com sucesso. Agora você pode processar e sincronizar as situações finais na Bookinfo!'
        : 'O pedido foi conferido no Hórus! Clique em "Confrontar Conferência Hórus" para carregar as quantidades efetivamente atendidas.';
    }
  } else {
    // Modo PRÉ-CONFERÊNCIA (TRADICIONAL):
    if (!hasAnalysedItems) {
      workflowStepTitle = 'Etapa 1: Análise de Catálogo & Estoque Hórus';
      workflowStepDescription = 'Clique no botão "Analisar Itens do Pedido" para consultar a disponibilidade no ERP Hórus e classificar cada item.';
    } else {
      canSubmit = !horusPedidoVenda;
      workflowStepTitle = isReanalysisPendingSubmit
        ? 'Etapa 2: Itens Reavaliados — Pronto para Reprocessar na Bookinfo'
        : 'Etapa 2: Validação Comercial & Processamento';
      workflowStepDescription = isReanalysisPendingSubmit
        ? 'Estoques e regras comerciais foram reavaliados no Hórus. Revise os itens, faça ajustes manuais se desejar e clique em "Processar na Bookinfo" para atualizar a plataforma.'
        : 'Estoque e regras comerciais calculados. Você pode reavaliar os itens a qualquer momento, aplicar ajustes manuais se necessário e processar na Bookinfo.';
    }
  }

  // Ordenação dos itens analisados
  const sortedItems = [...analysedItems].sort((a, b) => {
    if (sortBy === 'title') {
      const nameA = a.name || '';
      const nameB = b.name || '';
      return sortOrder === 'asc' ? nameA.localeCompare(nameB) : nameB.localeCompare(nameA);
    }
    if (sortBy === 'qty') {
      const qtyA = a.qty_requested ?? a.quantity_requested ?? 0;
      const qtyB = b.qty_requested ?? b.quantity_requested ?? 0;
      return sortOrder === 'asc' ? qtyA - qtyB : qtyB - qtyA;
    }
    if (sortBy === 'situation') {
      const sitA = a.partner_situation || '';
      const sitB = b.partner_situation || '';
      return sortOrder === 'asc' ? sitA.localeCompare(sitB) : sitB.localeCompare(sitA);
    }
    return 0;
  });

  // Filtragem dos itens originais da Bookinfo
  const filteredBookinfoItems = bookinfoItems.filter((item: any) => {
    const q = searchQuery.toLowerCase().trim();
    if (!q) return true;
    const title = (item.titulo || item.nome || '').toLowerCase();
    const isbn = (item.isbn13 || '').toLowerCase();
    return title.includes(q) || isbn.includes(q);
  });

  // Filtragem dos itens analisados
  const filteredSortedItems = sortedItems.filter((ev: any) => {
    if (selectedSituation && ev.partner_situation !== selectedSituation) {
      return false;
    }
    const q = searchQuery.toLowerCase().trim();
    if (!q) return true;
    const title = (ev.name || '').toLowerCase();
    const isbn = (ev.isbn13 || ev.ean_isbn || '').toLowerCase();
    const brand = (ev.brand || '').toLowerCase();
    return title.includes(q) || isbn.includes(q) || brand.includes(q);
  });

  // Métricas do Pedido
  const totalItemsCount = bookinfoItems.reduce((acc: number, it: any) => acc + Number(it.quantidade || 0), 0);
  const totalItemsAnalysed = analysedItems.reduce((acc: number, it: any) => acc + Number(it.qty_requested ?? it.quantity_requested ?? 0), 0);
  const totalItemsAttended = analysedItems.reduce((acc: number, it: any) => {
    if (['esgotado','fora_catalogo','item_nao_comercializado','item_rejeitado','sem_estoque','sem_cadastro_erp'].includes(it.partner_situation)) return acc;
    const req = Number(it.qty_requested ?? it.quantity_requested ?? 0);
    const avail = Number(it.available_qty ?? 0);
    const fulf = Number(it.quantity_fulfilled ?? it.qty_fulfilled ?? 0);
    if (isPostConference && (isHorusConferred || isCompletedOnBookinfo) && fulf > 0) {
      return acc + fulf;
    }
    return acc + (it.partner_situation === 'atendimento_parcial_sem_reserva' ? Math.min(req, avail) : req);
  }, 0);
  const attendanceRate = totalItemsAnalysed > 0 ? Math.round((totalItemsAttended / totalItemsAnalysed) * 100) : 0;

  const limitUsedPercent = customer.credit_limit && customer.credit_limit > 0
    ? Math.min(100, Math.max(0, (customer.open_debts || 0) / customer.credit_limit * 100))
    : 0;

  const consignmentItemsCount = Number(customer.consignment_balance_items || 0);
  const consignmentValue = Number(customer.consignment_balance_value || 0);

  const horusStatusInfo = HORUS_STATUS_LABELS[horusStatus] || {
    label: horusStatus || (horusPedidoVenda ? 'Aguardando Sincronização' : 'Não integrado'),
    desc: horusStatus ? 'Status retornado pelo ERP Hórus' : (horusPedidoVenda ? 'Consultando status em tempo real no Hórus' : 'Aguardando envio ao Hórus'),
    style: horusPedidoVenda
      ? 'bg-amber-50 text-amber-800 border-amber-300 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-700'
      : 'bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700'
  };

  return (
    <div className="w-full max-w-[1920px] mx-auto p-3 sm:p-5 lg:p-6 space-y-5">

      {/* ── 1. Top Header com Navegação e Ações Principais ── */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-2 border-b border-slate-200 dark:border-slate-800">
        <div className="flex items-center gap-3">
          <Link
            href="/bookinfo/orders"
            className="p-2.5 rounded-xl bg-white text-slate-500 hover:bg-slate-50 border border-slate-200 dark:bg-slate-900 dark:border-slate-800 dark:text-slate-400 dark:hover:bg-slate-800 transition shadow-sm active:scale-95"
            title="Voltar para a lista de pedidos"
          >
            <ArrowLeft className="w-5 h-5" />
          </Link>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl sm:text-2xl font-black text-slate-900 dark:text-white tracking-tight">
                Pedido Bookinfo <span className="font-mono text-indigo-600 dark:text-indigo-400 font-bold">#{order.id}</span>
              </h1>
              {order.pedidoCliente && (
                <span className="text-xs font-semibold px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700">
                  Ref: {order.pedidoCliente}
                </span>
              )}
              {isCancelledOnBookinfo ? (
                <span className="inline-flex items-center gap-1 text-xs font-bold px-2.5 py-0.5 rounded bg-rose-100 text-rose-800 dark:bg-rose-950/50 dark:text-rose-300 border border-rose-300 dark:border-rose-700">
                  <XCircle className="w-3.5 h-3.5" /> Recusado / Cancelado na Bookinfo
                </span>
              ) : isCompletedOnBookinfo && (
                <span className="inline-flex items-center gap-1 text-xs font-bold px-2.5 py-0.5 rounded bg-emerald-100 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-700">
                  <CheckCircle2 className="w-3.5 h-3.5" /> {isOrderFullyConcluded ? 'Concluído na Bookinfo' : 'Processado na Bookinfo'}
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 flex flex-wrap items-center gap-2">
              <span>Canal: <strong>Bookinfo Hub</strong></span>
              <span>•</span>
              <span>Emitido em: {parseBookinfoDate(order.dataCriacao)?.toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) || 'ND'}</span>
            </p>
          </div>
        </div>

        {/* Botões Rápidos e Modais */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Botão Compacto: Executar Fluxo Sequencial (Cliente → Receber → Analisar → Bookinfo → Hórus) */}
          {canRunAutoFlow && (
            <button
              type="button"
              onClick={handleOpenAutoFlowModal}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold transition shadow-sm cursor-pointer active:scale-95"
              title="Executa em sequência segura: Vincular Cliente → Receber → Analisar → Processar Bookinfo → Enviar ao Hórus"
            >
              <Zap className="w-4 h-4" />
              <span>Executar Fluxo</span>
            </button>
          )}

          {/* Botão de Observações */}
          {(order.observacao || customer.commercial_notes) && (
            <button
              type="button"
              onClick={() => setShowNotesModal(true)}
              className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-amber-50 hover:bg-amber-100 text-amber-900 dark:bg-amber-950/40 dark:text-amber-300 dark:hover:bg-amber-900/60 border border-amber-200 dark:border-amber-800 text-xs font-bold transition shadow-sm cursor-pointer"
            >
              <Info className="w-4 h-4 text-amber-600 dark:text-amber-400" />
              <span>Ver Observações</span>
              <span className="w-2 h-2 rounded-full bg-amber-500 animate-pulse"></span>
            </button>
          )}

          {/* Botão de Limite & Consignação */}
          <button
            type="button"
            onClick={() => setShowFinancialModal(true)}
            className="flex items-center gap-2 px-3.5 py-2 rounded-xl bg-white hover:bg-slate-50 text-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800 border border-slate-200 dark:border-slate-700 text-xs font-bold transition shadow-sm cursor-pointer"
          >
            <Wallet className="w-4 h-4 text-indigo-500" />
            <span>Limite & Consignação</span>
            {consignmentItemsCount > 0 && (
              <span className="bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300 px-1.5 py-0.5 rounded text-[10px] font-extrabold border border-amber-300 dark:border-amber-700">
                {consignmentItemsCount} un
              </span>
            )}
          </button>

          {/* Botão Condições Padrão Horus (exclusivo para clientes com Horus Direct ativo) */}
          {hasHorusDirect && customerCnpjRaw.length >= 11 && (
            <button
              type="button"
              onClick={handleOpenHorusPolicyModal}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-50 hover:bg-emerald-100 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300 dark:hover:bg-emerald-900/60 border border-emerald-200 dark:border-emerald-800 text-xs font-bold transition shadow-sm cursor-pointer"
              title="Visualizar e alterar a Política de Desconto e Condições de Pagamento deste cliente diretamente no Horus Direct"
            >
              <SlidersHorizontal className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
              <span>Condições Horus</span>
            </button>
          )}

          {/* Botão Cancelar / Recusar na Bookinfo (permitido mesmo se PROCESSADO) */}
          {canCancelOnBookinfo && (
            <button
              type="button"
              onClick={handleOpenCancelBookinfoModal}
              disabled={isCancellingBookinfo}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-rose-50 hover:bg-rose-100 text-rose-700 dark:bg-rose-950/40 dark:text-rose-300 dark:hover:bg-rose-900/60 border border-rose-200 dark:border-rose-800 text-xs font-bold transition shadow-sm disabled:opacity-50 cursor-pointer"
              title="Cancelar/recusar este pedido diretamente na Bookinfo (mesmo se já estiver PROCESSADO)"
            >
              <XCircle className="w-4 h-4" />
              <span>Cancelar na Bookinfo</span>
            </button>
          )}
        </div>
      </div>

      {/* ── 2. Grade de Indicadores & Contexto Full Width (4 Colunas) ── */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">

        {/* Card 1: Cliente & Canal */}
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4 shadow-sm flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Cliente Solicitante</span>
              <span className={`inline-flex items-center px-2 py-0.5 rounded text-[10px] font-bold uppercase ${
                order.compraConsignacao === 'S'
                  ? 'bg-amber-100 text-amber-800 border border-amber-200 dark:bg-amber-950/40 dark:text-amber-300'
                  : 'bg-emerald-100 text-emerald-800 border border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300'
              }`}>
                {order.compraConsignacao === 'S' ? 'Consignação' : 'Venda Direta'}
              </span>
            </div>
            <h3 className="font-bold text-slate-900 dark:text-white text-sm line-clamp-1" title={customer.name || order.nomeComprador}>
              {customer.name || order.nomeComprador || 'Não Informado'}
            </h3>
            <p className="font-mono text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              CNPJ: {customer.document || order.cnpjComprador || '—'}
            </p>
            <div className="mt-2">
              {isCustomerLinked ? (
                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 text-xs font-semibold">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500"></span>
                  Cliente Vinculado (Hórus)
                </span>
              ) : (
                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-300 border border-amber-200 dark:border-amber-800 text-xs font-semibold">
                  <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse"></span>
                  Pendente de Vínculo ERP
                </span>
              )}
            </div>
          </div>
          <div className="mt-3 pt-2 border-t border-slate-100 dark:border-slate-800/80 flex items-center justify-between text-xs text-slate-500">
            <span>Fornecedor:</span>
            <span className="font-semibold text-slate-700 dark:text-slate-300 truncate max-w-[150px]">{company.name || 'Cronuz'}</span>
          </div>
        </div>

        {/* Card 2: Fluxo Comercial & Status Bookinfo */}
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4 shadow-sm flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Regra de Análise</span>
              <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                Bookinfo: {order.status || 'NOVO'}
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-bold ${
                isPostConference
                  ? 'bg-purple-100 text-purple-800 border border-purple-200 dark:bg-purple-950/40 dark:text-purple-300 dark:border-purple-800'
                  : 'bg-blue-100 text-blue-800 border border-blue-200 dark:bg-blue-950/40 dark:text-blue-300 dark:border-blue-800'
              }`}>
                <SlidersHorizontal className="w-3.5 h-3.5" />
                {isPostConference ? 'Pós-Conferência (NF-e)' : 'Pré-Conferência (Catálogo)'}
              </span>
            </div>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-2 leading-relaxed">
              {isPostConference
                ? 'Separação física ocorre no Hórus primeiro. Libera Bookinfo após LFT/FAT.'
                : 'Valida estoque no catálogo e envia retorno antes do faturamento.'}
            </p>
          </div>
        </div>

        {/* Card 3: Status no ERP Hórus */}
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4 shadow-sm flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Integração ERP Hórus</span>
              {horusPedidoVenda && (
                <button
                  type="button"
                  onClick={refreshHorusStatus}
                  disabled={isRefreshingStatus}
                  className="p-1 text-slate-400 hover:text-indigo-600 dark:hover:text-indigo-400 transition cursor-pointer"
                  title="Atualizar status do Hórus agora"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${isRefreshingStatus ? 'animate-spin' : ''}`} />
                </button>
              )}
            </div>
            <div className="flex items-center gap-2">
              {horusPedidoVenda ? (
                <span className="font-mono text-sm font-black text-slate-900 dark:text-white bg-slate-100 dark:bg-slate-800 px-2 py-0.5 rounded border border-slate-200 dark:border-slate-700">
                  #{horusPedidoVenda}
                </span>
              ) : (
                <span className="text-xs text-slate-400 font-medium italic">Não integrado ainda</span>
              )}
            </div>
            <div className="mt-2">
              <span className={`inline-flex items-center gap-1 px-2.5 py-1 rounded text-[11px] font-bold border ${horusStatusInfo.style}`}>
                {isHorusConferred ? <CheckCircle2 className="w-3.5 h-3.5" /> : <Clock className="w-3.5 h-3.5" />}
                {horusStatusInfo.label}
              </span>
            </div>

            {/* Selo de Auditoria: Envio com VLR_LIQUIDO (Supervisor Comercial) */}
            {horusPedidoVenda && horusSendAudit?.used_order_discount && (
              <div
                className="mt-2.5 p-2 rounded-xl bg-amber-50 dark:bg-amber-950/35 border border-amber-200 dark:border-amber-800/80 flex items-start gap-2"
                title={horusSendAudit.note || 'Enviado com desconto do pedido (VLR_LIQUIDO)'}
              >
                <ShieldCheck className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
                <div className="min-w-0">
                  <p className="text-xs font-bold text-amber-900 dark:text-amber-200 leading-tight">
                    VLR_LIQUIDO aplicado
                  </p>
                  <p className="text-xs text-amber-700 dark:text-amber-300/90 mt-0.5 line-clamp-2 leading-snug">
                    {horusSendAudit.note || 'Autorizado por Supervisor Comercial fora da regra padrão do Hórus.'}
                  </p>
                </div>
              </div>
            )}
          </div>
          {(horusInvoice || hasInvoiceXml) && (
            <div className="mt-2 pt-2 border-t border-slate-100 dark:border-slate-800 space-y-1.5">
              <div className="text-[11px] font-bold text-emerald-600 dark:text-emerald-400 flex items-center justify-between">
                <span>Nota Fiscal:</span>
                <span>{horusInvoice && horusInvoice !== 'Emitida' ? `NF-e #${horusInvoice}` : 'NF-e Emitida'}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-bold border ${
                  isNfeSent
                    ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800'
                    : hasInvoiceXml
                    ? 'bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-950/40 dark:text-indigo-300 dark:border-indigo-800'
                    : 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700'
                }`}>
                  <FileText className="w-3 h-3" />
                  {isNfeSent ? 'XML Enviado ✓' : hasInvoiceXml ? 'XML Disponível' : 'Sem XML'}
                </span>
                {hasInvoiceXml && (
                  <button
                    type="button"
                    onClick={downloadInvoiceXml}
                    disabled={isDownloadingXml}
                    className="inline-flex items-center gap-1 text-[10px] font-bold text-indigo-600 hover:text-indigo-700 dark:text-indigo-400 dark:hover:text-indigo-300 transition cursor-pointer disabled:opacity-50"
                    title="Baixar arquivo XML da NF-e"
                  >
                    <Download className="w-3 h-3" />
                    <span>{isDownloadingXml ? 'Baixando...' : 'Baixar XML'}</span>
                  </button>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Card 4: Resumo de Atendimento & Métricas */}
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4 shadow-sm flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Atendimento de Itens</span>
              <span className="text-xs font-extrabold text-indigo-600 dark:text-indigo-400">
                {attendanceRate}%
              </span>
            </div>
            <div className="flex items-center justify-between text-xs font-bold text-slate-800 dark:text-slate-200">
              <span>{totalItemsAttended} atendidos</span>
              <span className="text-slate-400 font-normal">de {totalItemsCount || totalItemsAnalysed} un</span>
            </div>
            <div className="mt-2 h-2 w-full bg-slate-100 dark:bg-slate-800 rounded-full overflow-hidden">
              <div
                className={`h-full transition-all duration-500 rounded-full ${
                  attendanceRate >= 80 ? 'bg-emerald-500' : attendanceRate >= 50 ? 'bg-amber-500' : 'bg-rose-500'
                }`}
                style={{ width: `${attendanceRate}%` }}
              ></div>
            </div>
          </div>
          <div className="mt-3 pt-2 border-t border-slate-100 dark:border-slate-800/80 flex items-center justify-between text-[11px] text-slate-500">
            <span>Total Itens: <strong>{bookinfoItems.length} títulos</strong></span>
            <span>Analisados: <strong>{analysedItems.length}</strong></span>
          </div>
        </div>

      </div>

      {/* ── 3. Barra de Workflow & Ações Operacionais (SEMPRE VISÍVEL) ── */}
      <div className={`p-4 sm:p-5 rounded-2xl border flex flex-col lg:flex-row lg:items-center justify-between gap-4 shadow-sm transition-all ${
        isCancelledOnBookinfo
          ? 'bg-rose-50/80 border-rose-200 dark:bg-rose-950/25 dark:border-rose-800/70'
          : isCompletedOnBookinfo
          ? 'bg-emerald-50/70 border-emerald-200 dark:bg-emerald-950/20 dark:border-emerald-800/60'
          : isPostConference && isHorusConferred
          ? 'bg-emerald-50/60 border-emerald-200 dark:bg-emerald-950/20 dark:border-emerald-800/50'
          : isPostConference && horusPedidoVenda
          ? 'bg-amber-50/70 border-amber-200 dark:bg-amber-950/20 dark:border-amber-800/60'
          : 'bg-slate-50/80 border-slate-200 dark:bg-slate-900/80 dark:border-slate-800'
      }`}>
        {/* Status Textual & Indicador */}
        <div className="flex items-start gap-3.5">
          <div className="mt-0.5 shrink-0">
            {isCancelledOnBookinfo ? (
              <XCircle className="w-5 h-5 text-rose-600 dark:text-rose-400" />
            ) : isCompletedOnBookinfo ? (
              <CheckCircle2 className="w-5 h-5 text-emerald-600 dark:text-emerald-400" />
            ) : isPostConference && isHorusConferred ? (
              <CheckCircle2 className="w-5 h-5 text-emerald-600 dark:text-emerald-400" />
            ) : isPostConference && horusPedidoVenda ? (
              <AlertTriangle className="w-5 h-5 text-amber-600 dark:text-amber-400" />
            ) : (
              <Info className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
            )}
          </div>
          <div>
            <h4 className="font-bold text-sm tracking-tight text-slate-900 dark:text-white flex items-center gap-2">
              {workflowStepTitle}
            </h4>
            <p className="text-[13px] text-slate-600 dark:text-slate-300 mt-1 leading-relaxed max-w-3xl">
              {workflowStepDescription}
            </p>
          </div>
        </div>

        {/* Botões Operacionais (Mobile First — Centralizados sem duplicação) */}
        {!isCancelledOnBookinfo && (
        <div className="flex flex-wrap items-center gap-2 shrink-0">

          {/* BOTÃO 0A: VINCULAR CLIENTE ERP (se CNPJ ainda não estiver vinculado no Cronuz) */}
          {!isCustomerLinked && customerCnpjRaw && (
            <button
              type="button"
              onClick={syncCustomerFromErp}
              disabled={isSyncingCustomer}
              className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 active:scale-95 text-white text-[13px] font-bold transition shadow-md disabled:opacity-50 cursor-pointer"
              title="Importar e vincular este cliente a partir do cadastro no ERP Hórus"
            >
              <CloudDownload className={`w-4 h-4 ${isSyncingCustomer ? 'animate-pulse' : ''}`} />
              <span>{isSyncingCustomer ? 'Vinculando ERP...' : 'Vincular Cliente ERP'}</span>
            </button>
          )}

          {/* BOTÃO 0B: RECEBER PEDIDO NA BOOKINFO (NOVO ou AGUARDANDO_PROCESSAMENTO) */}
          {needsAcknowledge && (
            <button
              type="button"
              onClick={acknowledgeOrder}
              disabled={isAcknowledging || !isCustomerLinked}
              className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-[13px] font-bold transition shadow-sm ${
                isCustomerLinked
                  ? 'bg-sky-600 hover:bg-sky-700 active:scale-95 text-white cursor-pointer'
                  : 'bg-slate-200 dark:bg-slate-800 text-slate-400 dark:text-slate-600 cursor-not-allowed border border-slate-300/40 dark:border-slate-700/40'
              }`}
              title={
                !isCustomerLinked
                  ? 'Vincule o cliente no ERP primeiro para receber o pedido.'
                  : 'Marcar pedido como RECEBIDO na Bookinfo e espelhar no Cronuz'
              }
            >
              <Check className="w-4 h-4" />
              <span>{isAcknowledging ? 'Recebendo...' : 'Receber Pedido'}</span>
            </button>
          )}

          {/* BOTÃO 1: ANALISAR ITENS (1ª vez) OU REAVALIAR ITENS (se já analisado) */}
          {(!isCompletedOnBookinfo || (!isPostConference && !horusPedidoVenda)) && (
            <button
              type="button"
              onClick={analyseItems}
              disabled={isAnalysing || !isCustomerLinked || (isPostConference && !!horusPedidoVenda)}
              className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-[13px] font-bold transition shadow-sm active:scale-95 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed ${
                !hasAnalysedItems
                  ? 'bg-indigo-600 hover:bg-indigo-700 text-white'
                  : 'bg-white dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 text-indigo-600 dark:text-indigo-400 border border-indigo-200 dark:border-indigo-800'
              }`}
              title={
                !isCustomerLinked
                  ? 'Vincule o cliente ao ERP Hórus antes de analisar os itens.'
                  : isPostConference && !!horusPedidoVenda
                  ? 'O pedido já está no Hórus. Use o botão "Confrontar Conferência Hórus".'
                  : hasAnalysedItems
                  ? 'Reconsultar estoque atualizado no Hórus e reavaliar itens'
                  : 'Consultar estoque e catálogo no ERP Hórus'
              }
            >
              {hasAnalysedItems ? (
                <RotateCcw className={`w-4 h-4 ${isAnalysing ? 'animate-spin' : ''}`} />
              ) : (
                <Play className="w-4 h-4" />
              )}
              <span>
                {isAnalysing
                  ? 'Consultando Hórus...'
                  : hasAnalysedItems
                  ? 'Reavaliar Itens'
                  : '1. Analisar Itens do Pedido'}
              </span>
            </button>
          )}

          {/* BOTÃO 2: ENVIAR AO HÓRUS (PÓS-CONFERÊNCIA OU PÓS-PROCESSAMENTO PRÉ-CONFERÊNCIA) */}
          {!horusPedidoVenda && ((isPostConference && !isCompletedOnBookinfo) || isCompletedOnBookinfo) && (
            <button
              type="button"
              onClick={handleOpenSendHorusModal}
              disabled={isSendingHorus}
              className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-purple-600 hover:bg-purple-700 active:scale-95 text-white text-xs font-bold transition shadow-md disabled:opacity-50 cursor-pointer"
            >
              <Send className="w-4 h-4" />
              <span>{isSendingHorus ? 'Enviando ao Hórus...' : 'Enviar Pedido ao Hórus'}</span>
            </button>
          )}

          {/* BOTÃO 3: VERIFICAR STATUS DO HÓRUS (quando em separação física) */}
          {isPostConference && horusPedidoVenda && !isHorusConferred && !isCompletedOnBookinfo && (
            <button
              type="button"
              onClick={refreshHorusStatus}
              disabled={isRefreshingStatus}
              className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-700 active:scale-95 text-white text-xs font-bold transition shadow-sm disabled:opacity-50 cursor-pointer"
            >
              <RefreshCw className={`w-4 h-4 ${isRefreshingStatus ? 'animate-spin' : ''}`} />
              <span>{isRefreshingStatus ? 'Checando...' : 'Verificar Conferência no Hórus'}</span>
            </button>
          )}

          {/* BOTÃO 4: CONFRONTAR CONFERÊNCIA HÓRUS (quando LFT/FAT) */}
          {isPostConference && horusPedidoVenda && isHorusConferred && !isCompletedOnBookinfo && (
            <button
              type="button"
              onClick={analysePostConference}
              disabled={isAnalysingPost}
              className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 active:scale-95 text-white text-xs font-bold transition shadow-md disabled:opacity-50 cursor-pointer"
            >
              <Play className="w-4 h-4" />
              <span>{isAnalysingPost ? 'Confrontando...' : '2. Confrontar Conferência Hórus'}</span>
            </button>
          )}

          {/* BOTÃO 5: PROCESSAR NA BOOKINFO */}
          {!isCompletedOnBookinfo ? (
            <button
              type="button"
              onClick={submitEvaluation}
              disabled={isSubmitting || !canSubmit}
              className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold transition shadow-md ${
                canSubmit
                  ? 'bg-emerald-600 hover:bg-emerald-700 active:scale-95 text-white cursor-pointer'
                  : 'bg-slate-200 dark:bg-slate-800 text-slate-400 dark:text-slate-600 cursor-not-allowed border border-slate-300/40 dark:border-slate-700/40'
              }`}
              title={
                !canSubmit
                  ? isPostConference
                    ? 'Bloqueado: Requer que o pedido seja conferido no Hórus (LFT ou FAT) e confrontado.'
                    : 'Bloqueado: Requer que a análise de catálogo tenha sido realizada primeiro.'
                  : 'Enviar avaliação e resposta definitiva para a Bookinfo'
              }
            >
              <CheckCircle2 className="w-4 h-4" />
              <span>
                {isSubmitting
                  ? 'Processando...'
                  : isPostConference
                  ? '3. Processar na Bookinfo'
                  : '2. Processar na Bookinfo'}
              </span>
            </button>
          ) : (
            <>
              {/* BOTÃO 6A: VERIFICAR FATURAMENTO NO HÓRUS (quando processado, integrado ao Hórus, mas ainda sem NF-e) */}
              {horusPedidoVenda && !isOrderFullyConcluded && !isHorusInvoiced && (
                <button
                  type="button"
                  onClick={refreshHorusStatus}
                  disabled={isRefreshingStatus}
                  className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-700 active:scale-95 text-white text-xs font-bold transition shadow-sm disabled:opacity-50 cursor-pointer"
                  title="Consultar no Hórus se o pedido já foi faturado (FAT) com Nota Fiscal"
                >
                  <RefreshCw className={`w-4 h-4 ${isRefreshingStatus ? 'animate-spin' : ''}`} />
                  <span>{isRefreshingStatus ? 'Checando NF-e...' : 'Verificar Faturamento no Hórus'}</span>
                </button>
              )}

              {/* BOTÃO 6B: ENVIAR XML NF-e & FINALIZAR PEDIDO NA BOOKINFO */}
              {horusPedidoVenda && !isOrderFullyConcluded && isHorusInvoiced && (
                <button
                  type="button"
                  onClick={sendNfeAndComplete}
                  disabled={isSendingNfe}
                  className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 active:scale-95 text-white text-xs font-bold transition shadow-md disabled:opacity-50 cursor-pointer"
                  title="Transmitir o XML da Nota Fiscal do Hórus para a Bookinfo e alterar o status do pedido para CONCLUÍDO"
                >
                  <FileText className="w-4 h-4" />
                  <span>
                    {isSendingNfe
                      ? 'Enviando XML & Concluindo...'
                      : isNfeSent
                      ? 'Concluir Pedido na Bookinfo'
                      : 'Enviar XML NF-e & Finalizar Pedido'}
                  </span>
                </button>
              )}

              <span className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-emerald-100 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-700 text-xs font-bold">
                <CheckCircle2 className="w-4 h-4" />
                {isOrderFullyConcluded ? 'NF-e Enviada & Concluído na Bookinfo' : 'Processado na Bookinfo'}
              </span>
            </>
          )}

        </div>
        )}
      </div>

      {/* ── 3.5. Confronto Automático com Campanhas Ativas (Planilhas Consolidadas) ── */}
      {Boolean(orderSettings.bookinfo_campaigns_enabled) && (orderData?.customer?.document || orderData?.bookinfo_api?.cnpjComprador) && (
        <BookinfoCampaignConfrontPanel
          orderId={String(params.id)}
          cnpj={String(orderData?.customer?.document || orderData?.bookinfo_api?.cnpjComprador || '')}
          refreshKey={campaignRefreshKey}
          canAddMissingItem={Boolean(canEditOriginOrder && isCustomerLinked)}
          onQuickSearchIsbn={handleQuickSearchIsbn}
        />
      )}

      {/* ── 4. Painel Principal de Itens e Conferência (Full Width 100%) ── */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl shadow-sm overflow-hidden flex flex-col">

        {/* Barra de Abas e Ações Rápidas */}
        <div className="px-4 sm:px-6 border-b border-slate-200 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-slate-50/50 dark:bg-slate-800/20">
          <div className="flex items-center gap-2 sm:gap-6 overflow-x-auto">
            <button
              onClick={() => handleTabChange('HORUS')}
              className={`py-3.5 font-bold text-xs sm:text-sm border-b-2 transition-colors flex items-center gap-2 whitespace-nowrap cursor-pointer ${
                activeTab === 'HORUS'
                  ? 'border-indigo-600 text-indigo-600 dark:border-indigo-400 dark:text-indigo-400'
                  : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              <Layers className="w-4 h-4" />
              <span>Análise B2B / Hórus ({analysedItems.length})</span>
              {hasAnalysedItems && (
                <span className="w-2 h-2 rounded-full bg-emerald-500 inline-block"></span>
              )}
            </button>

            <button
              onClick={() => handleTabChange('BOOKINFO')}
              className={`py-3.5 font-bold text-xs sm:text-sm border-b-2 transition-colors flex items-center gap-2 whitespace-nowrap cursor-pointer ${
                activeTab === 'BOOKINFO'
                  ? 'border-indigo-600 text-indigo-600 dark:border-indigo-400 dark:text-indigo-400'
                  : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              <ShoppingCart className="w-4 h-4" />
              <span>Itens Originais Bookinfo ({bookinfoItems.length})</span>
            </button>

            <button
              onClick={() => handleTabChange('SUGGESTIONS')}
              className={`py-3.5 font-bold text-xs sm:text-sm border-b-2 transition-colors flex items-center gap-2 whitespace-nowrap cursor-pointer ${
                activeTab === 'SUGGESTIONS'
                  ? 'border-indigo-600 text-indigo-600 dark:border-indigo-400 dark:text-indigo-400'
                  : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              <Sparkles className="w-4 h-4 text-amber-500" />
              <span>Sugestões Comerciais {suggestions.length > 0 && `(${suggestions.length})`}</span>
            </button>
          </div>

          {/* Ações da Barra de Abas: Adicionar Item (se módulo ativo) + Exportar Excel */}
          <div className="flex items-center gap-2 py-2 sm:py-0">
            {canEditOriginOrder && (
              <button
                type="button"
                onClick={handleOpenAddItemModal}
                disabled={!isCustomerLinked}
                className="flex items-center gap-1.5 bg-indigo-600 hover:bg-indigo-700 active:scale-95 text-white px-3.5 py-1.5 rounded-xl text-xs font-bold transition shadow-sm cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                title={
                  isCustomerLinked
                    ? 'Pesquisar itens na API do Hórus (Storefront B2B) para acrescentar ao pedido'
                    : 'Vincule o cliente no ERP primeiro para pesquisar itens na API do Hórus'
                }
              >
                <Plus className="w-4 h-4" />
                <span>Adicionar Item (API Hórus)</span>
              </button>
            )}
            <button
              type="button"
              onClick={handleExportExcel}
              className="flex items-center gap-1.5 bg-emerald-600 hover:bg-emerald-700 active:scale-95 text-white px-3.5 py-1.5 rounded-xl text-xs font-bold transition shadow-sm cursor-pointer ml-auto"
              title="Exportar dados para Excel (.xlsx)"
            >
              <FileSpreadsheet className="w-4 h-4" />
              <span>Exportar Excel</span>
            </button>
          </div>
        </div>

        {/* Pílulas de Resumo de Situações (Aba Hórus) */}
        {activeTab === 'HORUS' && hasAnalysedItems && (
          <div className="px-4 sm:px-6 py-3 bg-slate-50 dark:bg-slate-800/30 border-b border-slate-100 dark:border-slate-800/80 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider mr-1">Filtrar Situação:</span>
              {Object.entries(summary).map(([sit, count]) => (
                <SummaryPill
                  key={sit}
                  situation={sit}
                  count={count as number}
                  isSelected={selectedSituation === sit}
                  onClick={() => setSelectedSituation(prev => prev === sit ? null : sit)}
                />
              ))}

              {selectedSituation && (
                <button
                  type="button"
                  onClick={() => setSelectedSituation(null)}
                  className="text-xs font-bold text-rose-500 hover:text-rose-600 underline ml-1 cursor-pointer transition"
                >
                  Limpar filtro
                </button>
              )}

              {manualModifiedCount > 0 && (
                <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-purple-100 text-purple-800 dark:bg-purple-950/50 dark:text-purple-300 border border-purple-200 dark:border-purple-800 text-xs font-bold">
                  <Pencil className="w-3.5 h-3.5" />
                  {manualModifiedCount} alterado(s) / adicionado(s) manualmente
                </span>
              )}
            </div>

            {lastAnalysedAt && (
              <span className="text-[10px] text-slate-400 font-medium flex items-center gap-1">
                <Clock className="w-3.5 h-3.5" />
                Última análise: {new Date(lastAnalysedAt).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })}
              </span>
            )}
          </div>
        )}

        {/* Barra de Filtros e Busca */}
        <div className="px-4 sm:px-6 py-3 bg-white dark:bg-slate-900 border-b border-slate-100 dark:border-slate-800 flex flex-col md:flex-row md:items-center justify-between gap-3">
          {/* Campo de Busca */}
          <div className="relative flex-1 max-w-md">
            <span className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-slate-400">
              <Search className="w-4 h-4" />
            </span>
            <input
              type="text"
              placeholder="Buscar por título, ISBN ou editora..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-9 pr-4 py-2 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl text-xs font-medium placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/50 focus:border-indigo-500 transition-colors shadow-sm"
            />
          </div>

          {/* Opções de Ordenação */}
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider flex items-center gap-1">
              <SlidersHorizontal className="w-3.5 h-3.5" /> Ordenar por:
            </span>
            <div className="flex rounded-xl bg-slate-100 dark:bg-slate-800 p-1 border border-slate-200 dark:border-slate-700">
              <button
                onClick={() => {
                  if (sortBy === 'title') setSortOrder(prev => prev === 'asc' ? 'desc' : 'asc');
                  else { setSortBy('title'); setSortOrder('asc'); }
                }}
                className={`px-3 py-1 rounded-lg text-xs font-semibold transition flex items-center gap-1 cursor-pointer ${
                  sortBy === 'title' ? 'bg-white dark:bg-slate-700 text-slate-800 dark:text-white shadow-sm' : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
                }`}
              >
                Título
                {sortBy === 'title' ? (
                  sortOrder === 'asc' ? <ArrowUp className="w-3 h-3 text-indigo-500" /> : <ArrowDown className="w-3 h-3 text-indigo-500" />
                ) : (
                  <ArrowUpDown className="w-3 h-3 opacity-40" />
                )}
              </button>

              <button
                onClick={() => {
                  if (sortBy === 'qty') setSortOrder(prev => prev === 'asc' ? 'desc' : 'asc');
                  else { setSortBy('qty'); setSortOrder('asc'); }
                }}
                className={`px-3 py-1 rounded-lg text-xs font-semibold transition flex items-center gap-1 cursor-pointer ${
                  sortBy === 'qty' ? 'bg-white dark:bg-slate-700 text-slate-800 dark:text-white shadow-sm' : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
                }`}
              >
                Quantidade
                {sortBy === 'qty' ? (
                  sortOrder === 'asc' ? <ArrowUp className="w-3 h-3 text-indigo-500" /> : <ArrowDown className="w-3 h-3 text-indigo-500" />
                ) : (
                  <ArrowUpDown className="w-3 h-3 opacity-40" />
                )}
              </button>

              {activeTab === 'HORUS' && (
                <button
                  onClick={() => {
                    if (sortBy === 'situation') setSortOrder(prev => prev === 'asc' ? 'desc' : 'asc');
                    else { setSortBy('situation'); setSortOrder('asc'); }
                  }}
                  className={`px-3 py-1 rounded-lg text-xs font-semibold transition flex items-center gap-1 cursor-pointer ${
                    sortBy === 'situation' ? 'bg-white dark:bg-slate-700 text-slate-800 dark:text-white shadow-sm' : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
                  }`}
                >
                  Situação
                  {sortBy === 'situation' ? (
                    sortOrder === 'asc' ? <ArrowUp className="w-3 h-3 text-indigo-500" /> : <ArrowDown className="w-3 h-3 text-indigo-500" />
                  ) : (
                    <ArrowUpDown className="w-3 h-3 opacity-40" />
                  )}
                </button>
              )}
            </div>

            {sortBy !== 'default' && (
              <button
                onClick={() => { setSortBy('default'); setSortOrder('asc'); }}
                className="text-xs font-bold text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer"
              >
                Limpar
              </button>
            )}
          </div>
        </div>

        {/* ── Conteúdo das Abas ── */}
        <div className="p-4 sm:p-6 bg-slate-50/40 dark:bg-slate-950/20 min-h-[400px]">

          {/* ABA 1: ANÁLISE B2B / HÓRUS */}
          {activeTab === 'HORUS' && (
            analysedItems.length === 0 ? (
              <div className="py-16 flex flex-col items-center justify-center text-center space-y-4">
                <div className="p-4 bg-indigo-50 dark:bg-indigo-950/40 rounded-full border border-indigo-100 dark:border-indigo-800">
                  <Sparkles className="w-10 h-10 text-indigo-600 dark:text-indigo-400" />
                </div>
                <div className="max-w-md">
                  <h3 className="text-base font-bold text-slate-900 dark:text-white mb-1">
                    Análise Horus Pendente
                  </h3>
                  <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
                    Clique em <strong>&quot;1. Analisar Itens do Pedido&quot;</strong> na barra superior para consultar estoque, preços e políticas comerciais diretamente no ERP Hórus.
                  </p>
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                {filteredSortedItems.map((ev: any, idx: number) => {
                  const qtyRequested = ev.qty_requested ?? ev.quantity_requested ?? 0;
                  const qtyAvailable = ev.available_qty ?? 0;
                  const consignedBalance = Number(ev.consigned_balance ?? 0);
                  const hasStock = qtyAvailable >= qtyRequested;
                  const partnerDiscount = Number(ev.partner_discount || 0);
                  const discountAllowed = Number(ev.discount_allowed || 0);
                  const discountExceeded = partnerDiscount > discountAllowed;
                  const isCutSituation = ['esgotado', 'fora_catalogo', 'item_nao_comercializado', 'item_rejeitado', 'sem_estoque', 'sem_cadastro_erp'].includes(ev.partner_situation);
                  const hasConferenceResult = isPostConference ? (isHorusConferred || isCompletedOnBookinfo) : isCompletedOnBookinfo;
                  const fulfQty = ev.quantity_fulfilled !== undefined && ev.quantity_fulfilled !== null
                    ? Number(ev.quantity_fulfilled)
                    : ev.qty_fulfilled !== undefined && ev.qty_fulfilled !== null
                    ? Number(ev.qty_fulfilled)
                    : null;
                  const qtyAttended = isCutSituation
                    ? 0
                    : hasConferenceResult && fulfQty !== null
                    ? fulfQty
                    : ev.partner_situation === 'atendimento_parcial_sem_reserva'
                    ? Math.min(qtyRequested, qtyAvailable)
                    : qtyRequested;
                  const borderLeftClass = SITUATION_BORDER[ev.partner_situation] || 'border-l-4 border-l-slate-200 dark:border-l-slate-800';

                  return (
                    <div
                      key={ev.id || idx}
                      className={`bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4 sm:p-5 flex flex-col xl:flex-row xl:items-center justify-between gap-4 hover:shadow-md transition-all ${borderLeftClass}`}
                    >
                      {/* 1. Informações do Livro */}
                      <div className="flex-1 min-w-[280px] space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <h4 className="font-bold text-slate-900 dark:text-white text-sm sm:text-base leading-snug">
                            {ev.name || 'Item não localizado no Hórus'}
                          </h4>
                          {(ev.has_erp_registration === false || ev.partner_situation === 'sem_cadastro_erp') && (
                            <span className="inline-flex items-center gap-1 text-xs font-bold px-2 py-0.5 rounded bg-purple-100 text-purple-800 dark:bg-purple-900/40 dark:text-purple-300 border border-purple-200 dark:border-purple-800">
                              <AlertCircle className="w-3 h-3" /> Sem Cadastro no Hórus
                            </span>
                          )}
                          {ev.is_manual_added && (
                            <span className="inline-flex items-center gap-1 text-xs font-bold px-2 py-0.5 rounded bg-indigo-100 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800">
                              <Plus className="w-3 h-3" /> Adicionado Manual
                            </span>
                          )}
                          {!ev.is_manual_added && ev.original_quantity_requested != null && ev.original_quantity_requested !== qtyRequested && (
                            <span className="inline-flex items-center gap-1 text-xs font-bold px-2 py-0.5 rounded bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300 border border-amber-200 dark:border-amber-800">
                              <Pencil className="w-3 h-3" /> Qtd. Orig: {ev.original_quantity_requested} → {qtyRequested}
                            </span>
                          )}
                          {!ev.is_manual_added && ev.original_partner_discount != null && Math.abs(Number(ev.original_partner_discount) - partnerDiscount) > 0.01 && (
                            <span className="inline-flex items-center gap-1 text-xs font-bold px-2 py-0.5 rounded bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300 border border-amber-200 dark:border-amber-800">
                              <Pencil className="w-3 h-3" /> Desc. Orig: {Number(ev.original_partner_discount).toFixed(1)}% → {partnerDiscount.toFixed(1)}%
                            </span>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          <span className="font-mono text-slate-600 dark:text-slate-300 bg-slate-100 dark:bg-slate-800 px-2 py-0.5 rounded border border-slate-200 dark:border-slate-700">
                            {ev.isbn13 || ev.ean_isbn}
                          </span>
                          {ev.brand && ev.brand !== 'ND' && (
                            <span className="text-slate-500 dark:text-slate-400">
                              Editora: <strong className="text-slate-700 dark:text-slate-300">{ev.brand}</strong>
                            </span>
                          )}
                          {consignedBalance > 0 && (
                            <span className="inline-flex items-center gap-1 font-semibold text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-950/40 px-2 py-0.5 rounded border border-amber-200 dark:border-amber-800">
                              Consignado: <strong>{consignedBalance} un</strong>
                            </span>
                          )}
                          {isPostConference && hasAnalysedItems && (isHorusConferred || isCompletedOnBookinfo) && (
                            <span className="inline-flex items-center gap-1">
                              {qtyAttended >= qtyRequested && qtyRequested > 0 ? (
                                <span className="inline-flex items-center gap-1 font-bold text-[11px] text-emerald-700 dark:text-emerald-300 bg-emerald-100/80 dark:bg-emerald-950/60 px-2.5 py-0.5 rounded-lg border border-emerald-300 dark:border-emerald-700 shadow-xs">
                                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                                  Conferido Integral ({qtyAttended} un)
                                </span>
                              ) : qtyAttended > 0 ? (
                                <span className="inline-flex items-center gap-1 font-bold text-[11px] text-amber-800 dark:text-amber-200 bg-amber-100/90 dark:bg-amber-950/60 px-2.5 py-0.5 rounded-lg border border-amber-300 dark:border-amber-700 shadow-xs">
                                  <AlertTriangle className="w-3.5 h-3.5 text-amber-600" />
                                  Corte no Depósito: {qtyAttended} de {qtyRequested} un ({qtyRequested - qtyAttended} cortado)
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 font-bold text-[11px] text-rose-700 dark:text-rose-300 bg-rose-100/90 dark:bg-rose-950/60 px-2.5 py-0.5 rounded-lg border border-rose-300 dark:border-rose-700 shadow-xs">
                                  <XCircle className="w-3.5 h-3.5 text-rose-600" />
                                  Não Atendido na Conferência (0/{qtyRequested} un)
                                </span>
                              )}
                            </span>
                          )}
                        </div>
                      </div>

                      {/* 2. Métricas (Quantidades, Descontos, Situação) */}
                      <div className="flex flex-wrap items-center gap-3 sm:gap-6 shrink-0">

                        {/* Quantidades e Saldos */}
                        <div className={`flex items-center gap-2.5 sm:gap-3 px-3 py-2 rounded-xl border min-w-[170px] justify-around shadow-sm ${
                          hasStock
                            ? 'bg-emerald-50/50 border-emerald-200 dark:bg-emerald-950/20 dark:border-emerald-800/60'
                            : 'bg-rose-50/50 border-rose-200 dark:bg-rose-950/20 dark:border-rose-800/60'
                        }`}>
                          <div className="text-center" title="Quantidade solicitada no pedido">
                            <span className="text-[9px] text-slate-400 uppercase font-bold block">Pedida</span>
                            <span className="text-sm font-black text-slate-800 dark:text-slate-200">{qtyRequested}</span>
                          </div>
                          <div className="h-5 w-px bg-slate-200 dark:bg-slate-700" />
                          <div className="text-center" title="Estoque livre no Hórus ERP">
                            <span className="text-[9px] text-slate-400 uppercase font-bold block">Saldo</span>
                            <span className={`text-sm font-black ${hasStock ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-400'}`}>
                              {qtyAvailable}
                            </span>
                          </div>
                          <div className="h-5 w-px bg-slate-200 dark:bg-slate-700" />
                          <div className="text-center" title="Saldo consignado atual do cliente para este item">
                            <span className="text-[9px] text-amber-500 uppercase font-bold block">Consig.</span>
                            <span className="text-sm font-black text-amber-600 dark:text-amber-400">
                              {consignedBalance}
                            </span>
                          </div>
                          {(isCompletedOnBookinfo || (isPostConference && isHorusConferred)) && (
                            <>
                              <div className="h-5 w-px bg-slate-200 dark:bg-slate-700" />
                              <div className="text-center" title={isPostConference ? "Quantidade efetivamente separada e faturada pelo depósito no ERP Hórus" : "Quantidade aprovada no processamento e enviada ao Hórus"}>
                                <span className={`text-[9px] uppercase font-bold block ${isPostConference ? 'text-indigo-600 dark:text-indigo-400' : 'text-emerald-600 dark:text-emerald-400'}`}>
                                  {isPostConference ? 'Conferida' : 'Atendida'}
                                </span>
                                <span className={`text-sm font-black ${
                                  qtyAttended > 0
                                    ? (isPostConference && qtyAttended < qtyRequested ? 'text-amber-600 dark:text-amber-400' : 'text-emerald-600 dark:text-emerald-400')
                                    : 'text-rose-600 dark:text-rose-400'
                                }`}>
                                  {qtyAttended}
                                </span>
                              </div>
                            </>
                          )}
                        </div>

                        {/* Descontos */}
                        <div className={`flex items-center gap-3 px-3 py-2 rounded-xl border min-w-[130px] justify-around shadow-sm ${
                          discountExceeded
                            ? 'bg-amber-50/50 border-amber-200 dark:bg-amber-950/20 dark:border-amber-800/60'
                            : 'bg-slate-50 dark:bg-slate-800/40 border-slate-200 dark:border-slate-700'
                        }`}>
                          <div className="text-center">
                            <span className="text-[9px] text-slate-400 uppercase font-bold block">Prop.</span>
                            <span className="text-sm font-black text-slate-800 dark:text-slate-200">{partnerDiscount.toFixed(1)}%</span>
                          </div>
                          <div className="h-5 w-px bg-slate-200 dark:bg-slate-700" />
                          <div className="text-center">
                            <span className="text-xs text-slate-400 uppercase font-bold block">Autoriz.</span>
                            <span className={`text-sm font-black ${discountExceeded ? 'text-amber-600 dark:text-amber-400' : 'text-emerald-600 dark:text-emerald-400'}`}>
                              {discountAllowed.toFixed(1)}%
                            </span>
                          </div>
                        </div>

                        {/* Ações de Edição de Qtd / Desconto (quando módulo Alterar Pedido Origem está ativo) */}
                        {canEditOriginOrder && ev.id && (
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => handleOpenEditOriginItem(ev)}
                              className="inline-flex items-center gap-1 px-2.5 py-2 rounded-xl bg-indigo-50 hover:bg-indigo-100 text-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-300 dark:hover:bg-indigo-900/60 border border-indigo-200 dark:border-indigo-800 text-xs font-bold transition cursor-pointer"
                              title="Alterar quantidade e/ou desconto deste item"
                            >
                              <Pencil className="w-3.5 h-3.5" />
                              <span>Editar</span>
                            </button>
                            {ev.is_manual_added && (
                              <button
                                type="button"
                                disabled={removingItemId === ev.id}
                                onClick={() => removeManualItem(ev.id, ev.name || ev.isbn13)}
                                className="p-2 rounded-xl bg-rose-50 hover:bg-rose-100 text-rose-600 dark:bg-rose-950/40 dark:text-rose-400 border border-rose-200 dark:border-rose-800 transition cursor-pointer disabled:opacity-50"
                                title="Remover item adicionado manualmente"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            )}
                          </div>
                        )}

                        {/* Situação Atual */}
                        <div className="min-w-[140px] flex flex-col justify-center">
                          <span className="text-[9px] text-slate-400 uppercase font-bold block mb-1">Situação</span>
                          <SituationBadge situation={ev.partner_situation} manual={ev.sit_manual_change} />
                          {ev.situation_detail && (
                            <span className="text-[10px] text-slate-400 block mt-1 max-w-[160px] truncate" title={ev.situation_detail}>
                              {ev.situation_detail}
                            </span>
                          )}
                        </div>

                        {/* 3. Ajuste Manual Sem Cortes Laterais (Bloqueado se Concluído) */}
                        <div className="w-full sm:w-auto min-w-[190px] pt-2 sm:pt-0 border-t sm:border-t-0 border-slate-100 dark:border-slate-800 flex flex-col gap-1">
                          <span className="text-[9px] text-slate-400 uppercase font-bold block">
                            {isCompletedOnBookinfo ? 'Situação Final' : 'Ajuste Manual'}
                          </span>
                          <div className="relative w-full">
                            <select
                              value={ev.partner_situation || ''}
                              disabled={updatingItem === ev.id || isCompletedOnBookinfo}
                              onChange={(e) => {
                                if (ev.id) updateSituation(ev.id, ev.isbn13 || ev.ean_isbn, e.target.value);
                              }}
                              className={`w-full px-3 py-2 border rounded-xl text-xs font-bold transition shadow-sm pr-8 ${
                                isCompletedOnBookinfo
                                  ? 'bg-slate-100 text-slate-500 border-slate-200 dark:bg-slate-800/60 dark:text-slate-400 dark:border-slate-700 cursor-not-allowed opacity-80'
                                  : 'bg-slate-50 hover:bg-slate-100 dark:bg-slate-800 dark:hover:bg-slate-700/80 border-slate-300 dark:border-slate-600 text-slate-800 dark:text-slate-100 cursor-pointer outline-none focus:ring-2 focus:ring-indigo-500 appearance-none'
                              }`}
                            >
                              <option value="reservado_total">Atender Total</option>
                              <option value="atendimento_parcial_sem_reserva">Atend. Parcial</option>
                              <option value="sem_estoque">Sem Estoque</option>
                              <option value="esgotado">Esgotado</option>
                              <option value="fora_catalogo">Fora de Catálogo</option>
                              <option value="item_nao_comercializado">Não Comercializado</option>
                              <option value="sem_cadastro_erp">Sem Cadastro no ERP</option>
                              <option value="item_rejeitado">Rejeitar Item</option>
                            </select>
                            {!isCompletedOnBookinfo && (
                              <div className="absolute inset-y-0 right-0 flex items-center pr-3 pointer-events-none text-slate-400">
                                <span className="text-[10px]">▼</span>
                              </div>
                            )}
                          </div>
                          {updatingItem === ev.id && (
                            <span className="text-[10px] text-indigo-500 font-bold animate-pulse">Salvando...</span>
                          )}
                        </div>

                      </div>
                    </div>
                  );
                })}

                {filteredSortedItems.length === 0 && (
                  <div className="text-center py-12 text-slate-400 flex flex-col items-center justify-center gap-2">
                    <Search className="w-8 h-8 opacity-40 mb-1" />
                    <p className="font-bold text-sm">Nenhum item localizado</p>
                    <p className="text-xs">Não encontramos itens correspondentes aos filtros aplicados.</p>
                  </div>
                )}
              </div>
            )
          )}

          {/* ABA 2: ITENS ORIGINAIS BOOKINFO */}
          {activeTab === 'BOOKINFO' && (
            <div className="space-y-3">
              {filteredBookinfoItems.map((item: any, idx: number) => {
                const qty = item.quantidade ?? 0;
                const proposedDiscount = Number(item.descontoProposto || 0);

                return (
                  <div
                    key={idx}
                    className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 hover:shadow-md transition-all border-l-4 border-l-indigo-500"
                  >
                    <div className="flex-1 space-y-1">
                      <h4 className="font-bold text-slate-900 dark:text-white text-sm sm:text-base leading-snug">
                        {item.titulo || item.nome || 'Não Informado'}
                      </h4>
                      <span className="inline-block font-mono text-xs text-slate-500 dark:text-slate-400 bg-slate-100 dark:bg-slate-800 px-2 py-0.5 rounded border border-slate-200 dark:border-slate-700">
                        {item.isbn13}
                      </span>
                    </div>

                    <div className="flex items-center gap-4 shrink-0">
                      <div className="bg-slate-50 dark:bg-slate-800/40 px-4 py-2 rounded-xl border border-slate-200 dark:border-slate-700 text-center min-w-[100px]">
                        <span className="text-[9px] text-slate-400 block font-bold uppercase tracking-wider">Qtd. Pedida</span>
                        <span className="text-sm font-black text-slate-800 dark:text-slate-200">{qty}</span>
                      </div>
                      <div className="bg-slate-50 dark:bg-slate-800/40 px-4 py-2 rounded-xl border border-slate-200 dark:border-slate-700 text-center min-w-[100px]">
                        <span className="text-[9px] text-slate-400 block font-bold uppercase tracking-wider">Desconto</span>
                        <span className="text-sm font-black text-slate-800 dark:text-slate-200">{proposedDiscount.toFixed(2)}%</span>
                      </div>
                    </div>
                  </div>
                );
              })}

              {filteredBookinfoItems.length === 0 && (
                <div className="text-center py-12 text-slate-400 flex flex-col items-center justify-center gap-2">
                  <Search className="w-8 h-8 opacity-40 mb-1" />
                  <p className="font-bold text-sm">Nenhum item original encontrado</p>
                  <p className="text-xs">Verifique a busca digitada acima.</p>
                </div>
              )}
            </div>
          )}

          {/* ABA 3: SUGESTÕES COMERCIAIS */}
          {activeTab === 'SUGGESTIONS' && (
            <div className="space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-3 border-b border-slate-200 dark:border-slate-800 gap-3">
                <div>
                  <h3 className="font-bold text-slate-900 dark:text-white text-sm sm:text-base flex items-center gap-2">
                    <Sparkles className="w-5 h-5 text-amber-500" /> Sugestões Comerciais Inteligentes
                  </h3>
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                    Títulos com estoque livre e alto potencial que o cliente não incluiu neste pedido.
                  </p>
                </div>
                <button
                  onClick={fetchSuggestions}
                  disabled={loadingSuggestions}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition disabled:opacity-50 w-fit cursor-pointer"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${loadingSuggestions ? 'animate-spin' : ''}`} />
                  Atualizar Sugestões
                </button>
              </div>

              {loadingSuggestions ? (
                <div className="py-16 text-center text-slate-400 flex flex-col items-center justify-center gap-2">
                  <RefreshCw className="w-6 h-6 animate-spin text-indigo-500" />
                  <p className="text-sm font-medium">Buscando oportunidades comerciais...</p>
                </div>
              ) : suggestions.length === 0 ? (
                <div className="py-16 text-center text-slate-400 flex flex-col items-center justify-center gap-2">
                  <Package className="w-8 h-8 opacity-40 mb-1" />
                  <p className="font-bold text-sm">Nenhuma sugestão no momento</p>
                  <p className="text-xs">Todos os títulos com estoque livre já estão no pedido ou o estoque está esgotado.</p>
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
                  {suggestions.map((item, sIdx) => (
                    <div
                      key={item.product_id || sIdx}
                      className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4 flex flex-col justify-between hover:shadow-md transition-all border-l-4 border-l-amber-500"
                    >
                      <div>
                        <div className="flex items-start justify-between gap-2 mb-2">
                          <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200 dark:bg-amber-950/40 dark:text-amber-400 dark:border-amber-800">
                            {item.reason}
                          </span>
                          <span className="text-xs font-bold text-emerald-600 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-950/40 px-2 py-0.5 rounded">
                            {item.stock_balance} un disponíveis
                          </span>
                        </div>
                        <h4 className="font-bold text-slate-900 dark:text-white text-sm line-clamp-2 leading-tight">
                          {item.title}
                        </h4>
                        <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                          {item.brand && `Editora: ${item.brand}`}
                        </p>
                      </div>

                      <div className="mt-4 pt-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between">
                        <div>
                          <span className="text-[10px] uppercase font-bold text-slate-400 block">Preço de Capa</span>
                          <span className="text-sm font-bold text-slate-800 dark:text-slate-200">
                            {new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(item.price || 0)}
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() => {
                            if (item.isbn) {
                              navigator.clipboard.writeText(item.isbn);
                              toast.success(`ISBN ${item.isbn} copiado!`);
                            }
                          }}
                          className="px-3 py-1.5 rounded-xl bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 text-xs font-semibold transition cursor-pointer"
                          title="Copiar ISBN para sugerir ao cliente"
                        >
                          Copiar ISBN: <span className="font-mono">{item.isbn}</span>
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

        </div>
      </div>

      {/* ── 5. Modal de Observações do Pedido e Hórus ── */}
      {showNotesModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm animate-in fade-in">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl p-6 max-w-lg w-full shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
              <h3 className="font-bold text-base text-slate-900 dark:text-white flex items-center gap-2">
                <Info className="w-5 h-5 text-amber-500" />
                Observações do Pedido & Cliente
              </h3>
              <button
                onClick={() => setShowNotesModal(false)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-4 max-h-[60vh] overflow-y-auto">
              {order.observacao && (
                <div className="bg-blue-50/60 dark:bg-blue-950/20 border border-blue-100 dark:border-blue-900/40 p-4 rounded-2xl">
                  <span className="text-[10px] font-bold text-blue-600 dark:text-blue-400 uppercase tracking-wider block mb-1">
                    Observação enviada no Pedido (Bookinfo)
                  </span>
                  <p className="text-xs text-blue-950 dark:text-blue-200 leading-relaxed whitespace-pre-wrap">
                    {order.observacao}
                  </p>
                </div>
              )}

              {customer.commercial_notes && (
                <div className="bg-amber-50/60 dark:bg-amber-950/20 border border-amber-100 dark:border-amber-900/40 p-4 rounded-2xl">
                  <span className="text-[10px] font-bold text-amber-600 dark:text-amber-400 uppercase tracking-wider block mb-1">
                    Observações Fixas do Cliente (ERP Hórus)
                  </span>
                  <p className="text-xs text-amber-950 dark:text-amber-200 leading-relaxed whitespace-pre-wrap font-mono">
                    {customer.commercial_notes}
                  </p>
                </div>
              )}
            </div>

            <div className="pt-2 flex justify-end">
              <button
                type="button"
                onClick={() => setShowNotesModal(false)}
                className="px-4 py-2 bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 rounded-xl text-xs font-bold transition cursor-pointer"
              >
                Fechar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── 6. Modal de Resumo Financeiro, Limite de Crédito & Saldo Consignado ── */}
      {showFinancialModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm animate-in fade-in">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl p-6 max-w-md w-full shadow-2xl space-y-5">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
              <h3 className="font-bold text-base text-slate-900 dark:text-white flex items-center gap-2">
                <Wallet className="w-5 h-5 text-indigo-500" />
                Resumo de Crédito & Consignação
              </h3>
              <button
                onClick={() => setShowFinancialModal(false)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-3">
              <div className="flex justify-between items-center bg-slate-50 dark:bg-slate-800/50 p-3 rounded-xl border border-slate-200 dark:border-slate-700">
                <span className="text-xs text-slate-500 font-bold flex items-center gap-1.5">
                  <CreditCard className="w-4 h-4 text-slate-400" /> Limite de Crédito Total
                </span>
                <strong className="text-sm text-slate-900 dark:text-white font-black">
                  {new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(customer.credit_limit || 0)}
                </strong>
              </div>

              <div className="flex justify-between items-center bg-rose-50/50 dark:bg-rose-950/20 p-3 rounded-xl border border-rose-200 dark:border-rose-900/40">
                <span className="text-xs text-rose-600 font-bold flex items-center gap-1.5">
                  <DollarSign className="w-4 h-4" /> Débitos / Em Aberto
                </span>
                <strong className="text-sm text-rose-700 dark:text-rose-400 font-black">
                  {new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(customer.open_debts || 0)}
                </strong>
              </div>

              <div className="flex justify-between items-center bg-emerald-50/50 dark:bg-emerald-950/20 p-3 rounded-xl border border-emerald-200 dark:border-emerald-900/40">
                <span className="text-xs text-emerald-600 font-bold flex items-center gap-1.5">
                  <CheckCircle2 className="w-4 h-4" /> Saldo Disponível de Crédito
                </span>
                <strong className="text-sm text-emerald-700 dark:text-emerald-400 font-black">
                  {new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format((customer.credit_limit || 0) - (customer.open_debts || 0))}
                </strong>
              </div>

              {/* Card de Consignação */}
              <div className="bg-amber-50/60 dark:bg-amber-950/20 p-3.5 rounded-xl border border-amber-200 dark:border-amber-900/40 space-y-2">
                <div className="flex justify-between items-center">
                  <span className="text-xs text-amber-800 dark:text-amber-300 font-bold flex items-center gap-1.5">
                    <Package className="w-4 h-4 text-amber-600" /> Saldo Consignado Atual
                  </span>
                  <span className={`text-[10px] font-bold px-2 py-0.5 rounded uppercase ${
                    customer.consignment_status === 'ACTIVE'
                      ? 'bg-amber-200/80 text-amber-900 dark:bg-amber-900/60 dark:text-amber-200'
                      : 'bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-400'
                  }`}>
                    {customer.consignment_status === 'ACTIVE' ? 'Ativo' : 'Inativo'}
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-2 pt-1 border-t border-amber-200/60 dark:border-amber-900/40 text-xs">
                  <div>
                    <span className="text-[10px] text-slate-500 uppercase font-bold block">Quantidade</span>
                    <strong className="text-sm font-black text-amber-900 dark:text-amber-200">
                      {consignmentItemsCount} un
                    </strong>
                  </div>
                  <div>
                    <span className="text-[10px] text-slate-500 uppercase font-bold block">Valor Consignado</span>
                    <strong className="text-sm font-black text-amber-900 dark:text-amber-200">
                      {new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(consignmentValue)}
                    </strong>
                  </div>
                </div>
                {customer.id && (
                  <div className="pt-1">
                    <Link
                      href={`/customers/${customer.id}/consignment`}
                      target="_blank"
                      className="text-[11px] font-bold text-amber-700 dark:text-amber-300 hover:underline flex items-center gap-1"
                    >
                      <span>Ver contratos de consignação do cliente</span>
                      <ExternalLink className="w-3 h-3" />
                    </Link>
                  </div>
                )}
              </div>

              {/* Barra de Uso do Limite */}
              <div className="pt-2">
                <div className="flex justify-between items-end mb-1.5">
                  <span className="text-[10px] font-bold text-slate-500 uppercase tracking-wider">Uso do Limite</span>
                  <span className={`text-xs font-bold ${limitUsedPercent > 80 ? 'text-rose-600' : limitUsedPercent > 50 ? 'text-amber-600' : 'text-emerald-600'}`}>
                    {limitUsedPercent.toFixed(1)}%
                  </span>
                </div>
                <div className="h-2.5 w-full bg-slate-100 dark:bg-slate-800 rounded-full overflow-hidden shadow-inner">
                  <div
                    className={`h-full transition-all duration-700 ${
                      limitUsedPercent > 80 ? 'bg-rose-500' : limitUsedPercent > 50 ? 'bg-amber-500' : 'bg-emerald-500'
                    }`}
                    style={{ width: `${limitUsedPercent}%` }}
                  ></div>
                </div>
              </div>

              {customer.last_settlement_date && (
                <div className="text-center pt-2 text-xs text-slate-400">
                  Último acerto em: {new Date(customer.last_settlement_date).toLocaleDateString('pt-BR')}
                </div>
              )}
            </div>

            <div className="pt-2 flex justify-end">
              <button
                type="button"
                onClick={() => setShowFinancialModal(false)}
                className="px-4 py-2 bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 rounded-xl text-xs font-bold transition cursor-pointer"
              >
                Fechar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal: Enviar Pedido ao Hórus ERP (Escolha de Desconto + Senha de Supervisor Comercial) */}
      {showSendHorusModal && (() => {
        const hasCommercialSupervisorPwd = Boolean(orderData?.settings?.has_commercial_supervisor_password);
        const cutSituations = ['esgotado', 'fora_catalogo', 'item_nao_comercializado', 'item_rejeitado', 'sem_estoque', 'sem_cadastro_erp'];
        const eligibleForHorus = analysedItems.filter((it) => {
          if (isPostConference) return true;
          const sit = String(it.partner_situation || '').toLowerCase();
          if (cutSituations.includes(sit)) return false;
          const req = Number(it.qty_requested ?? it.quantity_requested ?? 0);
          const avail = Number(it.available_qty ?? 0);
          const eff = sit === 'atendimento_parcial_sem_reserva' ? Math.min(req, avail) : req;
          return eff > 0;
        });
        const itemsMissingPrice = eligibleForHorus.filter(
          (it) => Number(it.price_gross || 0) <= 0 && Number(it.unit_price || 0) <= 0
        );
        const estimatedNetTotal = eligibleForHorus.reduce((acc, it) => {
          const sit = String(it.partner_situation || '').toLowerCase();
          const req = Number(it.qty_requested ?? it.quantity_requested ?? 0);
          const avail = Number(it.available_qty ?? 0);
          const eff = (!isPostConference && sit === 'atendimento_parcial_sem_reserva') ? Math.min(req, avail) : req;
          const gross = Number(it.price_gross || 0);
          const prop = Number(it.partner_discount || 0);
          const netUnit = gross > 0 ? Math.round(gross * (1 - prop / 100) * 100) / 100 : Number(it.unit_price || 0);
          return acc + netUnit * eff;
        }, 0);
        const divergentItems = eligibleForHorus.filter(
          (it) =>
            Number(it.discount_allowed || 0) > 0 &&
            Math.abs(Number(it.partner_discount || 0) - Number(it.discount_allowed || 0)) > 0.01
        );
        return (
          <div className="fixed inset-0 z-50 bg-slate-950/65 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="w-full max-w-xl rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
              <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3 bg-slate-50/70 dark:bg-slate-900">
                <div className="flex items-center gap-2.5">
                  <div className="p-2 rounded-xl bg-purple-100 dark:bg-purple-950/50 text-purple-700 dark:text-purple-300">
                    <Send className="w-4 h-4" />
                  </div>
                  <div>
                    <h3 className="text-base font-bold text-slate-900 dark:text-white">
                      Enviar Pedido ao Hórus ERP
                    </h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Defina qual regra de desconto será aplicada na transmissão dos itens.
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  disabled={isSendingHorus}
                  onClick={() => setShowSendHorusModal(false)}
                  className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              <div className="p-5 overflow-y-auto space-y-4 flex-1">
                {/* Opção 1: Regra Padrão do Hórus */}
                <button
                  type="button"
                  onClick={() => {
                    setUseOrderDiscountOverride(false);
                    setSendHorusError(null);
                  }}
                  className={`w-full text-left p-4 rounded-xl border-2 transition-all cursor-pointer ${
                    !useOrderDiscountOverride
                      ? 'border-purple-600 bg-purple-50/60 dark:bg-purple-950/25 ring-1 ring-purple-500/20'
                      : 'border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700 bg-white dark:bg-slate-950/40'
                  }`}
                >
                  <div className="flex items-start gap-3">
                    <div
                      className={`mt-0.5 w-4 h-4 rounded-full border-2 flex items-center justify-center shrink-0 ${
                        !useOrderDiscountOverride
                          ? 'border-purple-600 bg-purple-600'
                          : 'border-slate-300 dark:border-slate-600'
                      }`}
                    >
                      {!useOrderDiscountOverride && <span className="w-1.5 h-1.5 rounded-full bg-white" />}
                    </div>
                    <div className="space-y-1">
                      <p className="text-sm font-bold text-slate-900 dark:text-white">
                        Seguir regra comercial do Hórus (Padrão)
                      </p>
                      <p className="text-[13px] text-slate-600 dark:text-slate-400 leading-snug">
                        Envia os itens sem <code>VLR_LIQUIDO</code>. O Hórus ERP aplica automaticamente o preço e desconto autorizado cadastrado para o cliente.
                      </p>
                    </div>
                  </div>
                </button>

                {/* Opção 2: Aplicar Desconto do Pedido Bookinfo (Fora da Regra — VLR_LIQUIDO) */}
                <button
                  type="button"
                  onClick={() => {
                    setUseOrderDiscountOverride(true);
                    setSendHorusError(null);
                  }}
                  className={`w-full text-left p-4 rounded-xl border-2 transition-all cursor-pointer ${
                    useOrderDiscountOverride
                      ? 'border-amber-500 bg-amber-50/70 dark:bg-amber-950/25 ring-1 ring-amber-500/20'
                      : 'border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700 bg-white dark:bg-slate-950/40'
                  }`}
                >
                  <div className="flex items-start gap-3">
                    <div
                      className={`mt-0.5 w-4 h-4 rounded-full border-2 flex items-center justify-center shrink-0 ${
                        useOrderDiscountOverride
                          ? 'border-amber-600 bg-amber-600'
                          : 'border-slate-300 dark:border-slate-600'
                      }`}
                    >
                      {useOrderDiscountOverride && <span className="w-1.5 h-1.5 rounded-full bg-white" />}
                    </div>
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="text-sm font-bold text-slate-900 dark:text-white">
                          Considerar desconto do pedido Bookinfo (Enviar VLR_LIQUIDO)
                        </p>
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-bold bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-300">
                          <Lock className="w-3 h-3" />
                          Requer Supervisor Comercial
                        </span>
                      </div>
                      <p className="text-[13px] text-slate-600 dark:text-slate-400 leading-snug">
                        Força o Hórus a obedecer o desconto proposto no pedido Bookinfo (<code>PROP.</code>), calculando e enviando o <code>VLR_LIQUIDO</code> item a item fora da política padrão.
                      </p>
                    </div>
                  </div>
                </button>

                {/* Detalhes + Campo Senha de Supervisor Comercial quando Opção 2 ativa */}
                {useOrderDiscountOverride && (
                  <div className="rounded-xl border border-amber-200 dark:border-amber-800/70 bg-amber-50/50 dark:bg-amber-950/20 p-4 space-y-3.5">
                    {/* Conferência de Segurança VLR_LIQUIDO antes do envio */}
                    <div className="rounded-lg border border-amber-300/70 dark:border-amber-800 bg-white dark:bg-slate-900 p-3 flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="text-xs font-bold text-slate-500 dark:text-slate-400 uppercase">
                          Conferência de Envio (VLR_LIQUIDO)
                        </p>
                        <p className="text-[13px] font-semibold text-slate-800 dark:text-slate-200 mt-0.5">
                          {eligibleForHorus.length} item(ns) elegíveis • Trava rígida ativa (nenhum item é enviado sem preço líquido)
                        </p>
                      </div>
                      <div className="text-right">
                        <span className="text-xs font-bold text-slate-500 dark:text-slate-400 block">Total Líquido Previsto</span>
                        <span className="text-sm font-black font-mono text-amber-800 dark:text-amber-300">
                          {new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(estimatedNetTotal)}
                        </span>
                      </div>
                    </div>

                    {itemsMissingPrice.length > 0 && (
                      <div className="rounded-xl border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/40 p-3 flex items-start gap-2 text-xs text-rose-800 dark:text-rose-200">
                        <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                        <span>
                          <strong>Atenção — Bloqueio de Segurança:</strong> {itemsMissingPrice.length} item(ns) elegíveis estão sem Preço de Capa/Unitário no Cronuz. Clique em <strong>Reavaliar Itens</strong> antes de enviar com <code>VLR_LIQUIDO</code> para garantir cálculo preciso.
                        </span>
                      </div>
                    )}

                    {divergentItems.length > 0 && (
                      <div className="space-y-1.5">
                        <p className="text-xs font-bold text-amber-900 dark:text-amber-200">
                          {divergentItems.length} item(ns) com desconto proposto diferente da regra do Hórus:
                        </p>
                        <div className="max-h-32 overflow-y-auto rounded-lg border border-amber-200/80 dark:border-amber-900/60 bg-white dark:bg-slate-900 divide-y divide-slate-100 dark:divide-slate-800">
                          {divergentItems.slice(0, 10).map((it, idx) => {
                            const gross = Number(it.price_gross || 0);
                            const prop = Number(it.partner_discount || 0);
                            const auth = Number(it.discount_allowed || 0);
                            const netVal = gross > 0 ? gross * (1 - prop / 100) : Number(it.unit_price || 0);
                            return (
                              <div key={`div-${it.id || idx}`} className="px-3 py-1.5 flex items-center justify-between gap-2 text-xs">
                                <span className="truncate font-semibold text-slate-800 dark:text-slate-200">
                                  {it.name || it.isbn13 || it.ean_isbn}
                                </span>
                                <span className="shrink-0 font-mono text-slate-600 dark:text-slate-300">
                                  PROP {prop.toFixed(1)}% (Hórus {auth.toFixed(1)}%) →{' '}
                                  <strong className="text-amber-800 dark:text-amber-300">
                                    {new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(netVal)}
                                  </strong>
                                </span>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}

                    {!hasCommercialSupervisorPwd ? (
                      <div className="rounded-xl border border-rose-200 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/30 p-3.5 space-y-2">
                        <div className="flex items-start gap-2 text-xs text-rose-800 dark:text-rose-200">
                          <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                          <span>
                            A <strong>Senha de Supervisor Comercial</strong> ainda não foi cadastrada para esta empresa. Configure-a antes de autorizar envios fora da política.
                          </span>
                        </div>
                        <Link
                          href="/commercial-policies"
                          target="_blank"
                          className="inline-flex items-center gap-1.5 text-xs font-bold text-indigo-700 dark:text-indigo-300 hover:underline"
                        >
                          <ShieldCheck className="w-3.5 h-3.5" />
                          Configurar Senha de Supervisor Comercial em Políticas Comerciais
                          <ExternalLink className="w-3 h-3" />
                        </Link>
                      </div>
                    ) : (
                      <div>
                        <label className="block text-xs font-bold text-slate-800 dark:text-slate-200 mb-1.5">
                          Senha de Supervisor Comercial *
                        </label>
                        <div className="relative">
                          <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                          <input
                            type={showSupervisorPassword ? 'text' : 'password'}
                            autoComplete="current-password"
                            value={supervisorPassword}
                            onChange={(e) => {
                              setSupervisorPassword(e.target.value);
                              setSendHorusError(null);
                            }}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter' && !isSendingHorus) {
                                e.preventDefault();
                                sendOrderToHorus();
                              }
                            }}
                            placeholder="Digite a senha do supervisor comercial..."
                            className="w-full pl-9 pr-10 py-2.5 rounded-xl border border-amber-300 dark:border-amber-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-amber-500"
                          />
                          <button
                            type="button"
                            tabIndex={-1}
                            onClick={() => setShowSupervisorPassword((prev) => !prev)}
                            className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 cursor-pointer"
                          >
                            {showSupervisorPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {sendHorusError && (
                  <div className="rounded-xl border border-rose-200 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/30 px-3.5 py-2.5 flex items-start gap-2 text-xs font-semibold text-rose-700 dark:text-rose-300">
                    <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                    <span>{sendHorusError}</span>
                  </div>
                )}
              </div>

              <div className="px-5 py-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/70 flex flex-col-reverse sm:flex-row items-stretch sm:items-center justify-end gap-2.5">
                <button
                  type="button"
                  disabled={isSendingHorus}
                  onClick={() => setShowSendHorusModal(false)}
                  className="px-4 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  disabled={
                    isSendingHorus ||
                    (useOrderDiscountOverride && (!hasCommercialSupervisorPwd || !supervisorPassword.trim() || itemsMissingPrice.length > 0))
                  }
                  onClick={sendOrderToHorus}
                  className={`px-5 py-2.5 rounded-xl text-[13px] font-bold text-white flex items-center justify-center gap-2 transition shadow-sm cursor-pointer disabled:opacity-50 ${
                    useOrderDiscountOverride
                      ? 'bg-amber-600 hover:bg-amber-700'
                      : 'bg-purple-600 hover:bg-purple-700'
                  }`}
                >
                  <Send className="w-4 h-4" />
                  <span>
                    {isSendingHorus
                      ? 'Enviando ao Hórus...'
                      : useOrderDiscountOverride
                      ? 'Autorizar e Enviar com VLR_LIQUIDO'
                      : 'Confirmar e Enviar ao Hórus'}
                  </span>
                </button>
              </div>
            </div>
          </div>
        );
      })()}

      {/* Modal: Executar Fluxo Sequencial (Barra de Progresso) */}
      {showAutoFlowModal && (() => {
        const totalSteps = autoFlowSteps.length || 1;
        const doneSteps = autoFlowSteps.filter((s) => s.status === 'done' || s.status === 'skipped').length;
        const progressPct = Math.round((doneSteps / totalSteps) * 100);
        const hasErrorStep = autoFlowSteps.some((s) => s.status === 'error');
        const hasSupervisorPwd = Boolean(orderData?.settings?.has_commercial_supervisor_password);

        return (
          <div className="fixed inset-0 z-50 bg-slate-950/65 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="w-full max-w-lg rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
              <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3 bg-indigo-50/70 dark:bg-indigo-950/25">
                <div className="flex items-center gap-2.5">
                  <div className="p-2 rounded-xl bg-indigo-100 dark:bg-indigo-900/50 text-indigo-700 dark:text-indigo-300">
                    <Zap className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-base font-bold text-slate-900 dark:text-white">
                      Executar Fluxo Completo do Pedido
                    </h3>
                    <p className="text-xs text-slate-600 dark:text-slate-400">
                      Rotina sequencial segura com parada automática em caso de erro.
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  disabled={autoFlowRunning}
                  onClick={() => setShowAutoFlowModal(false)}
                  className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer disabled:opacity-40"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              <div className="p-5 overflow-y-auto space-y-4">
                {/* Barra de Progresso */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs font-bold">
                    <span className="text-slate-600 dark:text-slate-300">
                      {autoFlowRunning
                        ? 'Executando etapas...'
                        : hasErrorStep
                        ? 'Fluxo interrompido para sua verificação'
                        : autoFlowFinished
                        ? 'Concluído com sucesso!'
                        : 'Pronto para iniciar'}
                    </span>
                    <span className="font-mono text-indigo-600 dark:text-indigo-400">{progressPct}%</span>
                  </div>
                  <div className="h-2.5 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                    <div
                      className={`h-full transition-all duration-300 rounded-full ${
                        hasErrorStep ? 'bg-rose-500' : progressPct === 100 ? 'bg-emerald-500' : 'bg-indigo-600'
                      }`}
                      style={{ width: `${progressPct}%` }}
                    />
                  </div>
                </div>

                {/* Lista de Etapas */}
                <div className="space-y-2">
                  {autoFlowSteps.map((step) => (
                    <div
                      key={step.key}
                      className={`p-3 rounded-xl border flex items-start gap-2.5 transition-all ${
                        step.status === 'done'
                          ? 'bg-emerald-50/70 border-emerald-200 dark:bg-emerald-950/25 dark:border-emerald-800'
                          : step.status === 'skipped'
                          ? 'bg-slate-50 border-slate-200 dark:bg-slate-800/40 dark:border-slate-700'
                          : step.status === 'running'
                          ? 'bg-indigo-50/80 border-indigo-300 dark:bg-indigo-950/35 dark:border-indigo-700'
                          : step.status === 'error'
                          ? 'bg-rose-50 border-rose-300 dark:bg-rose-950/35 dark:border-rose-800'
                          : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800'
                      }`}
                    >
                      <div className="mt-0.5 shrink-0">
                        {step.status === 'done' ? (
                          <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                        ) : step.status === 'skipped' ? (
                          <Check className="w-4 h-4 text-slate-400" />
                        ) : step.status === 'running' ? (
                          <RefreshCw className="w-4 h-4 text-indigo-600 animate-spin" />
                        ) : step.status === 'error' ? (
                          <XCircle className="w-4 h-4 text-rose-600" />
                        ) : (
                          <Clock className="w-4 h-4 text-slate-400" />
                        )}
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="text-[13px] font-bold text-slate-900 dark:text-white leading-snug">
                          {step.label}
                        </p>
                        {step.detail && (
                          <p
                            className={`text-xs mt-0.5 leading-snug ${
                              step.status === 'error'
                                ? 'text-rose-700 dark:text-rose-300 font-semibold'
                                : 'text-slate-600 dark:text-slate-400'
                            }`}
                          >
                            {step.detail}
                          </p>
                        )}
                      </div>
                    </div>
                  ))}
                </div>

                {/* Opção de Desconto no Envio ao Hórus antes de rodar */}
                {!autoFlowRunning && !autoFlowFinished && (
                  <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-800/30 p-3.5 space-y-2.5">
                    <label className="flex items-start gap-2.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={autoFlowUseOrderDiscount}
                        onChange={(e) => setAutoFlowUseOrderDiscount(e.target.checked)}
                        className="mt-0.5 rounded text-amber-600 focus:ring-amber-500 w-4 h-4"
                      />
                      <span className="text-xs text-slate-700 dark:text-slate-300 leading-snug">
                        <strong className="block text-slate-900 dark:text-white">
                          Enviar ao Hórus usando o desconto do pedido (<code>VLR_LIQUIDO</code>)
                        </strong>
                        Desmarcado: segue a regra comercial padrão do Hórus. Marcado: requer Senha de Supervisor Comercial.
                      </span>
                    </label>
                    {autoFlowUseOrderDiscount && (
                      hasSupervisorPwd ? (
                        <input
                          type="password"
                          value={autoFlowSupervisorPwd}
                          onChange={(e) => setAutoFlowSupervisorPwd(e.target.value)}
                          placeholder="Digite a senha de Supervisor Comercial..."
                          className="w-full px-3 py-2 rounded-xl border border-amber-300 dark:border-amber-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-amber-500"
                        />
                      ) : (
                        <p className="text-xs font-semibold text-rose-600 dark:text-rose-400">
                          Configure a Senha de Supervisor Comercial em Políticas Comerciais antes de usar esta opção.
                        </p>
                      )
                    )}
                  </div>
                )}
              </div>

              <div className="px-5 py-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/70 flex flex-col-reverse sm:flex-row items-stretch sm:items-center justify-end gap-2.5">
                <button
                  type="button"
                  disabled={autoFlowRunning}
                  onClick={() => setShowAutoFlowModal(false)}
                  className="px-4 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer disabled:opacity-50"
                >
                  {autoFlowFinished ? 'Fechar' : 'Cancelar'}
                </button>
                {!autoFlowFinished && (
                  <button
                    type="button"
                    disabled={
                      autoFlowRunning ||
                      (autoFlowUseOrderDiscount && (!hasSupervisorPwd || !autoFlowSupervisorPwd.trim()))
                    }
                    onClick={runSequentialFlow}
                    className="px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold flex items-center justify-center gap-2 transition shadow-sm cursor-pointer disabled:opacity-50"
                  >
                    <Zap className={`w-4 h-4 ${autoFlowRunning ? 'animate-pulse' : ''}`} />
                    <span>{autoFlowRunning ? 'Executando Fluxo...' : hasErrorStep ? 'Tentar Novamente' : 'Iniciar Fluxo'}</span>
                  </button>
                )}
              </div>
            </div>
          </div>
        );
      })()}

      {/* Modal: Adicionar Item ao Pedido Origem via API Hórus (Storefront B2B) */}
      {showAddItemModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/65 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-3xl rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
            <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3 bg-indigo-50/70 dark:bg-indigo-950/25">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-xl bg-indigo-100 dark:bg-indigo-900/50 text-indigo-700 dark:text-indigo-300">
                  <Plus className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900 dark:text-white">
                    Adicionar Item ao Pedido (API Hórus B2B)
                  </h3>
                  <p className="text-xs text-slate-600 dark:text-slate-400">
                    Pesquisa o catálogo na API do Hórus trazendo o desconto padrão do cliente, permitindo ajustar quantidade e desconto.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowAddItemModal(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-5 border-b border-slate-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900">
              <form onSubmit={searchHorusCatalog} className="flex flex-col sm:flex-row gap-2">
                <div className="relative flex-1">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={horusCatalogQuery}
                    onChange={(e) => setHorusCatalogQuery(e.target.value)}
                    placeholder="Digite o ISBN-13 ou título do livro..."
                    autoFocus
                    className="w-full pl-9 pr-4 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
                <button
                  type="submit"
                  disabled={searchingHorusCatalog}
                  className="px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold flex items-center justify-center gap-2 transition cursor-pointer disabled:opacity-50 shrink-0"
                >
                  {searchingHorusCatalog ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />}
                  <span>{searchingHorusCatalog ? 'Buscando...' : 'Pesquisar na API'}</span>
                </button>
              </form>
            </div>

            <div className="p-5 overflow-y-auto flex-1 space-y-3">
              {horusCatalogError && (
                <div className="rounded-xl border border-rose-200 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/30 p-3.5 text-xs font-semibold text-rose-700 dark:text-rose-300 flex items-start gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>{horusCatalogError}</span>
                </div>
              )}

              {!horusCatalogSearched ? (
                <div className="py-12 text-center text-slate-500 dark:text-slate-400 text-[13px]">
                  Pesquise por ISBN ou título para consultar saldo, preço capa e desconto padrão deste cliente na API do Hórus.
                </div>
              ) : searchingHorusCatalog ? (
                <div className="py-12 flex flex-col items-center justify-center gap-2.5 text-slate-500">
                  <RefreshCw className="w-6 h-6 animate-spin text-indigo-600" />
                  <span className="text-[13px] font-medium">Consultando acervo na API do Hórus...</span>
                </div>
              ) : horusCatalogResults.length === 0 ? (
                <div className="py-12 text-center text-slate-500 dark:text-slate-400 text-[13px]">
                  Nenhum item encontrado no Hórus para &quot;{horusCatalogQuery}&quot;.
                </div>
              ) : (
                horusCatalogResults.map((item) => {
                  const draft = addItemDrafts[item.isbn13] || { qty: 1, discount: Number(item.discount_allowed || 0) };
                  const previewNet = Number(item.price_gross || 0) * (1 - Number(draft.discount || 0) / 100);
                  const alreadyInOrder = analysedItems.some((a: any) => (a.isbn13 || a.ean_isbn) === item.isbn13);
                  return (
                    <div
                      key={item.isbn13}
                      className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/40 dark:bg-slate-950/40 p-3.5 flex flex-col md:flex-row md:items-center justify-between gap-3"
                    >
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <h4 className="text-[13px] font-bold text-slate-900 dark:text-white leading-snug">
                            {item.name}
                          </h4>
                          {alreadyInOrder && (
                            <span className="text-xs font-bold px-2 py-0.5 rounded bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300">
                              Já no pedido (irá somar qtd)
                            </span>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600 dark:text-slate-400">
                          <span className="font-mono bg-white dark:bg-slate-900 px-2 py-0.5 rounded border border-slate-200 dark:border-slate-700">
                            {item.isbn13}
                          </span>
                          {item.brand && <span>{item.brand}</span>}
                          <span>•</span>
                          <span className={item.available_qty > 0 ? 'text-emerald-700 dark:text-emerald-400 font-bold' : 'text-rose-600 font-bold'}>
                            Saldo: {item.available_qty} un
                          </span>
                          <span>•</span>
                          <span>
                            Capa: <strong>{new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(item.price_gross || 0)}</strong>
                          </span>
                          <span>•</span>
                          <span className="text-indigo-700 dark:text-indigo-300 font-semibold">
                            Padrão Cliente: {Number(item.discount_allowed || 0).toFixed(1)}%
                          </span>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2 shrink-0">
                        <div className="w-20">
                          <label className="block text-xs font-bold text-slate-500 mb-0.5">Qtd</label>
                          <input
                            type="number"
                            min={1}
                            value={draft.qty}
                            onChange={(e) =>
                              setAddItemDrafts((prev) => ({
                                ...prev,
                                [item.isbn13]: { ...draft, qty: Math.max(1, parseInt(e.target.value, 10) || 1) },
                              }))
                            }
                            className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-mono font-bold text-slate-900 dark:text-white text-center"
                          />
                        </div>

                        <div className="w-28">
                          <label className="block text-xs font-bold text-slate-500 mb-0.5">Desc. (%)</label>
                          <CurrencyInput
                            value={draft.discount}
                            onChangeValue={(val) =>
                              setAddItemDrafts((prev) => ({
                                ...prev,
                                [item.isbn13]: { ...draft, discount: val },
                              }))
                            }
                            suffixStr="%"
                            max={100}
                            className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-mono font-bold text-slate-900 dark:text-white"
                          />
                        </div>

                        <div className="text-right min-w-[78px] pt-4">
                          <span className="text-xs font-mono font-bold text-emerald-700 dark:text-emerald-400">
                            {new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(previewNet)}
                          </span>
                        </div>

                        <div className="pt-4">
                          <button
                            type="button"
                            disabled={addingItemIsbn === item.isbn13}
                            onClick={() => addItemToOrder(item)}
                            className="px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold flex items-center gap-1 transition cursor-pointer disabled:opacity-50"
                          >
                            <Plus className="w-3.5 h-3.5" />
                            <span>{addingItemIsbn === item.isbn13 ? 'Salvando...' : alreadyInOrder ? 'Somar' : 'Adicionar'}</span>
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}

      {/* Modal: Editar Quantidade e Desconto do Item (Alterar Pedido Origem) */}
      {editingOriginItem && (
        <div className="fixed inset-0 z-50 bg-slate-950/65 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3 bg-indigo-50/70 dark:bg-indigo-950/25">
              <div>
                <h3 className="text-base font-bold text-slate-900 dark:text-white">
                  Alterar Quantidade & Desconto
                </h3>
                <p className="text-xs text-slate-600 dark:text-slate-400 truncate max-w-[300px]">
                  {editingOriginItem.name} ({editingOriginItem.isbn13 || editingOriginItem.ean_isbn})
                </p>
              </div>
              <button
                type="button"
                disabled={savingOriginEdit}
                onClick={() => setEditingOriginItem(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-white cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-5 space-y-4">
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/40 p-3 flex items-center justify-between text-xs">
                <span className="text-slate-600 dark:text-slate-400">
                  Saldo Hórus: <strong className="text-slate-900 dark:text-white">{editingOriginItem.available_qty ?? 0} un</strong>
                </span>
                <span className="text-slate-600 dark:text-slate-400">
                  Desc. Padrão Cliente: <strong className="text-emerald-700 dark:text-emerald-400">{Number(editingOriginItem.discount_allowed || 0).toFixed(2)}%</strong>
                </span>
              </div>

              <div className="grid grid-cols-2 gap-3.5">
                <div>
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                    Quantidade Pedida
                  </label>
                  <input
                    type="number"
                    min={1}
                    value={editOriginQty}
                    onChange={(e) => setEditOriginQty(Math.max(1, parseInt(e.target.value, 10) || 1))}
                    className="w-full px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] font-mono font-bold text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                    Desconto (%)
                  </label>
                  <CurrencyInput
                    value={editOriginDiscount}
                    onChangeValue={setEditOriginDiscount}
                    suffixStr="%"
                    max={100}
                    className="w-full px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] font-mono font-bold text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
              </div>

              <p className="text-xs text-slate-500 dark:text-slate-400">
                Os valores originais da Bookinfo ficam preservados automaticamente para auditoria e rastreamento.
              </p>
            </div>

            <div className="px-5 py-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/70 flex items-center justify-end gap-2">
              <button
                type="button"
                disabled={savingOriginEdit}
                onClick={() => setEditingOriginItem(null)}
                className="px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-300 cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={savingOriginEdit}
                onClick={saveOriginItemEdit}
                className="px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
              >
                <Save className="w-4 h-4" />
                <span>{savingOriginEdit ? 'Salvando...' : 'Salvar Alteração'}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal: Condições Comerciais Padrão no Horus Direct (UCadCliPoliticaDesc) */}
      {showHorusPolicyModal && (() => {
        const filteredTransp = horusPolicyOptions.transportadoras.filter((t) => {
          const q = transpSearch.trim().toLowerCase();
          if (!q) return true;
          return (
            t.nom_transp.toLowerCase().includes(q) ||
            String(t.cod_transp).includes(q)
          );
        });
        const condicaoCodes = horusPolicyOptions.condicoes_prazo.map((c) => c.code);
        const condicaoOptions =
          horusPolicyForm.condicao_pagamento && !condicaoCodes.includes(horusPolicyForm.condicao_pagamento)
            ? [
                { code: horusPolicyForm.condicao_pagamento, label: `${horusPolicyForm.condicao_pagamento} (Atual no Horus)` },
                ...horusPolicyOptions.condicoes_prazo,
              ]
            : horusPolicyOptions.condicoes_prazo;

        return (
          <div className="fixed inset-0 z-50 bg-slate-950/65 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="w-full max-w-2xl rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl overflow-hidden flex flex-col max-h-[92vh]">
              <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3 bg-emerald-50/70 dark:bg-emerald-950/25">
                <div className="flex items-center gap-2.5">
                  <div className="p-2 rounded-xl bg-emerald-100 dark:bg-emerald-900/50 text-emerald-700 dark:text-emerald-300">
                    <SlidersHorizontal className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-base font-bold text-slate-900 dark:text-white">
                      Política de Desconto & Condições de Pagamento (Horus Direct)
                    </h3>
                    <p className="text-xs text-slate-600 dark:text-slate-400">
                      {horusPolicyMeta?.found
                        ? `Cód. Horus #${horusPolicyMeta.cod_cli} • ${horusPolicyMeta.nom_cli}`
                        : `CNPJ: ${customerCnpjRaw}`}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  disabled={savingHorusPolicy}
                  onClick={() => setShowHorusPolicyModal(false)}
                  className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              <div className="p-5 overflow-y-auto space-y-5 flex-1">
                {loadingHorusPolicy ? (
                  <div className="py-12 flex flex-col items-center justify-center gap-3 text-slate-500">
                    <RefreshCw className="w-6 h-6 animate-spin text-emerald-600" />
                    <span className="text-[13px] font-medium">Consultando cadastro do cliente no Horus Direct...</span>
                  </div>
                ) : !horusPolicyMeta?.found ? (
                  <div className="rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 p-4 flex items-start gap-2.5 text-[13px] text-amber-900 dark:text-amber-200">
                    <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
                    <span>{horusPolicyError || 'Cliente não localizado na tabela CLIENTES do Horus Direct.'}</span>
                  </div>
                ) : (
                  <>
                    {/* Bloco 1: Desconto, Forma de Pagamento e Prazo */}
                    <div className="grid grid-cols-1 sm:grid-cols-12 gap-3.5">
                      <div className="sm:col-span-3">
                        <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                          Desconto Autorizado
                        </label>
                        <CurrencyInput
                          value={horusPolicyForm.vlr_desc_cli}
                          onChangeValue={(val) => setHorusPolicyForm((prev) => ({ ...prev, vlr_desc_cli: val }))}
                          suffixStr="%"
                          max={100}
                          className="w-full px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] font-mono font-bold text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
                        />
                      </div>

                      <div className="sm:col-span-5">
                        <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                          Forma de Pagamento
                        </label>
                        <select
                          value={horusPolicyForm.cod_forma}
                          onChange={(e) => setHorusPolicyForm((prev) => ({ ...prev, cod_forma: e.target.value }))}
                          className="w-full px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-emerald-500 cursor-pointer"
                        >
                          <option value="">— Não definida —</option>
                          {horusPolicyOptions.formas_pagto.map((f) => (
                            <option key={f.cod_forma} value={String(f.cod_forma)}>
                              {f.nom_forma} (#{f.cod_forma})
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="sm:col-span-4">
                        <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                          Prazo Autorizado (Ex.: 30/60/90)
                        </label>
                        <div className="flex items-center gap-1.5">
                          <input
                            type="text"
                            maxLength={100}
                            value={horusPolicyForm.prazo_vencimentos}
                            onChange={(e) => setHorusPolicyForm((prev) => ({ ...prev, prazo_vencimentos: e.target.value }))}
                            placeholder="60"
                            className="w-full px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] font-mono text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
                          />
                          <select
                            value={horusPolicyForm.condicao_pagamento}
                            onChange={(e) => setHorusPolicyForm((prev) => ({ ...prev, condicao_pagamento: e.target.value }))}
                            title="Tipo de contagem do prazo"
                            className="w-24 shrink-0 px-2 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] font-bold text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-emerald-500 cursor-pointer"
                          >
                            <option value="">—</option>
                            {condicaoOptions.map((c) => (
                              <option key={c.code} value={c.code}>
                                {c.code}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>
                    </div>

                    {/* Bloco 2: Informações Bancárias */}
                    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/30 p-4 space-y-3">
                      <p className="text-xs font-bold text-slate-600 dark:text-slate-300 uppercase tracking-wider flex items-center gap-1.5">
                        <Landmark className="w-3.5 h-3.5 text-slate-500" />
                        Informações Bancárias
                      </p>
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                        <div>
                          <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">Banco</label>
                          <input
                            type="text"
                            maxLength={50}
                            value={horusPolicyForm.desc_banco}
                            onChange={(e) => setHorusPolicyForm((prev) => ({ ...prev, desc_banco: e.target.value }))}
                            placeholder="Ex.: Itaú / Bradesco"
                            className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
                          />
                        </div>
                        <div>
                          <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">Agência</label>
                          <input
                            type="text"
                            maxLength={50}
                            value={horusPolicyForm.desc_agencia}
                            onChange={(e) => setHorusPolicyForm((prev) => ({ ...prev, desc_agencia: e.target.value }))}
                            placeholder="Agência"
                            className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
                          />
                        </div>
                        <div>
                          <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">Conta Nro.</label>
                          <input
                            type="text"
                            maxLength={50}
                            value={horusPolicyForm.desc_contac}
                            onChange={(e) => setHorusPolicyForm((prev) => ({ ...prev, desc_contac: e.target.value }))}
                            placeholder="Conta"
                            className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
                          />
                        </div>
                      </div>
                    </div>

                    {/* Bloco 3: Transportadora de Preferência e Frete Padrão */}
                    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/30 p-4 space-y-3.5">
                      <p className="text-xs font-bold text-slate-600 dark:text-slate-300 uppercase tracking-wider flex items-center gap-1.5">
                        <Truck className="w-3.5 h-3.5 text-slate-500" />
                        Logística & Frete Padrão
                      </p>

                      <div className="space-y-2">
                        <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400">
                          Transportadora de Preferência
                        </label>
                        <div className="grid grid-cols-1 sm:grid-cols-12 gap-2">
                          <div className="sm:col-span-5 relative">
                            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                            <input
                              type="text"
                              value={transpSearch}
                              onChange={(e) => setTranspSearch(e.target.value)}
                              placeholder="Filtrar transportadora..."
                              className="w-full pl-8 pr-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
                            />
                          </div>
                          <div className="sm:col-span-7">
                            <select
                              value={horusPolicyForm.cod_transp}
                              onChange={(e) => setHorusPolicyForm((prev) => ({ ...prev, cod_transp: e.target.value }))}
                              className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-emerald-500 cursor-pointer"
                            >
                              <option value="">— Nenhuma transportadora padrão —</option>
                              {filteredTransp.map((t) => (
                                <option key={t.cod_transp} value={String(t.cod_transp)}>
                                  {t.nom_transp} (#{t.cod_transp})
                                </option>
                              ))}
                            </select>
                          </div>
                        </div>
                      </div>

                      <div>
                        <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-2">
                          Frete Padrão
                        </label>
                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                          {horusPolicyOptions.tipos_frete.map((opt) => {
                            const selected = horusPolicyForm.tipo_frete === opt.code;
                            return (
                              <button
                                key={opt.code || 'manual'}
                                type="button"
                                onClick={() => setHorusPolicyForm((prev) => ({ ...prev, tipo_frete: opt.code }))}
                                className={`px-3 py-2.5 rounded-xl border text-[13px] font-semibold flex items-center gap-2 transition cursor-pointer ${
                                  selected
                                    ? 'border-emerald-600 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-800 dark:text-emerald-200 ring-1 ring-emerald-500/20'
                                    : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-700 dark:text-slate-300 hover:border-slate-300'
                                }`}
                              >
                                <span
                                  className={`w-3.5 h-3.5 rounded-full border-2 flex items-center justify-center shrink-0 ${
                                    selected ? 'border-emerald-600 bg-emerald-600' : 'border-slate-300 dark:border-slate-600'
                                  }`}
                                >
                                  {selected && <span className="w-1.5 h-1.5 rounded-full bg-white" />}
                                </span>
                                <span>{opt.label}</span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    </div>

                    {horusPolicyError && (
                      <div className="rounded-xl border border-rose-200 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/30 px-3.5 py-2.5 flex items-start gap-2 text-xs font-semibold text-rose-700 dark:text-rose-300">
                        <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                        <span>{horusPolicyError}</span>
                      </div>
                    )}
                  </>
                )}
              </div>

              <div className="px-5 py-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/70 flex flex-col-reverse sm:flex-row items-stretch sm:items-center justify-end gap-2.5">
                <button
                  type="button"
                  disabled={savingHorusPolicy}
                  onClick={() => setShowHorusPolicyModal(false)}
                  className="px-4 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer"
                >
                  Fechar
                </button>
                {horusPolicyMeta?.found && (
                  <button
                    type="button"
                    disabled={savingHorusPolicy || loadingHorusPolicy}
                    onClick={saveHorusPolicy}
                    className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-[13px] font-bold flex items-center justify-center gap-2 transition shadow-sm cursor-pointer disabled:opacity-50"
                  >
                    <Save className="w-4 h-4" />
                    <span>{savingHorusPolicy ? 'Salvando no Horus...' : 'Confirmar e Salvar no Horus'}</span>
                  </button>
                )}
              </div>
            </div>
          </div>
        );
      })()}

      {/* Modal: Cancelar / Recusar Pedido na Bookinfo */}
      {showCancelBookinfoModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/65 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-lg rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
            <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3 bg-rose-50/70 dark:bg-rose-950/25">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-xl bg-rose-100 dark:bg-rose-900/50 text-rose-700 dark:text-rose-300">
                  <XCircle className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900 dark:text-white">
                    Cancelar Pedido na Bookinfo
                  </h3>
                  <p className="text-xs text-slate-600 dark:text-slate-400">
                    Pedido #{order.id} • Status atual na Bookinfo: <strong>{orderStatus || 'NOVO'}</strong>
                  </p>
                </div>
              </div>
              <button
                type="button"
                disabled={isCancellingBookinfo}
                onClick={() => setShowCancelBookinfoModal(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-5 overflow-y-auto space-y-4">
              <p className="text-[13px] text-slate-700 dark:text-slate-300 leading-relaxed">
                Esta ação executará duas etapas diretamente na API oficial da Bookinfo e encerrará o pedido no Cronuz:
              </p>
              <ul className="text-xs text-slate-700 dark:text-slate-300 space-y-1.5 bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 rounded-xl p-3 list-disc list-inside">
                <li>
                  Alterar a situação de <strong>todos os {bookinfoItems.length || analysedItems.length} item(ns)</strong> para <strong>Rejeitado</strong> (<code>ITEM_REJEITADO</code>, quantidade efetiva <code>0</code>);
                </li>
                <li>
                  Alterar o status do pedido na Bookinfo para <strong>RECUSADO</strong> e marcar como <strong>Cancelado</strong> no Cronuz.
                </li>
              </ul>

              {orderStatus === 'PROCESSADO' && (
                <div className="rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 p-3.5 flex items-start gap-2.5 text-xs text-amber-900 dark:text-amber-200">
                  <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                  <span>
                    Este pedido já está como <strong>PROCESSADO</strong> na Bookinfo. Todos os itens serão alterados para <strong>ITEM_REJEITADO (qtd 0)</strong> na Bookinfo e atualizados no Cronuz B2B. Caso a Bookinfo não permita alterar o cabeçalho para RECUSADO após processado, o pedido será encerrado como <strong>Cancelado</strong> no Cronuz com todos os itens rejeitados.
                  </span>
                </div>
              )}

              {horusPedidoVenda && (
                <div className="rounded-xl border border-rose-200 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/35 p-3.5 flex items-start gap-2.5 text-xs text-rose-900 dark:text-rose-200">
                  <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                  <span>
                    <strong>Atenção ERP Hórus:</strong> Este pedido já possui o pedido <strong>#{horusPedidoVenda}</strong> integrado no Hórus ({horusStatus || 'em andamento'}). O cancelamento na Bookinfo <strong>não cancela</strong> automaticamente o pedido no Hórus — lembre-se de cancelá-lo lá se ainda estiver em aberto.
                  </span>
                </div>
              )}

              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                  Motivo do cancelamento (opcional — salvo no histórico do Cronuz)
                </label>
                <textarea
                  rows={3}
                  value={cancelBookinfoReason}
                  onChange={(e) => setCancelBookinfoReason(e.target.value)}
                  placeholder="Ex.: Cliente solicitou cancelamento, divergência comercial, pedido duplicado..."
                  className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-rose-500 resize-none"
                />
              </div>

              {cancelBookinfoError && (
                <div className="rounded-xl border border-rose-200 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/30 px-3.5 py-2.5 flex items-start gap-2 text-xs font-semibold text-rose-700 dark:text-rose-300">
                  <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                  <span>{cancelBookinfoError}</span>
                </div>
              )}
            </div>

            <div className="px-5 py-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/70 flex flex-col-reverse sm:flex-row items-stretch sm:items-center justify-end gap-2.5">
              <button
                type="button"
                disabled={isCancellingBookinfo}
                onClick={() => setShowCancelBookinfoModal(false)}
                className="px-4 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer"
              >
                Voltar
              </button>
              <button
                type="button"
                disabled={isCancellingBookinfo}
                onClick={cancelBookinfoOrder}
                className="px-5 py-2.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-[13px] font-bold flex items-center justify-center gap-2 transition shadow-sm cursor-pointer disabled:opacity-50"
              >
                <XCircle className="w-4 h-4" />
                <span>{isCancellingBookinfo ? 'Cancelando na Bookinfo...' : 'Confirmar Cancelamento na Bookinfo'}</span>
              </button>
            </div>
          </div>
        </div>
      )}

    </div>
  );
}
