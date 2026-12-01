'use client';

import React, { useState, useEffect, use, useCallback, useMemo, useRef } from 'react';
import { getToken, getUser } from '@/lib/auth';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import {
  Layers,
  ArrowLeft,
  CheckCircle2,
  Play,
  Info,
  AlertTriangle,
  AlertCircle,
  ShoppingCart,
  Wallet,
  Package,
  Sparkles,
  RefreshCw,
  Clock,
  ArrowUpDown,
  Search,
  ArrowUp,
  ArrowDown,
  SlidersHorizontal,
  FileSpreadsheet,
  FileText,
  Send,
  X,
  RotateCcw,
  XCircle,
  Trash2,
  ShieldCheck,
  Plus,
  Upload,
  Mail,
  Keyboard,
  Loader2,
  Settings2,
  HelpCircle,
  Columns3,
  Maximize2,
  Minimize2,
  ChevronUp,
  ChevronDown,
  ChevronsUpDown,
  Eye,
  EyeOff,
  Scale,
  DollarSign,
  Calendar,
  Save,
  BookOpen,
  History,
} from 'lucide-react';
import CustomerAutocomplete from '@/components/CustomerAutocomplete';
import { toast } from 'sonner';
import * as XLSX from 'xlsx';
import { CurrencyInput } from '@/components/CurrencyInput';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

const SITUATION_LABELS: Record<string, string> = {
  reservado_total: 'Atender Total',
  atendimento_parcial_sem_reserva: 'Atend. Parcial',
  bloqueado_consignacao: 'Bloq. Consignação',
  sem_estoque: 'Sem Estoque',
  esgotado: 'Esgotado',
  fora_catalogo: 'Fora de Catálogo',
  item_nao_comercializado: 'Não Comercializado',
  sem_cadastro_erp: 'Sem Cadastro no ERP',
  item_rejeitado: 'Rejeitado / Cortado',
};

const SITUATION_SHORT_LABELS: Record<string, { label: string; style: string }> = {
  reservado_total: {
    label: '✓ Disp',
    style:
      'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300 border-emerald-200/80 dark:border-emerald-800/50',
  },
  atendimento_parcial_sem_reserva: {
    label: '⚠ Parcial',
    style:
      'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300 border-amber-200/80 dark:border-amber-800/50',
  },
  bloqueado_consignacao: {
    label: '🔒 Consig',
    style:
      'bg-amber-100 text-amber-900 dark:bg-amber-950/60 dark:text-amber-300 border-amber-300 dark:border-amber-700',
  },
  sem_estoque: {
    label: '✗ Falta',
    style:
      'bg-rose-50 text-rose-700 dark:bg-rose-950/40 dark:text-rose-300 border-rose-200/80 dark:border-rose-800/50',
  },
  esgotado: {
    label: '✗ Esgot.',
    style:
      'bg-rose-50 text-rose-700 dark:bg-rose-950/40 dark:text-rose-300 border-rose-200/80 dark:border-rose-800/50',
  },
  fora_catalogo: {
    label: '⊘ Catál.',
    style:
      'bg-orange-50 text-orange-700 dark:bg-orange-950/40 dark:text-orange-300 border-orange-200 dark:border-orange-800',
  },
  item_nao_comercializado: {
    label: '⊘ N/Com.',
    style:
      'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400 border-slate-200 dark:border-slate-700',
  },
  sem_cadastro_erp: {
    label: '? S/ERP',
    style:
      'bg-purple-50 text-purple-700 dark:bg-purple-950/40 dark:text-purple-300 border-purple-200 dark:border-purple-800',
  },
  item_rejeitado: {
    label: '✗ Cortado',
    style:
      'bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300 border-rose-300 dark:border-rose-700',
  },
};

const HORUS_STATUS_LABELS: Record<string, { label: string; desc: string; style: string }> = {
  NOV: {
    label: 'NOV',
    desc: 'Pedido recém-recebido no Hórus ERP',
    style: 'bg-amber-100 text-amber-800 border-amber-300 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-700',
  },
  LFT: {
    label: 'LFT - Liberado Faturamento',
    desc: 'Conferido fisicamente e liberado para faturar',
    style: 'bg-emerald-100 text-emerald-800 border-emerald-300 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-700',
  },
  FAT: {
    label: 'FAT - Faturado',
    desc: 'Conferido e nota fiscal gerada',
    style: 'bg-emerald-100 text-emerald-800 border-emerald-300 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-700',
  },
  DIG: {
    label: 'DIG - Em Digitação',
    desc: 'Pedido aguardando liberação para separação',
    style: 'bg-amber-100 text-amber-800 border-amber-300 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-700',
  },
  LIB: {
    label: 'LIB - Liberado Comercial',
    desc: 'Aprovado pelo comercial, aguardando separação',
    style: 'bg-blue-100 text-blue-800 border-blue-300 dark:bg-blue-950/40 dark:text-blue-300 dark:border-blue-700',
  },
  LEX: {
    label: 'LEX - Em Separação / Expedição',
    desc: 'Em processo de conferência física no depósito',
    style: 'bg-indigo-100 text-indigo-800 border-indigo-300 dark:bg-indigo-950/40 dark:text-indigo-300 dark:border-indigo-700',
  },
  CAN: {
    label: 'CAN - Cancelado',
    desc: 'Pedido cancelado no ERP',
    style: 'bg-rose-100 text-rose-800 border-rose-300 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-700',
  },
};

const CUT_SITUATIONS = [
  'esgotado',
  'fora_catalogo',
  'item_nao_comercializado',
  'item_rejeitado',
  'sem_estoque',
  'sem_cadastro_erp',
  'bloqueado_consignacao',
];

const DEFAULT_COLUMN_WIDTHS: Record<string, number> = {
  rowNum: 36,
  situation: 86,
  isbn: 118,
  title: 270,
  author: 145,
  coverPrice: 82,
  discountPercent: 68,
  netPrice: 82,
  requestedQty: 64,
  approvedQty: 72,
  subtotal: 92,
  consignedQty: 68,
  horusStock: 72,
  cliVdPeriod: 68,
  cliAcPeriod: 68,
  cliTotPeriod: 72,
  genVd365: 66,
  genAc365: 66,
  genTot365: 72,
  action: 148,
};

type DeskTab = 'pedido' | 'reposicao' | 'novidades' | 'originais' | 'logs';
type SortKey =
  | 'situation'
  | 'isbn'
  | 'title'
  | 'author'
  | 'coverPrice'
  | 'discountPercent'
  | 'netPrice'
  | 'requestedQty'
  | 'approvedQty'
  | 'subtotal'
  | 'consignedQty'
  | 'horusStock'
  | 'cliVdPeriod'
  | 'cliAcPeriod'
  | 'cliTotPeriod'
  | 'genVd365'
  | 'genAc365'
  | 'genTot365';

const getB2BDeskStorageKey = () => {
  if (typeof window === 'undefined') return 'cronuz_b2b_order_desk_config';
  try {
    const user = getUser();
    const userId = user?.id || user?.email || 'user';
    const companyId = user?.company_id || 'default';
    return `cronuz_b2b_order_desk_config_${companyId}_${userId}`;
  } catch {
    return 'cronuz_b2b_order_desk_config';
  }
};

export default function B2BOrderDeskPage({ params: paramsPromise }: { params: Promise<{ id: string }> }) {
  const params = use(paramsPromise);
  const router = useRouter();

  // Suporta tanto /orders/intake/new quanto /orders/intake/123 na mesma tela estilo DBM Order
  const [currentOrderId, setCurrentOrderId] = useState<number | null>(() => {
    if (!params.id || params.id === 'new') return null;
    const parsed = parseInt(params.id, 10);
    return isNaN(parsed) ? null : parsed;
  });

  const [orderData, setOrderData] = useState<any>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(params.id && params.id !== 'new'));

  // ── 1. Estado do Cliente & Cabeçalho (Estilo DBM Order) ────────────────────
  const [selectedCustomerId, setSelectedCustomerId] = useState<string | number>('');
  const [selectedCustomer, setSelectedCustomer] = useState<any | null>(null);
  const [typeOrder, setTypeOrder] = useState<'V' | 'C'>('V');
  const [editableRef, setEditableRef] = useState<string>('');
  const [editableNotes, setEditableNotes] = useState<string>('');
  const [showHistoryCards, setShowHistoryCards] = useState<boolean>(true);

  // ── 2. Gaveta Retrátil de Importação Inteligente (Excel, PDF, E-mail/Texto) ─
  const [isIntakeDrawerOpen, setIsIntakeDrawerOpen] = useState<boolean>(params.id === 'new');
  const [intakeSource, setIntakeSource] = useState<'text' | 'excel' | 'pdf'>('text');
  const [rawText, setRawText] = useState<string>('');
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);

  // ── 3. Abas Comerciais & Grade Estilo Excel / DBM ──────────────────────────
  const [activeTab, setActiveTab] = useState<DeskTab>('pedido');
  const [analysedItems, setAnalysedItems] = useState<any[]>([]);
  const [summary, setSummary] = useState<Record<string, number>>({});
  const [lastAnalysedAt, setLastAnalysedAt] = useState<string | null>(null);
  const [selectedRowId, setSelectedRowId] = useState<number | string>('');

  // Preferências visuais da grade estilo DBM Order
  const [showIsbnInGrid, setShowIsbnInGrid] = useState<boolean>(true);
  const [showCoverPriceInGrid, setShowCoverPriceInGrid] = useState<boolean>(true);
  const [showDiscountInGrid, setShowDiscountInGrid] = useState<boolean>(true);
  const [showSalesInGrid, setShowSalesInGrid] = useState<boolean>(true);
  const [clientSalesDays, setClientSalesDays] = useState<number>(90);
  const [showQuickDiscountInput, setShowQuickDiscountInput] = useState<boolean>(true);
  const [isGridMaximized, setIsGridMaximized] = useState<boolean>(false);
  const [columnWidths, setColumnWidths] = useState<Record<string, number>>(DEFAULT_COLUMN_WIDTHS);
  const resizingColRef = useRef<{ key: string; startX: number; startWidth: number } | null>(null);

  // Filtros e ordenação da grade
  const [gridSearch, setGridSearch] = useState<string>('');
  const [situationFilter, setSituationFilter] = useState<'ALL' | 'DISPONIVEL' | 'PARCIAL' | 'CONSIG_BLOCK' | 'FALTA'>('ALL');
  const [sortConfig, setSortConfig] = useState<{ key: SortKey; direction: 'asc' | 'desc' } | null>(null);

  // ── 4. Barra de Digitação Rápida por Teclado (Aba Pedidos) ─────────────────
  const [manualQuery, setManualQuery] = useState<string>('');
  const [manualSuggestions, setManualSuggestions] = useState<any[]>([]);
  const [isSearchingManual, setIsSearchingManual] = useState<boolean>(false);
  const [showManualDropdown, setShowManualDropdown] = useState<boolean>(false);
  const [selectedSuggestionIdx, setSelectedSuggestionIdx] = useState<number>(0);
  const [selectedManualProduct, setSelectedManualProduct] = useState<any | null>(null);
  const [manualQty, setManualQty] = useState<number>(1);
  const [manualDiscount, setManualDiscount] = useState<number>(0);
  const manualSearchInputRef = useRef<HTMLInputElement | null>(null);
  const manualQtyInputRef = useRef<HTMLInputElement | null>(null);
  const manualDiscInputRef = useRef<HTMLInputElement | null>(null);
  const manualDropdownWrapperRef = useRef<HTMLDivElement | null>(null);

  // Edição inline de quantidade aprovada e desconto % na grade
  const [inlineDrafts, setInlineDrafts] = useState<Record<number, { qty?: number; discount?: number }>>({});

  // ── 5. Sugestões Comerciais (Reposição & Novidades) ────────────────────────
  const [suggestions, setSuggestions] = useState<any[]>([]);
  const [loadingSuggestions, setLoadingSuggestions] = useState<boolean>(false);
  const [suggestionQtyMap, setSuggestionQtyMap] = useState<Record<string, number>>({});
  const [addingSuggestionIsbn, setAddingSuggestionIsbn] = useState<string | null>(null);

  // ── 6. Modais (Observações, Limite/Consignação, Políticas Comerciais, Guia, Cancelar) ─
  const [showNotesModal, setShowNotesModal] = useState<boolean>(false);
  const [savingNotes, setSavingNotes] = useState<boolean>(false);
  const [showFinancialModal, setShowFinancialModal] = useState<boolean>(false);
  const [showPoliciesModal, setShowPoliciesModal] = useState<boolean>(false);
  const [isRulesGuideOpen, setIsRulesGuideOpen] = useState<boolean>(false);
  const [policies, setPolicies] = useState<any>(null);
  const [savingPolicies, setSavingPolicies] = useState<boolean>(false);
  const [showCancelModal, setShowCancelModal] = useState<boolean>(false);
  const [cancelReason, setCancelReason] = useState<string>('');
  const [isCancelling, setIsCancelling] = useState<boolean>(false);
  const [showClearItemsModal, setShowClearItemsModal] = useState<boolean>(false);
  const [isClearingItems, setIsClearingItems] = useState<boolean>(false);
  const [pendingImportChoice, setPendingImportChoice] = useState<{
    items: Array<{ ean: string; quantity: number; discount?: number }>;
    channelLabel: string;
    incomingTitles: number;
    incomingUnits: number;
    overlappingTitles: number;
    newTitles: number;
  } | null>(null);

  // Modal de Retorno Claro da API do Hórus (Sucesso ou Recusa)
  const [horusSendFeedback, setHorusSendFeedback] = useState<{
    open: boolean;
    success: boolean;
    reason?: string;
    title: string;
    horusId?: string | null;
    apiMessage: string;
    altStatusMessage?: string;
    hint?: string;
    rawDetail?: string;
    itemsSent?: number;
    itemsSkippedPolicy?: number;
    itemsRejectedHorus?: Array<{ isbn: string; title?: string; qty: number; horus_message: string }>;
  } | null>(null);

  // ── 7. Loadings Operacionais ───────────────────────────────────────────────
  const [isAnalysing, setIsAnalysing] = useState<boolean>(false);
  const [isAnalysingPost, setIsAnalysingPost] = useState<boolean>(false);
  const [isSendingHorus, setIsSendingHorus] = useState<boolean>(false);
  const [isRefreshingStatus, setIsRefreshingStatus] = useState<boolean>(false);
  const [isSyncingGuid, setIsSyncingGuid] = useState<boolean>(false);
  const [editableStatus, setEditableStatus] = useState<string>('RECEBIDO');
  const [isUpdatingStatus, setIsUpdatingStatus] = useState<boolean>(false);
  const [updatingItem, setUpdatingItem] = useState<number | null>(null);

  // Carrega preferências salvas de largura de coluna e visibilidade
  useEffect(() => {
    if (typeof window === 'undefined') return;
    try {
      const raw = localStorage.getItem(getB2BDeskStorageKey());
      if (raw) {
        const parsed = JSON.parse(raw);
        if (typeof parsed.showIsbnInGrid === 'boolean') setShowIsbnInGrid(parsed.showIsbnInGrid);
        if (typeof parsed.showCoverPriceInGrid === 'boolean') setShowCoverPriceInGrid(parsed.showCoverPriceInGrid);
        if (typeof parsed.showDiscountInGrid === 'boolean') setShowDiscountInGrid(parsed.showDiscountInGrid);
        if (typeof parsed.showSalesInGrid === 'boolean') setShowSalesInGrid(parsed.showSalesInGrid);
        if (typeof parsed.clientSalesDays === 'number' && parsed.clientSalesDays >= 1) {
          setClientSalesDays(Math.min(365, parsed.clientSalesDays));
        }
        if (typeof parsed.showQuickDiscountInput === 'boolean') setShowQuickDiscountInput(parsed.showQuickDiscountInput);
        if (parsed.columnWidths && typeof parsed.columnWidths === 'object') {
          setColumnWidths({ ...DEFAULT_COLUMN_WIDTHS, ...parsed.columnWidths });
        }
      }
    } catch {
      /* ignore */
    }
  }, []);

  const saveDeskConfig = useCallback(
    (partial: Partial<{
      showIsbnInGrid: boolean;
      showCoverPriceInGrid: boolean;
      showDiscountInGrid: boolean;
      showSalesInGrid: boolean;
      clientSalesDays: number;
      showQuickDiscountInput: boolean;
      columnWidths: Record<string, number>;
    }>) => {
      if (typeof window === 'undefined') return;
      try {
        const key = getB2BDeskStorageKey();
        const existing = JSON.parse(localStorage.getItem(key) || '{}');
        localStorage.setItem(key, JSON.stringify({ ...existing, ...partial }));
      } catch {
        /* ignore */
      }
    },
    []
  );

  // Redimensionamento de colunas estilo Excel/DBM
  useEffect(() => {
    const onMouseMove = (e: MouseEvent) => {
      if (!resizingColRef.current) return;
      const { key, startX, startWidth } = resizingColRef.current;
      const delta = e.clientX - startX;
      const nextWidth = Math.max(36, startWidth + delta);
      setColumnWidths((prev) => {
        const updated = { ...prev, [key]: nextWidth };
        saveDeskConfig({ columnWidths: updated });
        return updated;
      });
    };
    const onMouseUp = () => {
      resizingColRef.current = null;
    };
    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
    return () => {
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
    };
  }, [saveDeskConfig]);

  const handleStartColumnResize = (e: React.MouseEvent, key: string) => {
    e.preventDefault();
    e.stopPropagation();
    resizingColRef.current = {
      key,
      startX: e.clientX,
      startWidth: columnWidths[key] || DEFAULT_COLUMN_WIDTHS[key] || 80,
    };
  };

  const handleResetColumnWidths = () => {
    setColumnWidths(DEFAULT_COLUMN_WIDTHS);
    saveDeskConfig({ columnWidths: DEFAULT_COLUMN_WIDTHS });
    toast.success('Larguras originais das colunas restauradas.');
  };

  const handleToggleColumnVisibility = (col: 'isbn' | 'cover' | 'discount' | 'sales') => {
    if (col === 'isbn') {
      const next = !showIsbnInGrid;
      setShowIsbnInGrid(next);
      saveDeskConfig({ showIsbnInGrid: next });
    } else if (col === 'cover') {
      const next = !showCoverPriceInGrid;
      setShowCoverPriceInGrid(next);
      saveDeskConfig({ showCoverPriceInGrid: next });
    } else if (col === 'discount') {
      const next = !showDiscountInGrid;
      setShowDiscountInGrid(next);
      saveDeskConfig({ showDiscountInGrid: next });
    } else if (col === 'sales') {
      const next = !showSalesInGrid;
      setShowSalesInGrid(next);
      saveDeskConfig({ showSalesInGrid: next });
    }
  };

  const buildSummary = (items: any[]) => {
    const s: Record<string, number> = {};
    items.forEach((it) => {
      const sit = it.partner_situation || 'sem_estoque';
      s[sit] = (s[sit] || 0) + 1;
    });
    setSummary(s);
  };

  const fetchOrderDetails = useCallback(
    async (targetOrderId?: number | null, isSilent = false, overrideDays?: number) => {
      const oid = targetOrderId ?? currentOrderId;
      if (!oid) {
        setLoading(false);
        return;
      }
      if (!isSilent) setLoading(true);
      try {
        const token = getToken();
        const daysParam = Math.max(1, Math.min(365, Number(overrideDays ?? clientSalesDays) || 90));
        const res = await fetch(`${API}/orders/intake/orders/${oid}?sales_days=${daysParam}`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok) throw new Error('Falha ao carregar detalhes do pedido na Mesa.');
        const data = await res.json();
        setOrderData(data);
        const ordInt = data.order_internal || data._internal || {};
        setEditableNotes(ordInt.notes || '');
        setEditableRef(ordInt.customer_order_ref || '');
        setTypeOrder((ordInt.type_order || 'V').toUpperCase() === 'C' ? 'C' : 'V');
        setEditableStatus((ordInt.status || 'RECEBIDO').toUpperCase());
        if (data.customer?.id) {
          setSelectedCustomerId(data.customer.id);
        }
        if (data.policies) setPolicies(data.policies);

        // Unifica itens analisados ou originais (caso ainda não tenha rodado análise Hórus)
        const rawAnalysed = Array.isArray(ordInt.analysed_items) ? ordInt.analysed_items : [];
        const rawOriginals = Array.isArray(ordInt.original_items) ? ordInt.original_items : [];
        const sourceList = rawAnalysed.length > 0 ? rawAnalysed : rawOriginals;

        if (sourceList.length > 0) {
          const mappedItems = sourceList.map((it: any) => {
            const sm = it.sales_metrics || {
              cli_vd_period: 0,
              cli_ac_period: 0,
              cli_tot_period: 0,
              cli_vd_365: 0,
              cli_ac_365: 0,
              cli_tot_365: 0,
              gen_vd_365: 0,
              gen_ac_365: 0,
              gen_tot_365: 0,
            };
            const isAnalysedShape = 'ean_isbn' in it || 'qty_requested' in it || 'available_qty' in it;
            if (isAnalysedShape) {
              return {
                item_id: it.id,
                isbn: it.ean_isbn || it.isbn13 || '',
                horus_code: it.sku || '',
                title: it.name || '',
                author: it.author || '',
                publisher: it.brand || '',
                requested_qty: Number(it.quantity_requested ?? it.qty_requested ?? 0),
                approved_qty: Number(it.quantity ?? it.quantity_requested ?? 0),
                horus_stock: Number(it.available_qty || 0),
                consigned_stock: Number(it.consigned_balance || 0),
                price_gross: Number(it.price_gross || 0),
                price_net: Number(it.unit_price || 0),
                discount_percent: Number(it.partner_discount || 0),
                discount_allowed: Number(it.discount_allowed || 0),
                partner_situation: it.partner_situation || 'reservado_total',
                manual_override: Boolean(it.sit_manual_change),
                notes: it.situation_detail || '',
                analysed_at: it.analysed_at || null,
                sales_metrics: sm,
              };
            }
            return {
              item_id: it.id,
              isbn: it.isbn13 || it.isbn || '',
              horus_code: '',
              title: it.titulo || '',
              author: '',
              publisher: it.editora || '',
              requested_qty: Number(it.quantidade || 0),
              approved_qty: Number(it.quantidadeAprovada ?? it.quantidade ?? 0),
              horus_stock: 0,
              consigned_stock: 0,
              price_gross: Number(it.precoCapa || 0),
              price_net: Number(it.precoLiquido || 0),
              discount_percent: Number(it.descontoProposto || 0),
              discount_allowed: Number(it.descontoAutorizado || 0),
              partner_situation: it.situacaoAnalise || 'reservado_total',
              manual_override: false,
              notes: it.detalheAnalise || 'Aguardando Análise Hórus',
              analysed_at: null,
              sales_metrics: sm,
            };
          });
          setAnalysedItems(mappedItems);
          buildSummary(mappedItems);
          const latestAnalysed = mappedItems.find((m: any) => m.analysed_at)?.analysed_at;
          if (latestAnalysed) {
            setLastAnalysedAt(new Date(latestAnalysed).toLocaleTimeString('pt-BR'));
          }
        } else {
          setAnalysedItems([]);
          setSummary({});
        }
      } catch (err: any) {
        toast.error(err.message || 'Erro ao carregar pedido.');
      } finally {
        if (!isSilent) setLoading(false);
      }
    },
    [currentOrderId, clientSalesDays]
  );

  const fetchPoliciesOnly = useCallback(async () => {
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/policies`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        setPolicies(await res.json());
      }
    } catch {
      /* ignore */
    }
  }, []);

  const fetchSuggestions = useCallback(
    async (targetOrderId?: number | null) => {
      const oid = targetOrderId ?? currentOrderId;
      if (!oid) return;
      setLoadingSuggestions(true);
      try {
        const token = getToken();
        const res = await fetch(`${API}/orders/intake/orders/${oid}/suggestions`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (res.ok) {
          const data = await res.json();
          setSuggestions(data.suggestions || []);
        }
      } catch {
        /* ignore */
      } finally {
        setLoadingSuggestions(false);
      }
    },
    [currentOrderId]
  );

  useEffect(() => {
    if (currentOrderId) {
      fetchOrderDetails(currentOrderId);
    } else {
      fetchPoliciesOnly();
    }
  }, [currentOrderId, fetchOrderDetails, fetchPoliciesOnly]);

  useEffect(() => {
    if ((activeTab === 'reposicao' || activeTab === 'novidades') && currentOrderId && suggestions.length === 0) {
      fetchSuggestions(currentOrderId);
    }
  }, [activeTab, currentOrderId, suggestions.length, fetchSuggestions]);

  // Autocomplete da Barra de Digitação Rápida por Teclado
  useEffect(() => {
    const q = manualQuery.trim();
    if (!q || q.length < 2 || (selectedManualProduct && q === `${selectedManualProduct.isbn} - ${selectedManualProduct.title}`)) {
      setManualSuggestions([]);
      setShowManualDropdown(false);
      return;
    }

    const timer = setTimeout(async () => {
      setIsSearchingManual(true);
      try {
        const token = getToken();
        const res = await fetch(`${API}/products?search=${encodeURIComponent(q)}&limit=10`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (res.ok) {
          const data = await res.json();
          const list = Array.isArray(data) ? data : data.items || [];
          const mapped = list.map((p: any) => ({
            id: p.id,
            isbn: p.ean_isbn || p.sku || '',
            title: p.name || p.title || 'Sem título',
            publisher: p.brand?.name || p.publisher || '',
            coverPrice: Number(p.base_price || p.promotional_price || 0),
            horusStock: Number(p.stock_quantity || 0),
          }));
          setManualSuggestions(mapped);
          setSelectedSuggestionIdx(0);
          setShowManualDropdown(mapped.length > 0);
        }
      } catch {
        /* ignore */
      } finally {
        setIsSearchingManual(false);
      }
    }, 240);

    return () => clearTimeout(timer);
  }, [manualQuery, selectedManualProduct]);

  // Fecha dropdown manual ao clicar fora
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (manualDropdownWrapperRef.current && !manualDropdownWrapperRef.current.contains(e.target as Node)) {
        setShowManualDropdown(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // Garante criação do Pedido na Mesa caso estejamos em /orders/intake/new
  const ensureOrderCreatedWithItems = async (
    itemsToCreate: Array<{ ean: string; quantity: number; discount?: number }>,
    channelName: string
  ): Promise<number | null> => {
    if (!selectedCustomerId) {
      toast.error('Selecione o cliente na barra superior antes de importar ou incluir itens.');
      return null;
    }
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/orders`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          customer_id: Number(selectedCustomerId),
          type_order: typeOrder,
          customer_order_ref: editableRef.trim() || null,
          notes: editableNotes.trim() || null,
          channel: channelName,
          auto_analyse: true,
          items: itemsToCreate,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Falha ao criar pedido na Mesa.');
      }
      const data = await res.json();
      const newId = Number(data.order_id);
      setCurrentOrderId(newId);
      if (typeof window !== 'undefined') {
        window.history.replaceState({}, '', `/orders/intake/${newId}`);
      }
      await fetchOrderDetails(newId, false);
      return newId;
    } catch (err: any) {
      toast.error(err.message || 'Erro ao criar pedido.');
      return null;
    }
  };

  // Importação pela Gaveta Retrátil (E-mail/Texto, Excel/CSV, PDF)
  const handleSmartImportFromDrawer = async () => {
    if (!selectedCustomerId && !currentOrderId) {
      toast.error('Selecione o cliente na barra superior antes de importar o pedido.');
      return;
    }

    setIsAnalysing(true);
    try {
      const token = getToken();
      let parsedItems: Array<{ ean: string; quantity: number; discount?: number }> = [];
      let channelLabel = 'MANUAL';

      if (intakeSource === 'text') {
        if (!rawText.trim()) {
          toast.error('Cole o conteúdo do e-mail ou lista de ISBNs para analisar.');
          setIsAnalysing(false);
          return;
        }
        channelLabel = 'EMAIL';
        const parseRes = await fetch(`${API}/orders/intake/parse-text`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ raw_text: rawText }),
        });
        if (!parseRes.ok) throw new Error('Falha ao extrair ISBNs do texto.');
        const parseData = await parseRes.json();
        parsedItems = parseData.items || [];
      } else {
        if (!uploadedFile) {
          toast.error('Selecione o arquivo (.xlsx, .csv ou .pdf) antes de importar.');
          setIsAnalysing(false);
          return;
        }
        channelLabel = intakeSource === 'pdf' ? 'PDF' : 'EXCEL';
        const formData = new FormData();
        formData.append('file', uploadedFile);
        const parseRes = await fetch(`${API}/orders/intake/parse-file`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
          body: formData,
        });
        if (!parseRes.ok) {
          const err = await parseRes.json().catch(() => ({}));
          throw new Error(err.detail || 'Falha ao ler arquivo.');
        }
        const parseData = await parseRes.json();
        parsedItems = parseData.items || [];
      }

      if (parsedItems.length === 0) {
        toast.warning('Nenhum ISBN válido (10 ou 13 dígitos) foi identificado.');
        setIsAnalysing(false);
        return;
      }

      // Consolida eventuais ISBNs duplicados dentro da própria nova leitura
      const consolidatedMap = new Map<string, { ean: string; quantity: number; discount?: number }>();
      for (const rawIt of parsedItems) {
        const clean = String(rawIt.ean || '').replace(/[^0-9X]/gi, '').toUpperCase();
        if (!clean) continue;
        const qty = Math.max(1, Number(rawIt.quantity || 1));
        const disc = Number(rawIt.discount || 0);
        const existing = consolidatedMap.get(clean);
        if (existing) {
          existing.quantity += qty;
          if (disc > 0 && !(existing.discount && existing.discount > 0)) {
            existing.discount = disc;
          }
        } else {
          consolidatedMap.set(clean, { ean: clean, quantity: qty, discount: disc });
        }
      }
      const consolidatedItems = Array.from(consolidatedMap.values());

      if (!currentOrderId) {
        const createdId = await ensureOrderCreatedWithItems(consolidatedItems, channelLabel);
        if (createdId) {
          toast.success(`Pedido #${createdId} criado com ${consolidatedItems.length} ISBN(s) e analisado no Hórus!`);
          setIsIntakeDrawerOpen(false);
          setRawText('');
          setUploadedFile(null);
          setActiveTab('pedido');
        }
      } else if (analysedItems.length > 0) {
        // Pedido já possui itens: perguntar se deseja LIMPAR e substituir OU UNIFICAR/SOMAR conciliando ambos
        const existingIsbns = new Set(
          analysedItems
            .map((it) => String(it.isbn || it.ean_isbn || '').replace(/[^0-9X]/gi, '').toUpperCase())
            .filter(Boolean)
        );
        let overlappingTitles = 0;
        let newTitles = 0;
        let incomingUnits = 0;
        for (const it of consolidatedItems) {
          incomingUnits += it.quantity;
          if (existingIsbns.has(it.ean)) {
            overlappingTitles += 1;
          } else {
            newTitles += 1;
          }
        }
        setPendingImportChoice({
          items: consolidatedItems,
          channelLabel,
          incomingTitles: consolidatedItems.length,
          incomingUnits,
          overlappingTitles,
          newTitles,
        });
      } else {
        await executeImportIntoExistingOrder(consolidatedItems, channelLabel, 'merge');
      }
    } catch (err: any) {
      toast.error(err.message || 'Erro ao importar itens.');
    } finally {
      setIsAnalysing(false);
    }
  };

  // Executa a gravação da nova leitura em pedido existente no modo escolhido ('merge' ou 'replace')
  const executeImportIntoExistingOrder = async (
    itemsToImport: Array<{ ean: string; quantity: number; discount?: number }>,
    channelLabel: string,
    mode: 'merge' | 'replace'
  ) => {
    if (!currentOrderId) return;
    setIsAnalysing(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}/items`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          items: itemsToImport,
          auto_analyse: true,
          mode,
          channel: channelLabel,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || 'Erro ao processar itens no pedido.');
      }
      if (data.analysis_warning) {
        toast.warning(`Itens gravados, porém a análise Hórus retornou aviso: ${data.analysis_warning}`);
      } else {
        toast.success(data.message || `${itemsToImport.length} ISBN(s) processados e analisados no Hórus!`);
      }
      setPendingImportChoice(null);
      setIsIntakeDrawerOpen(false);
      setRawText('');
      setUploadedFile(null);
      setInlineDrafts({});
      setActiveTab('pedido');
      await fetchOrderDetails(currentOrderId, true);
    } catch (err: any) {
      toast.error(err.message || 'Erro ao gravar itens no pedido.');
    } finally {
      setIsAnalysing(false);
    }
  };

  // Altera e salva o status do pedido (ex.: reabrir/salvar um pedido cancelado)
  const handleSaveOrderStatus = async () => {
    if (!currentOrderId || isUpdatingStatus) return;
    setIsUpdatingStatus(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}/status`, {
        method: 'PATCH',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          status: editableStatus,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || 'Não foi possível alterar o status do pedido.');
      }
      toast.success(data.message || 'Status do pedido salvo com sucesso!');
      await fetchOrderDetails(currentOrderId, true);
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao salvar novo status do pedido.');
    } finally {
      setIsUpdatingStatus(false);
    }
  };

  // Limpa todos os itens do pedido atual (preservando cabeçalho/cliente) e abre a gaveta para nova leitura
  const handleClearOrderItems = async () => {
    if (!currentOrderId || isClearingItems) return;
    setIsClearingItems(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}/items`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || 'Erro ao limpar itens do pedido.');
      }
      toast.success(data.message || 'Itens do pedido limpos com sucesso! Pronto para nova leitura.');
      setShowClearItemsModal(false);
      setInlineDrafts({});
      setGridSearch('');
      setSituationFilter('ALL');
      setRawText('');
      setUploadedFile(null);
      setIsIntakeDrawerOpen(true);
      await fetchOrderDetails(currentOrderId, true);
    } catch (err: any) {
      toast.error(err.message || 'Falha ao limpar os itens do pedido.');
    } finally {
      setIsClearingItems(false);
    }
  };

  // Inclusão via Barra de Digitação Rápida por Teclado
  const handleSelectManualSuggestion = (sug: any) => {
    setSelectedManualProduct(sug);
    setManualQuery(`${sug.isbn} - ${sug.title}`);
    setShowManualDropdown(false);
    setTimeout(() => {
      manualQtyInputRef.current?.focus();
      manualQtyInputRef.current?.select();
    }, 30);
  };

  const handleAddManualProductToOrder = async () => {
    if (!selectedCustomerId && !currentOrderId) {
      toast.error('Selecione o cliente na barra superior primeiro.');
      return;
    }

    let cleanEan = '';
    if (selectedManualProduct?.isbn) {
      cleanEan = String(selectedManualProduct.isbn).replace(/[^0-9X]/gi, '');
    } else if (showManualDropdown && manualSuggestions[selectedSuggestionIdx]?.isbn) {
      cleanEan = String(manualSuggestions[selectedSuggestionIdx].isbn).replace(/[^0-9X]/gi, '');
    } else {
      const digitsOnly = manualQuery.split('-')[0].replace(/[^0-9X]/gi, '');
      cleanEan = digitsOnly;
    }

    if (cleanEan.length < 10) {
      toast.error('Informe um ISBN válido (10 ou 13 dígitos) ou selecione um produto da lista.');
      return;
    }

    const newItemPayload = [
      {
        ean: cleanEan,
        quantity: Math.max(1, Number(manualQty) || 1),
        discount: Math.min(100, Math.max(0, Number(manualDiscount) || 0)),
      },
    ];

    setIsAnalysing(true);
    try {
      if (!currentOrderId) {
        const createdId = await ensureOrderCreatedWithItems(newItemPayload, 'MANUAL');
        if (createdId) {
          toast.success(`Pedido #${createdId} iniciado e item ${cleanEan} analisado no Hórus!`);
        }
      } else {
        const token = getToken();
        const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}/items`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            items: newItemPayload,
            auto_analyse: true,
          }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || 'Falha ao incluir item.');
        }
        toast.success(`ISBN ${cleanEan} incluído e analisado no Hórus!`);
        await fetchOrderDetails(currentOrderId, true);
      }

      setManualQuery('');
      setSelectedManualProduct(null);
      setManualSuggestions([]);
      setShowManualDropdown(false);
      setManualQty(1);
      setTimeout(() => {
        manualSearchInputRef.current?.focus();
      }, 40);
    } catch (err: any) {
      toast.error(err.message || 'Erro ao incluir item.');
    } finally {
      setIsAnalysing(false);
    }
  };

  // Ações de Análise e Integração Hórus
  const handleAnalyse = async () => {
    if (!currentOrderId) {
      toast.warning('Importe ou digite ao menos um item para analisar no Hórus.');
      return;
    }
    setIsAnalysing(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}/analyse`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Falha na análise com o Hórus.');
      }
      const data = await res.json();
      setSummary(data.summary || {});
      setLastAnalysedAt(new Date().toLocaleTimeString('pt-BR'));
      toast.success('Análise de estoque e políticas comerciais no Hórus concluída!');
      await fetchOrderDetails(currentOrderId, true);
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setIsAnalysing(false);
    }
  };

  const handleSendToHorus = async () => {
    if (!currentOrderId) return;
    setIsSendingHorus(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}/send-horus`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const det = data?.detail;
        if (det && typeof det === 'object') {
          setHorusSendFeedback({
            open: true,
            success: false,
            reason: det.reason,
            title:
              det.reason === 'missing_id_guid'
                ? 'Cliente sem vínculo (ID_GUID) na API B2B do Hórus'
                : 'A API do Hórus ERP recusou o envio do pedido',
            horusId: det.horus_id || null,
            apiMessage: det.message || 'Falha retornada pela API B2B do Hórus ERP.',
            hint: det.hint,
            rawDetail: det.horus_raw_detail,
            itemsSent: det.items_sent ?? 0,
            itemsSkippedPolicy: det.items_skipped_policy ?? 0,
            itemsRejectedHorus: det.items_rejected_horus || [],
          });
        } else {
          setHorusSendFeedback({
            open: true,
            success: false,
            title: 'Não foi possível enviar o pedido ao Hórus ERP',
            apiMessage: typeof det === 'string' ? det : 'Erro inesperado ao comunicar com a API B2B do Hórus.',
          });
        }
        return;
      }

      setHorusSendFeedback({
        open: true,
        success: true,
        title: `Pedido integrado ao Hórus ERP (#${data.horus_pedido_venda})`,
        horusId: data.horus_pedido_venda,
        apiMessage: data.horus_api_message || data.message || `Pedido #${data.horus_pedido_venda} gravado com sucesso.`,
        altStatusMessage: data.alt_status_message || '',
        itemsSent: data.items_sent ?? totals.approvedTitles,
        itemsSkippedPolicy: data.items_skipped_policy ?? totals.cutTitles,
        itemsRejectedHorus: data.items_rejected_horus || [],
      });
      toast.success(`Pedido enviado ao Hórus com sucesso! (#${data.horus_pedido_venda})`);
      await fetchOrderDetails(currentOrderId, true);
    } catch (err: any) {
      setHorusSendFeedback({
        open: true,
        success: false,
        title: 'Falha de comunicação com o servidor / API Hórus',
        apiMessage: err?.message || 'Verifique a conexão e tente novamente.',
      });
    } finally {
      setIsSendingHorus(false);
    }
  };

  const handleSyncCustomerGuid = async (targetCustomerId?: number | string) => {
    const custId = Number(targetCustomerId || activeCustomer?.id || selectedCustomerId);
    if (!custId || isSyncingGuid) return;
    setIsSyncingGuid(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/customers/${custId}/sync-horus-guid`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const msg =
          typeof data?.detail === 'string'
            ? data.detail
            : data?.detail?.message || 'Não foi possível buscar o ID_GUID no Hórus.';
        toast.error(msg);
        return;
      }

      const updated = data?.customer || {};
      setSelectedCustomer((prev: any) => (prev && Number(prev.id) === custId ? { ...prev, ...updated } : prev));
      setOrderData((prev: any) =>
        prev?.customer && Number(prev.customer.id) === custId
          ? {
              ...prev,
              customer: {
                ...prev.customer,
                ...updated,
              },
            }
          : prev
      );
      if (horusSendFeedback?.reason === 'missing_id_guid') {
        setHorusSendFeedback(null);
      }
      toast.success(data?.message || 'ID_GUID do Hórus sincronizado com sucesso!');
      if (currentOrderId) {
        await fetchOrderDetails(currentOrderId, true);
      }
    } catch (err: any) {
      toast.error(err?.message || 'Erro de conexão ao consultar o Hórus.');
    } finally {
      setIsSyncingGuid(false);
    }
  };

  const handleAnalysePostConference = async () => {
    if (!currentOrderId) return;
    setIsAnalysingPost(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}/analyse-post-conference`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Falha ao confrontar pedido com o Hórus.');
      toast.success(data.message || 'Confronto pós-conferência concluído!');
      await fetchOrderDetails(currentOrderId, true);
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setIsAnalysingPost(false);
    }
  };

  const handleRefreshHorusStatus = async () => {
    if (!currentOrderId) return;
    setIsRefreshingStatus(true);
    await fetchOrderDetails(currentOrderId, true);
    setIsRefreshingStatus(false);
  };

  const handleUpdateItemInline = async (
    item: any,
    updates: { partner_situation?: string; approved_qty?: number; discount_percent?: number }
  ) => {
    if (!currentOrderId || !item.item_id) return;
    setUpdatingItem(item.item_id);
    try {
      const token = getToken();
      const bodyPayload: Record<string, any> = {};
      if (updates.partner_situation !== undefined) bodyPayload.situation = updates.partner_situation;
      if (updates.approved_qty !== undefined) bodyPayload.quantity_approved = updates.approved_qty;
      if (updates.discount_percent !== undefined) bodyPayload.partner_discount = updates.discount_percent;

      const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}/items/${item.item_id}/situation`, {
        method: 'PATCH',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(bodyPayload),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Falha ao atualizar item.');
      }
      const data = await res.json();
      const updated = data.item || {};

      setAnalysedItems((prev) => {
        const next = prev.map((it) => {
          if (it.item_id === item.item_id) {
            return {
              ...it,
              partner_situation: updated.partner_situation ?? it.partner_situation,
              approved_qty: updated.quantity ?? it.approved_qty,
              discount_percent: updated.partner_discount ?? it.discount_percent,
              price_net: updated.unit_price ?? it.price_net,
              notes: updated.situation_detail ?? it.notes,
              manual_override: true,
            };
          }
          return it;
        });
        buildSummary(next);
        return next;
      });
      setInlineDrafts((prev) => {
        const next = { ...prev };
        delete next[item.item_id];
        return next;
      });
      fetchOrderDetails(currentOrderId, true);
    } catch (err: any) {
      toast.error(err.message || 'Erro ao atualizar item.');
    } finally {
      setUpdatingItem(null);
    }
  };

  const handleRemoveItem = async (itemId: number) => {
    if (!currentOrderId) return;
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}/items/${itemId}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Não foi possível remover o item.');
      }
      toast.success('Item removido da Mesa.');
      await fetchOrderDetails(currentOrderId, true);
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const handleToggleTypeOrder = async (newType: 'V' | 'C') => {
    setTypeOrder(newType);
    if (!currentOrderId) return;
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}`, {
        method: 'PATCH',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ type_order: newType }),
      });
      if (!res.ok) throw new Error('Falha ao alterar tipo de operação.');
      toast.info(`Operação alterada para ${newType === 'C' ? 'Consignação' : 'Venda Direta'}. Reavaliando políticas...`);
      await handleAnalyse();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const handleSaveOrderHeaderMeta = async () => {
    if (!currentOrderId) {
      setShowNotesModal(false);
      return;
    }
    setSavingNotes(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}`, {
        method: 'PATCH',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          notes: editableNotes,
          customer_order_ref: editableRef,
        }),
      });
      if (!res.ok) throw new Error('Falha ao salvar observações.');
      toast.success('Referência e observações salvas!');
      setShowNotesModal(false);
      await fetchOrderDetails(currentOrderId, true);
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setSavingNotes(false);
    }
  };

  const handleAddSuggestionToOrder = async (sug: any) => {
    const qty = Math.max(1, suggestionQtyMap[sug.isbn] || 1);
    setAddingSuggestionIsbn(sug.isbn);
    try {
      const token = getToken();
      if (!currentOrderId) {
        const createdId = await ensureOrderCreatedWithItems(
          [{ ean: sug.isbn, quantity: qty, discount: 0 }],
          `SUGESTAO_${sug.type}`
        );
        if (createdId) {
          toast.success(`"${sug.title}" adicionado ao novo pedido #${createdId}!`);
          setSuggestions((prev) => prev.filter((s) => s.isbn !== sug.isbn));
        }
      } else {
        const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}/items`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            items: [
              {
                ean: sug.isbn,
                quantity: qty,
                discount: 0,
                source_tag: `SUGESTAO_${sug.type}`,
              },
            ],
            auto_analyse: true,
          }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || 'Falha ao incluir sugestão.');
        }
        toast.success(`"${sug.title}" (${qty} un.) incluído no pedido!`);
        setSuggestions((prev) => prev.filter((s) => s.isbn !== sug.isbn));
        await fetchOrderDetails(currentOrderId, true);
      }
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setAddingSuggestionIsbn(null);
    }
  };

  const handleDeleteOrder = async () => {
    if (!currentOrderId) return;
    if (!confirm(`Deseja excluir definitivamente o Pedido #${currentOrderId} da Mesa de Pedidos?`)) return;
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Não foi possível excluir o pedido.');
      }
      toast.success('Pedido excluído da Mesa.');
      router.push('/orders/intake');
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const handleConfirmCancelOrder = async () => {
    if (!currentOrderId) return;
    setIsCancelling(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/orders/${currentOrderId}/cancel`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ reason: cancelReason.trim() || 'Cancelado manualmente na Mesa de Pedidos' }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Não foi possível cancelar o pedido.');
      }
      toast.success('Pedido cancelado com sucesso.');
      setShowCancelModal(false);
      await fetchOrderDetails(currentOrderId, true);
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setIsCancelling(false);
    }
  };

  const handleSavePolicies = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!policies) return;
    setSavingPolicies(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/orders/intake/policies`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(policies),
      });
      if (!res.ok) throw new Error('Falha ao salvar políticas comerciais.');
      const data = await res.json();
      setPolicies(data.policies);
      setShowPoliciesModal(false);
      toast.success('Políticas salvas!');
      if (currentOrderId && analysedItems.length > 0) {
        await handleAnalyse();
      }
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setSavingPolicies(false);
    }
  };

  const handleNewOrderInDesk = () => {
    setCurrentOrderId(null);
    setOrderData(null);
    setSelectedCustomerId('');
    setSelectedCustomer(null);
    setTypeOrder('V');
    setEditableRef('');
    setEditableNotes('');
    setAnalysedItems([]);
    setSummary({});
    setSuggestions([]);
    setRawText('');
    setUploadedFile(null);
    setIsIntakeDrawerOpen(true);
    setActiveTab('pedido');
    if (typeof window !== 'undefined') {
      window.history.replaceState({}, '', '/orders/intake/new');
    }
    toast.info('Mesa limpa para iniciar um Novo Pedido B2B. Selecione o cliente acima.');
  };

  // Navegação por teclado nas células editáveis da grade (Setas Cima/Baixo/Esquerda/Direita e Enter)
  const handleCellKeyDown = (
    e: React.KeyboardEvent<HTMLInputElement>,
    rowIndex: number,
    field: 'discount' | 'qty',
    totalRows: number
  ) => {
    if (e.key === 'ArrowDown' || e.key === 'Enter') {
      e.preventDefault();
      e.currentTarget.blur();
      const nextIndex = (rowIndex + 1) % totalRows;
      const nextInput = document.getElementById(`b2b-cell-${field}-${nextIndex}`) as HTMLInputElement | null;
      if (nextInput) {
        nextInput.focus();
        nextInput.select();
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      e.currentTarget.blur();
      const prevIndex = (rowIndex - 1 + totalRows) % totalRows;
      const prevInput = document.getElementById(`b2b-cell-${field}-${prevIndex}`) as HTMLInputElement | null;
      if (prevInput) {
        prevInput.focus();
        prevInput.select();
      }
    } else if (e.key === 'ArrowRight' && field === 'discount') {
      const input = e.currentTarget;
      if (input.selectionStart === input.value.length) {
        e.preventDefault();
        const qtyInput = document.getElementById(`b2b-cell-qty-${rowIndex}`) as HTMLInputElement | null;
        if (qtyInput) {
          qtyInput.focus();
          qtyInput.select();
        }
      }
    } else if (e.key === 'ArrowLeft' && field === 'qty') {
      const input = e.currentTarget;
      if (input.selectionStart === 0) {
        e.preventDefault();
        const discInput = document.getElementById(`b2b-cell-discount-${rowIndex}`) as HTMLInputElement | null;
        if (discInput) {
          discInput.focus();
          discInput.select();
        }
      }
    }
  };

  // Ordenação de colunas estilo Excel/DBM
  const handleSortColumn = (key: SortKey) => {
    setSortConfig((prev) => {
      if (prev && prev.key === key) {
        return { key, direction: prev.direction === 'asc' ? 'desc' : 'asc' };
      }
      return { key, direction: 'asc' };
    });
  };

  const renderSortIcon = (key: SortKey) => {
    if (!sortConfig || sortConfig.key !== key) {
      return <ChevronsUpDown className="h-3 w-3 text-slate-400 opacity-50 shrink-0" />;
    }
    return sortConfig.direction === 'asc' ? (
      <ArrowUp className="h-3 w-3 text-indigo-600 dark:text-indigo-400 shrink-0" />
    ) : (
      <ArrowDown className="h-3 w-3 text-indigo-600 dark:text-indigo-400 shrink-0" />
    );
  };

  const filteredAndSortedItems = useMemo(() => {
    const list = analysedItems.filter((item) => {
      if (situationFilter === 'DISPONIVEL' && item.partner_situation !== 'reservado_total') return false;
      if (situationFilter === 'PARCIAL' && item.partner_situation !== 'atendimento_parcial_sem_reserva') return false;
      if (situationFilter === 'CONSIG_BLOCK' && item.partner_situation !== 'bloqueado_consignacao') return false;
      if (
        situationFilter === 'FALTA' &&
        !CUT_SITUATIONS.includes(item.partner_situation)
      ) {
        return false;
      }

      if (gridSearch.trim()) {
        const q = gridSearch.toLowerCase().trim();
        const matchIsbn = (item.isbn || '').toLowerCase().includes(q);
        const matchTitle = (item.title || '').toLowerCase().includes(q);
        const matchAuthor = (item.author || '').toLowerCase().includes(q);
        const matchSku = (item.horus_code || '').toLowerCase().includes(q);
        if (!matchIsbn && !matchTitle && !matchAuthor && !matchSku) return false;
      }
      return true;
    });

    if (!sortConfig) return list;

    return [...list].sort((a, b) => {
      const dir = sortConfig.direction === 'asc' ? 1 : -1;
      switch (sortConfig.key) {
        case 'situation':
          return (a.partner_situation || '').localeCompare(b.partner_situation || '') * dir;
        case 'isbn':
          return (a.isbn || '').localeCompare(b.isbn || '') * dir;
        case 'title':
          return (a.title || '').localeCompare(b.title || '') * dir;
        case 'author':
          return (a.author || '').localeCompare(b.author || '') * dir;
        case 'coverPrice':
          return ((a.price_gross || 0) - (b.price_gross || 0)) * dir;
        case 'discountPercent':
          return ((a.discount_percent || 0) - (b.discount_percent || 0)) * dir;
        case 'netPrice':
          return ((a.price_net || 0) - (b.price_net || 0)) * dir;
        case 'requestedQty':
          return ((a.requested_qty || 0) - (b.requested_qty || 0)) * dir;
        case 'approvedQty':
          return ((a.approved_qty || 0) - (b.approved_qty || 0)) * dir;
        case 'subtotal': {
          const subA = CUT_SITUATIONS.includes(a.partner_situation) ? 0 : (a.price_net || 0) * (a.approved_qty || 0);
          const subB = CUT_SITUATIONS.includes(b.partner_situation) ? 0 : (b.price_net || 0) * (b.approved_qty || 0);
          return (subA - subB) * dir;
        }
        case 'consignedQty':
          return ((a.consigned_stock || 0) - (b.consigned_stock || 0)) * dir;
        case 'horusStock':
          return ((a.horus_stock || 0) - (b.horus_stock || 0)) * dir;
        case 'cliVdPeriod':
          return ((a.sales_metrics?.cli_vd_period || 0) - (b.sales_metrics?.cli_vd_period || 0)) * dir;
        case 'cliAcPeriod':
          return ((a.sales_metrics?.cli_ac_period || 0) - (b.sales_metrics?.cli_ac_period || 0)) * dir;
        case 'cliTotPeriod':
          return ((a.sales_metrics?.cli_tot_period || 0) - (b.sales_metrics?.cli_tot_period || 0)) * dir;
        case 'genVd365':
          return ((a.sales_metrics?.gen_vd_365 || 0) - (b.sales_metrics?.gen_vd_365 || 0)) * dir;
        case 'genAc365':
          return ((a.sales_metrics?.gen_ac_365 || 0) - (b.sales_metrics?.gen_ac_365 || 0)) * dir;
        case 'genTot365':
          return ((a.sales_metrics?.gen_tot_365 || 0) - (b.sales_metrics?.gen_tot_365 || 0)) * dir;
        default:
          return 0;
      }
    });
  }, [analysedItems, situationFilter, gridSearch, sortConfig]);

  // Totais calculados em tempo real
  const totals = useMemo(() => {
    let totalRequested = 0;
    let totalApproved = 0;
    let totalCutUnits = 0;
    let totalGross = 0;
    let totalNet = 0;
    let approvedTitles = 0;
    let cutTitles = 0;

    for (const it of analysedItems) {
      const req = Number(it.requested_qty || 0);
      const isCut = CUT_SITUATIONS.includes(it.partner_situation);
      const app = isCut ? 0 : Number(it.approved_qty ?? req);
      const gross = Number(it.price_gross || 0);
      const net = Number(it.price_net || 0);

      totalRequested += req;
      totalApproved += app;
      totalCutUnits += Math.max(0, req - app);
      totalGross += gross * app;
      totalNet += net * app;
      if (app > 0) approvedTitles += 1;
      else cutTitles += 1;
    }

    const avgDiscount = totalGross > 0 ? ((totalGross - totalNet) / totalGross) * 100 : 0;
    return {
      totalTitles: analysedItems.length,
      approvedTitles,
      cutTitles,
      totalRequested,
      totalApproved,
      totalCutUnits,
      totalGross,
      totalNet,
      avgDiscount,
    };
  }, [analysedItems]);

  // Exportação para Excel
  const handleExportToExcel = () => {
    if (analysedItems.length === 0) {
      toast.warning('Não há itens na grade para exportar.');
      return;
    }
    const custName = orderData?.nomeCliente || selectedCustomer?.corporate_name || selectedCustomer?.name || 'Cliente';
    const dataToExport = filteredAndSortedItems.map((it) => {
      const isCut = CUT_SITUATIONS.includes(it.partner_situation);
      const effQty = isCut ? 0 : (it.approved_qty ?? it.requested_qty);
      return {
        Pedido: currentOrderId || 'Novo',
        Cliente: custName,
        CNPJ: orderData?.cnpj || selectedCustomer?.document || '',
        Operacao: typeOrder === 'C' ? 'CONSIGNACAO' : 'VENDA DIRETA',
        ISBN: it.isbn,
        'Código Hórus': it.horus_code || '',
        Título: it.title || '',
        Autor: it.author || '',
        Editora: it.publisher || '',
        'Qtd. Solicitada (Original)': it.requested_qty,
        'Qtd. Aprovada (Hórus)': effQty,
        'Estoque Hórus': it.horus_stock,
        'Consignado no Cliente': it.consigned_stock || 0,
        [`VD Cli (${clientSalesDays}d)`]: it.sales_metrics?.cli_vd_period || 0,
        [`AC Cli (${clientSalesDays}d)`]: it.sales_metrics?.cli_ac_period || 0,
        [`TOT Cli (${clientSalesDays}d)`]: it.sales_metrics?.cli_tot_period || 0,
        'VD Geral (365d)': it.sales_metrics?.gen_vd_365 || 0,
        'AC Geral (365d)': it.sales_metrics?.gen_ac_365 || 0,
        'TOT Geral (365d)': it.sales_metrics?.gen_tot_365 || 0,
        'Preço Capa (R$)': Number((it.price_gross || 0).toFixed(2)),
        'Desconto (%)': Number((it.discount_percent || 0).toFixed(2)),
        'Preço Líquido (R$)': Number((it.price_net || 0).toFixed(2)),
        'Subtotal Aprovado (R$)': Number(((it.price_net || 0) * effQty).toFixed(2)),
        Situação: SITUATION_LABELS[it.partner_situation] || it.partner_situation,
      };
    });

    const worksheet = XLSX.utils.json_to_sheet(dataToExport);
    const workbook = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(workbook, worksheet, 'B2B_Order_Desk');
    XLSX.writeFile(workbook, `B2B_Order_Desk_Pedido_${currentOrderId || 'Novo'}.xlsx`);
    toast.success('Planilha Excel exportada com sucesso!');
  };

  if (loading) {
    return (
      <div className="p-12 text-center text-slate-400">
        <Loader2 className="w-8 h-8 animate-spin mx-auto mb-3 text-indigo-500" />
        Carregando B2B Order Desk...
      </div>
    );
  }

  const orderInternal = orderData?.order_internal || orderData?._internal || {};
  const isSentToHorus = Boolean(orderInternal.horus_pedido_venda);
  const internalStatus = (orderInternal.status || orderInternal.internal_status || (currentOrderId ? 'RECEBIDO' : 'NOVO')).toUpperCase();
  const isCancelled = internalStatus === 'CANCELADO' || internalStatus === 'CANCELLED';
  const isRecebidoOnly = !currentOrderId || Boolean(orderInternal.can_delete);
  const horusStatusRaw = (orderInternal.horus_status || '').toUpperCase().trim();
  const horusStatusInfo = horusStatusRaw ? HORUS_STATUS_LABELS[horusStatusRaw] : null;
  const fin = orderData?.customer || null;

  // Dados consolidados do cliente ativo (vindo do pedido salvo ou do autocomplete recém-selecionado)
  const activeCustomer = orderData?.customer
    ? {
        id: orderData.customer.id,
        name: orderData.customer.name,
        corporate_name: orderData.customer.name,
        document: orderData.customer.document,
        id_guid: orderData.customer.id_guid || null,
        horus_cod_cli: orderData.customer.horus_cod_cli || '—',
        credit_limit: Number(orderData.customer.credit_limit || 0),
        open_debts: Number(orderData.customer.open_debts || 0),
        available_credit: Number(orderData.customer.available_credit || 0),
        consignment_status: orderData.customer.consignment_status || 'INACTIVE',
        consignment_balance_items: Number(orderData.customer.consignment_balance_items || 0),
        consignment_balance_value: Number(orderData.customer.consignment_balance_value || 0),
      }
    : selectedCustomer;

  const customerHasIdGuid = Boolean(activeCustomer?.id_guid);
  const originalItemsList = Array.isArray(orderInternal.original_items) ? orderInternal.original_items : [];
  const timelineLogs = Array.isArray(orderData?.timeline) ? orderData.timeline : [];

  const reposicaoSuggestions = suggestions.filter(
    (s) => s.category === 'REPOSICAO_CLIENTE' || s.category === 'REPOSICAO_GIRO' || s.type === 'REPOSICAO'
  );
  const novidadesSuggestions = suggestions.filter(
    (s) => s.category === 'NOVIDADE' || s.type === 'NOVIDADE'
  );

  return (
    <div className="min-h-screen bg-slate-100/70 dark:bg-slate-950 p-2 sm:p-4 space-y-2.5 font-sans">
      {/* ═══════════════════════════════════════════════════════════════════ */}
      {/* 1. BARRA DE COMANDO SUPERIOR (ESTILO DBM ORDER — CLIENTE ➔ OPERAÇÃO ➔ REF ➔ IMPORTAR) */}
      {/* ═══════════════════════════════════════════════════════════════════ */}
      <div className="bg-white dark:bg-slate-900 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm flex flex-wrap items-center justify-between gap-2">
        {/* Esquerda: Voltar + Identidade B2B Order Desk + Cliente + Tipo Operação + Ref */}
        <div className="flex flex-wrap sm:flex-nowrap items-center gap-2 flex-1 min-w-[290px]">
          <Link
            href="/orders/intake"
            title="Voltar para a listagem da Mesa de Pedidos B2B"
            className="p-1.5 rounded-lg text-slate-500 hover:text-slate-800 hover:bg-slate-100 dark:hover:bg-slate-800 dark:hover:text-slate-200 transition-colors shrink-0"
          >
            <ArrowLeft className="h-4 w-4" />
          </Link>

          <div className="shrink-0">
            <span className="text-[10px] font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400 block leading-none">
              B2B Order Desk • Order Padrão
            </span>
            <h1 className="text-sm font-black text-slate-900 dark:text-white leading-tight flex items-center gap-1.5 whitespace-nowrap">
              <span>Mesa de Pedidos</span>
              {currentOrderId ? (
                <span className="px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 font-mono text-xs font-bold border border-indigo-200 dark:border-indigo-800">
                  #{currentOrderId}
                </span>
              ) : (
                <span className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300 font-mono text-xs font-bold border border-amber-200 dark:border-amber-800">
                  Novo
                </span>
              )}
              {isSentToHorus && (
                <span className="px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300 font-mono text-xs font-bold border border-emerald-200 dark:border-emerald-800">
                  Hórus #{orderInternal.horus_pedido_venda}
                </span>
              )}
            </h1>
          </div>

          <div className="h-5 w-px bg-slate-200 dark:bg-slate-700 hidden sm:block shrink-0" />

          {/* 1. Seleção de Cliente (Compact Autocomplete se Novo Pedido, ou Badge fixo se já criado) */}
          <div className="w-full sm:w-56 lg:w-64 xl:w-72 min-w-0 shrink">
            {!currentOrderId ? (
              <CustomerAutocomplete
                compact
                enableHorusGuidSync
                value={selectedCustomerId}
                onChange={(id, cust) => {
                  setSelectedCustomerId(id);
                  setSelectedCustomer(cust || null);
                }}
                onCustomerUpdated={(updated) => {
                  if (String(updated.id) === String(selectedCustomerId)) {
                    setSelectedCustomer(updated);
                  }
                }}
                placeholder="🔍 Selecionar cliente (nome ou CNPJ)..."
              />
            ) : (
              <div
                className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-xs truncate"
                title={`${activeCustomer?.name || ''} — CNPJ: ${activeCustomer?.document || ''}`}
              >
                <span className="font-bold text-slate-900 dark:text-white truncate">
                  {activeCustomer?.name || 'Cliente Selecionado'}
                </span>
                {activeCustomer?.document && (
                  <span className="font-mono text-slate-500 text-xs shrink-0">
                    ({activeCustomer.document})
                  </span>
                )}
              </div>
            )}
          </div>

          {/* 2. Seletor Compacto de Tipo de Operação (Venda Direta vs Consignação) */}
          {!isSentToHorus && !isCancelled ? (
            <div className="inline-flex rounded-lg p-0.5 bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 shrink-0">
              <button
                type="button"
                onClick={() => handleToggleTypeOrder('V')}
                className={`px-2.5 py-1 rounded-md text-xs font-bold transition-all cursor-pointer ${
                  typeOrder === 'V'
                    ? 'bg-emerald-600 text-white shadow-xs'
                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                }`}
                title="Venda Direta (Firme)"
              >
                💰 Venda
              </button>
              <button
                type="button"
                onClick={() => handleToggleTypeOrder('C')}
                className={`px-2.5 py-1 rounded-md text-xs font-bold transition-all cursor-pointer ${
                  typeOrder === 'C'
                    ? 'bg-indigo-600 text-white shadow-xs'
                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900'
                }`}
                title="Remessa em Consignação"
              >
                📦 Consig.
              </button>
            </div>
          ) : (
            <span
              className={`px-2.5 py-1 rounded-lg text-xs font-bold border shrink-0 ${
                typeOrder === 'C'
                  ? 'bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-950/50 dark:text-indigo-300 dark:border-indigo-800'
                  : 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800'
              }`}
            >
              {typeOrder === 'C' ? '📦 Consignação' : '💰 Venda Direta'}
            </span>
          )}

          {/* 3. Campo Compacto de Referência / Assunto */}
          <div className="w-full sm:w-40 lg:w-48 min-w-0 shrink">
            <input
              type="text"
              disabled={isSentToHorus || isCancelled}
              value={editableRef}
              onChange={(e) => setEditableRef(e.target.value)}
              onBlur={() => {
                if (currentOrderId) handleSaveOrderHeaderMeta();
              }}
              placeholder="Ref. Cliente / OC..."
              title="Referência do Pedido do Cliente ou Ordem de Compra"
              className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2.5 py-1.5 text-xs text-slate-900 dark:text-white font-medium focus:border-indigo-500 focus:bg-white dark:focus:bg-slate-900 focus:outline-none placeholder:text-slate-400 disabled:opacity-60"
            />
          </div>
        </div>

        {/* Direita: Importar Pedido + Status + Analisar + Enviar Hórus + Políticas + Novo + Ajuda */}
        <div className="flex flex-wrap items-center gap-1.5 shrink-0">
          {!isSentToHorus && !isCancelled && (
            <button
              type="button"
              title="Importar Pedido via Planilha Excel (.xlsx/.csv), PDF ou E-mail/Texto colado"
              onClick={() => setIsIntakeDrawerOpen(!isIntakeDrawerOpen)}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-bold transition-all shadow-xs whitespace-nowrap cursor-pointer ${
                isIntakeDrawerOpen
                  ? 'bg-indigo-600 text-white border-indigo-600 dark:bg-indigo-500'
                  : 'bg-indigo-50 text-indigo-700 border-indigo-200 hover:bg-indigo-100 dark:bg-indigo-950/40 dark:text-indigo-300 dark:border-indigo-800'
              }`}
            >
              <Sparkles className="h-3.5 w-3.5 shrink-0" />
              <span>Importar Pedido</span>
              {isIntakeDrawerOpen ? (
                <ChevronUp className="h-3.5 w-3.5 shrink-0" />
              ) : (
                <ChevronDown className="h-3.5 w-3.5 shrink-0" />
              )}
            </button>
          )}

          {/* Badge de Status na Mesa (ou Seletor + Salvar quando estiver Cancelado) */}
          {currentOrderId && isCancelled ? (
            <div className="inline-flex items-center gap-1.5">
              <select
                value={editableStatus}
                onChange={(e) => setEditableStatus(e.target.value)}
                disabled={isUpdatingStatus}
                title="Selecione um novo status para reabrir e salvar este pedido"
                className={`px-2.5 py-1.5 rounded-lg border text-xs font-bold outline-none cursor-pointer transition-colors ${
                  editableStatus === 'CANCELADO'
                    ? 'bg-rose-50 text-rose-700 border-rose-300 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-800'
                    : editableStatus === 'ANALISADO'
                    ? 'bg-sky-50 text-sky-700 border-sky-300 dark:bg-sky-950/50 dark:text-sky-300 dark:border-sky-800'
                    : editableStatus === 'SENT_TO_HORUS'
                    ? 'bg-emerald-50 text-emerald-700 border-emerald-300 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800'
                    : 'bg-amber-50 text-amber-700 border-amber-300 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800'
                }`}
              >
                <option value="CANCELADO">● Cancelado</option>
                {!orderInternal.horus_pedido_venda ? (
                  <>
                    <option value="RECEBIDO">● Em Digitação (Recebido)</option>
                    <option value="ANALISADO">● Analisado Hórus</option>
                  </>
                ) : (
                  <option value="SENT_TO_HORUS">
                    ● Enviado Hórus (#{orderInternal.horus_pedido_venda})
                  </option>
                )}
              </select>

              <button
                type="button"
                onClick={handleSaveOrderStatus}
                disabled={isUpdatingStatus || editableStatus === 'CANCELADO'}
                title={
                  editableStatus === 'CANCELADO'
                    ? 'Selecione um novo status ao lado para reabrir e salvar o pedido'
                    : 'Salvar alteração de status e reabrir o pedido'
                }
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold shadow-xs transition-colors ${
                  editableStatus === 'CANCELADO'
                    ? 'bg-slate-200 dark:bg-slate-800 text-slate-400 cursor-not-allowed'
                    : 'bg-emerald-600 hover:bg-emerald-500 text-white cursor-pointer'
                } disabled:opacity-60`}
              >
                {isUpdatingStatus ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Save className="h-3.5 w-3.5" />
                )}
                <span>{isUpdatingStatus ? 'Salvando...' : 'Salvar Pedido'}</span>
              </button>
            </div>
          ) : (
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-bold ${
                isSentToHorus
                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800'
                  : internalStatus === 'ANALISADO' || orderInternal.validated_items_erp || orderInternal.last_analysed_at
                  ? 'bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-950/40 dark:text-sky-300 dark:border-sky-800'
                  : 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800'
              }`}
            >
              <span className="h-2 w-2 rounded-full bg-current" />
              <span>
                {isSentToHorus
                  ? horusStatusInfo?.label || 'Enviado Hórus'
                  : internalStatus === 'ANALISADO' || orderInternal.validated_items_erp || orderInternal.last_analysed_at
                  ? 'Analisado Hórus'
                  : 'Em Digitação'}
              </span>
            </span>
          )}

          {/* Botão Analisar / Reavaliar no Hórus */}
          {currentOrderId && !isSentToHorus && !isCancelled && (
            <button
              type="button"
              onClick={handleAnalyse}
              disabled={isAnalysing}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700 text-white text-xs font-bold shadow-xs transition-colors disabled:opacity-50 cursor-pointer"
              title="Consultar saldos no Hórus ERP e aplicar políticas comerciais da Mesa"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isAnalysing ? 'animate-spin' : ''}`} />
              <span>
                {internalStatus === 'ANALISADO' || orderInternal.validated_items_erp || orderInternal.last_analysed_at
                  ? 'Reavaliar Hórus'
                  : 'Analisar Hórus'}
              </span>
            </button>
          )}

          {/* Botão Enviar para o Hórus */}
          {currentOrderId && !isSentToHorus && !isCancelled && analysedItems.length > 0 && (
            <button
              type="button"
              onClick={handleSendToHorus}
              disabled={isSendingHorus || totals.totalApproved <= 0}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold shadow-xs transition-colors disabled:opacity-50 cursor-pointer"
              title="Transmitir apenas os itens aprovados (pertinentes) para o Hórus ERP"
            >
              {isSendingHorus ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
              <span>Enviar p/ Hórus</span>
            </button>
          )}

          {/* Botão Confrontar Pós-Conferência (quando já enviado ao Hórus) */}
          {currentOrderId && isSentToHorus && !isCancelled && (
            <button
              type="button"
              onClick={handleAnalysePostConference}
              disabled={isAnalysingPost}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold shadow-xs transition-colors disabled:opacity-50 cursor-pointer"
              title="Confrontar quantidades atendidas após conferência física no Hórus"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isAnalysingPost ? 'animate-spin' : ''}`} />
              <span>Confrontar Hórus</span>
            </button>
          )}

          {/* Botão Políticas Comerciais & Preferências da Grade */}
          <button
            type="button"
            onClick={() => setShowPoliciesModal(true)}
            title="Configurar Políticas Comerciais do B2B Order Desk e Colunas da Grade"
            className="p-1.5 rounded-lg text-slate-600 dark:text-slate-300 hover:text-slate-900 hover:bg-slate-100 dark:hover:bg-slate-800 border border-slate-200 dark:border-slate-800 transition-colors cursor-pointer"
          >
            <Settings2 className="h-3.5 w-3.5" />
          </button>

          {/* Botão Novo Pedido na Mesa */}
          <button
            type="button"
            onClick={handleNewOrderInDesk}
            title="Limpar a mesa atual e iniciar um Novo Pedido sem sair da tela"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold shadow-xs transition-colors cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" />
            <span>Novo Pedido</span>
          </button>

          {/* Botão Excluir (se ainda não analisado) ou Cancelar */}
          {currentOrderId && isRecebidoOnly && !isCancelled && (
            <button
              type="button"
              onClick={handleDeleteOrder}
              title="Excluir pedido em digitação (ainda não analisado)"
              className="p-1.5 rounded-lg text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/40 border border-rose-200 dark:border-rose-800 transition-colors cursor-pointer"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          )}

          {currentOrderId && !isRecebidoOnly && !isCancelled && (
            <button
              type="button"
              onClick={() => setShowCancelModal(true)}
              title="Cancelar pedido na Mesa"
              className="p-1.5 rounded-lg text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/40 border border-rose-200 dark:border-rose-800 transition-colors cursor-pointer"
            >
              <XCircle className="h-3.5 w-3.5" />
            </button>
          )}

          {/* Guia Rápido (?) */}
          <button
            type="button"
            onClick={() => setIsRulesGuideOpen(true)}
            title="Guia Rápido: Arquitetura & Regras do B2B Order Desk"
            className="p-1.5 rounded-lg text-indigo-600 dark:text-indigo-400 hover:bg-indigo-50 dark:hover:bg-indigo-950/50 border border-indigo-200 dark:border-indigo-800 transition-colors cursor-pointer"
          >
            <HelpCircle className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* ═══════════════════════════════════════════════════════════════════ */}
      {/* 2. DADOS CARREGADOS DO CLIENTE + 4 CARDS RETRÁTEIS (ESTILO DBM ORDER) */}
      {/* ═══════════════════════════════════════════════════════════════════ */}
      {!activeCustomer ? (
        <div className="bg-white dark:bg-slate-900 px-3.5 py-2 rounded-xl border border-dashed border-slate-300 dark:border-slate-700 shadow-2xs flex flex-col sm:flex-row items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <div className="h-7 w-7 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 flex items-center justify-center shrink-0">
              <Search className="h-3.5 w-3.5" />
            </div>
            <div>
              <h2 className="text-xs font-bold text-slate-800 dark:text-slate-100">
                1. Selecione o cliente acima ➔ 2. Escolha Venda ou Consignação e Ref. ➔ 3. Importe o pedido (Excel / PDF / E-mail) ou digite na grade
              </h2>
            </div>
          </div>
          <span className="text-xs font-mono font-semibold px-2.5 py-0.5 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400 shrink-0">
            Aguardando cliente
          </span>
        </div>
      ) : (
        <div className="space-y-1.5">
          {/* Barra de Identificação do Cliente */}
          <div className="bg-white dark:bg-slate-900 px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-800 shadow-xs flex flex-wrap items-center justify-between gap-y-1.5 text-xs">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <div className="flex items-center gap-1.5 font-bold text-slate-900 dark:text-white">
                <span className="text-xs uppercase font-bold text-slate-400">Cliente:</span>
                <span className="truncate max-w-[240px] sm:max-w-xs">
                  {activeCustomer.corporate_name || activeCustomer.name}
                </span>
              </div>

              <div className="flex items-center gap-1 font-mono text-xs text-slate-600 dark:text-slate-400">
                <span className="text-xs uppercase font-bold text-slate-400 font-sans">CNPJ:</span>
                <span>{activeCustomer.document || '—'}</span>
              </div>

              <div className="flex items-center gap-1.5 bg-indigo-50 dark:bg-indigo-950/40 px-2 py-0.5 rounded-lg border border-indigo-200 dark:border-indigo-800">
                <Scale className="h-3 w-3 text-indigo-600 dark:text-indigo-400" />
                <span className="text-xs font-bold uppercase text-indigo-900 dark:text-indigo-300">Crédito Disp.:</span>
                <span className="font-bold text-indigo-950 dark:text-white font-mono">
                  {Number(activeCustomer?.available_credit ?? activeCustomer?.credit_limit ?? 0).toLocaleString('pt-BR', {
                    style: 'currency',
                    currency: 'BRL',
                  })}
                </span>
                <span
                  className={`text-xs font-black px-1.5 rounded ${
                    Number(activeCustomer?.open_debts || 0) > 0
                      ? 'bg-amber-500 text-white'
                      : 'bg-emerald-500 text-white'
                  }`}
                >
                  {Number(activeCustomer?.open_debts || 0) > 0
                    ? `DÉB. R$ ${Number(activeCustomer.open_debts).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}`
                    : '✓ EM DIA'}
                </span>
              </div>

              {/* Indicador Claro de Vínculo ID_GUID na API B2B do Hórus + Botão Dinâmico de Busca */}
              <div className="inline-flex items-center gap-1.5">
                <span
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-lg border text-xs font-bold ${
                    customerHasIdGuid
                      ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800'
                      : 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-800'
                  }`}
                  title={
                    customerHasIdGuid
                      ? `Cliente habilitado para API B2B do Hórus (ID_GUID: ${activeCustomer?.id_guid})`
                      : 'Cliente sem ID_GUID local — clique em Buscar ID_GUID Hórus para habilitar o vínculo B2B'
                  }
                >
                  {customerHasIdGuid ? '✓ Hórus B2B (ID_GUID)' : '⚠ Sem ID_GUID Hórus'}
                </span>

                {!customerHasIdGuid && activeCustomer?.id && (
                  <button
                    type="button"
                    disabled={isSyncingGuid}
                    onClick={() => handleSyncCustomerGuid(activeCustomer.id)}
                    title="Consultar API B2B do Hórus pelo CPF/CNPJ do cliente e gravar o ID_GUID automaticamente"
                    className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-lg text-xs font-bold bg-indigo-600 hover:bg-indigo-500 text-white shadow-2xs transition-colors disabled:opacity-50 cursor-pointer"
                  >
                    {isSyncingGuid ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <RefreshCw className="h-3 w-3" />
                    )}
                    <span>{isSyncingGuid ? 'Buscando...' : 'Buscar ID_GUID Hórus'}</span>
                  </button>
                )}
              </div>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setShowNotesModal(true)}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-xs font-semibold text-slate-700 dark:text-slate-300 bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 border border-slate-300 dark:border-slate-700 transition-colors cursor-pointer"
                title="Ver ou editar observações e referência do pedido"
              >
                <FileText className="h-3 w-3 text-indigo-600 dark:text-indigo-400" />
                <span>Observações</span>
              </button>

              {currentOrderId && (
                <button
                  type="button"
                  disabled={isRefreshingStatus}
                  onClick={handleRefreshHorusStatus}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-xs font-semibold text-indigo-700 dark:text-indigo-300 bg-indigo-50 dark:bg-indigo-950/40 hover:bg-indigo-100 border border-indigo-200 dark:border-indigo-800 transition-colors disabled:opacity-50 cursor-pointer"
                  title="Atualizar dados financeiros e status do Hórus"
                >
                  <RefreshCw className={`h-3 w-3 ${isRefreshingStatus ? 'animate-spin' : ''}`} />
                  <span>Sincronizar Hórus</span>
                </button>
              )}

              <button
                type="button"
                onClick={() => setShowHistoryCards(!showHistoryCards)}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-xs font-bold text-slate-700 dark:text-slate-200 bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 transition-colors border border-slate-300 dark:border-slate-700 shadow-2xs cursor-pointer"
                title={showHistoryCards ? 'Recolher cards para dar espaço total à grade' : 'Expandir cards do cliente'}
              >
                {showHistoryCards ? (
                  <EyeOff className="h-3 w-3 text-slate-500" />
                ) : (
                  <Eye className="h-3 w-3 text-indigo-600 dark:text-indigo-400" />
                )}
                <span>{showHistoryCards ? 'Ocultar Cards' : 'Exibir Cards'}</span>
              </button>
            </div>
          </div>

          {/* 4 Cards Compactos Abaixo do Card do Cliente (Estilo DBM Order) */}
          {showHistoryCards ? (
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-2 animate-in fade-in duration-200">
              {/* Card 1: Crédito & Títulos Vencidos */}
              <div
                onClick={() => fin && setShowFinancialModal(true)}
                className="bg-white dark:bg-slate-900 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-800 shadow-2xs flex flex-col justify-between hover:border-indigo-400 transition-colors cursor-pointer"
              >
                <div className="flex items-center justify-between gap-1.5 mb-1">
                  <span className="text-xs font-bold text-indigo-700 dark:text-indigo-400 flex items-center gap-1.5">
                    <Wallet className="h-3.5 w-3.5" />
                    Limite & Crédito Hórus
                  </span>
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md bg-indigo-50 dark:bg-indigo-950/60 border border-indigo-200 dark:border-indigo-800 font-mono font-bold text-xs text-indigo-950 dark:text-indigo-200">
                    Total:{' '}
                    {Number(activeCustomer?.credit_limit ?? 0).toLocaleString('pt-BR', {
                      style: 'currency',
                      currency: 'BRL',
                    })}
                  </span>
                </div>
                <div className="flex items-baseline justify-between">
                  <span className="text-sm font-black font-mono text-slate-900 dark:text-white">
                    {Number(activeCustomer?.available_credit ?? activeCustomer?.credit_limit ?? 0).toLocaleString('pt-BR', {
                      style: 'currency',
                      currency: 'BRL',
                    })}
                  </span>
                  <span
                    className={`text-xs font-mono font-bold ${
                      Number(activeCustomer?.open_debts || 0) > 0
                        ? 'text-rose-600 dark:text-rose-400'
                        : 'text-emerald-600 dark:text-emerald-400'
                    }`}
                  >
                    {Number(activeCustomer?.open_debts || 0) > 0
                      ? `Em aberto: R$ ${Number(activeCustomer.open_debts).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}`
                      : 'Sem débitos em aberto'}
                  </span>
                </div>
              </div>

              {/* Card 2: Saldo Consignado no Cliente */}
              <div
                onClick={() => fin && setShowFinancialModal(true)}
                className="bg-white dark:bg-slate-900 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-800 shadow-2xs flex flex-col justify-between hover:border-sky-400 transition-colors cursor-pointer"
              >
                <div className="flex items-center justify-between gap-1.5 mb-1">
                  <span className="text-xs font-bold text-sky-700 dark:text-sky-400 flex items-center gap-1.5">
                    <Package className="h-3.5 w-3.5" />
                    Consignado no Cliente
                  </span>
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md bg-sky-50 dark:bg-sky-950/60 border border-sky-200 dark:border-sky-800 font-mono font-bold text-xs text-sky-950 dark:text-sky-200">
                    {Number(activeCustomer?.consignment_balance_items || 0)} un • Teto: {policies?.max_consign_client_units ?? 10}
                  </span>
                </div>
                <div className="flex items-baseline justify-between">
                  <span className="text-sm font-black font-mono text-slate-900 dark:text-white">
                    {Number(activeCustomer?.consignment_balance_value || 0).toLocaleString('pt-BR', {
                      style: 'currency',
                      currency: 'BRL',
                    })}
                  </span>
                  <span className="text-xs text-slate-500 dark:text-slate-400 font-mono">
                    Status: {activeCustomer?.consignment_status === 'ACTIVE' ? 'LIBERADO' : activeCustomer?.consignment_status || '—'}
                  </span>
                </div>
              </div>

              {/* Card 3: Atendimento & Estoque Hórus */}
              <div className="bg-white dark:bg-slate-900 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-800 shadow-2xs flex flex-col justify-between hover:border-emerald-400 transition-colors">
                <div className="flex items-center justify-between gap-1.5 mb-1">
                  <span className="text-xs font-bold text-emerald-700 dark:text-emerald-400 flex items-center gap-1.5">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Atendimento Hórus
                  </span>
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200 dark:border-emerald-800 font-mono font-bold text-xs text-emerald-950 dark:text-emerald-200">
                    {totals.approvedTitles}/{totals.totalTitles} títulos
                  </span>
                </div>
                <div className="flex items-baseline justify-between">
                  <span className="text-sm font-black font-mono text-emerald-700 dark:text-emerald-400">
                    {totals.totalApproved} / {totals.totalRequested} un
                  </span>
                  <span className="text-xs text-rose-500 font-mono font-bold">
                    Cortes: {totals.totalCutUnits} un
                  </span>
                </div>
              </div>

              {/* Card 4: Resumo Financeiro do Pedido */}
              <div className="bg-white dark:bg-slate-900 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-800 shadow-2xs flex flex-col justify-between hover:border-amber-400 transition-colors">
                <div className="flex items-center justify-between gap-1.5 mb-1">
                  <span className="text-xs font-bold text-amber-700 dark:text-amber-400 flex items-center gap-1.5">
                    <DollarSign className="h-3.5 w-3.5" />
                    Total Líquido Aprovado
                  </span>
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md bg-amber-50 dark:bg-amber-950/60 border border-amber-200 dark:border-amber-800 font-mono font-bold text-xs text-amber-950 dark:text-amber-200">
                    Desc. Médio: {totals.avgDiscount.toFixed(1)}%
                  </span>
                </div>
                <div className="flex items-baseline justify-between">
                  <span className="text-sm font-black font-mono text-slate-900 dark:text-white">
                    {totals.totalNet.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })}
                  </span>
                  <span className="text-xs text-slate-500 dark:text-slate-400 font-mono">
                    Capa: {totals.totalGross.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })}
                  </span>
                </div>
              </div>
            </div>
          ) : (
            <div className="bg-white/90 dark:bg-slate-900/90 px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-800 shadow-2xs text-xs flex flex-wrap items-center justify-between gap-2 text-slate-600 dark:text-slate-400 animate-in fade-in duration-150">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="inline-flex items-center gap-1">
                  <span className="font-bold text-indigo-600 dark:text-indigo-400">💳 Limite Disp.:</span>
                  <span className="font-mono font-bold text-slate-900 dark:text-white">
                    {Number(activeCustomer?.available_credit ?? 0).toLocaleString('pt-BR', {
                      style: 'currency',
                      currency: 'BRL',
                    })}
                  </span>
                </span>
                <span className="text-slate-300 dark:text-slate-700 hidden sm:inline">•</span>
                <span className="inline-flex items-center gap-1">
                  <span className="font-bold text-sky-600 dark:text-sky-400">📦 Consignado:</span>
                  <span className="font-mono font-bold text-slate-900 dark:text-white">
                    {Number(activeCustomer?.consignment_balance_value ?? 0).toLocaleString('pt-BR', {
                      style: 'currency',
                      currency: 'BRL',
                    })}
                  </span>
                </span>
                <span className="text-slate-300 dark:text-slate-700 hidden md:inline">•</span>
                <span className="inline-flex items-center gap-1">
                  <span className="font-bold text-emerald-600 dark:text-emerald-400">✓ Atendimento:</span>
                  <span className="font-mono font-bold text-slate-900 dark:text-white">
                    {totals.totalApproved} / {totals.totalRequested} un
                  </span>
                </span>
                <span className="text-slate-300 dark:text-slate-700 hidden lg:inline">•</span>
                <span className="inline-flex items-center gap-1">
                  <span className="font-bold text-amber-600 dark:text-amber-400">💰 Líquido:</span>
                  <span className="font-mono font-bold text-slate-900 dark:text-white">
                    {totals.totalNet.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })}
                  </span>
                </span>
              </div>
              <button
                type="button"
                onClick={() => setShowHistoryCards(true)}
                className="text-xs font-bold text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer"
              >
                Expandir Detalhes
              </button>
            </div>
          )}
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════════════ */}
      {/* 3. GAVETA RETRÁTIL DE IMPORTAÇÃO INTELIGENTE (EXCEL, PDF, TEXTO)     */}
      {/* ═══════════════════════════════════════════════════════════════════ */}
      {isIntakeDrawerOpen && !isSentToHorus && !isCancelled && (
        <div className="bg-white dark:bg-slate-900 p-3 sm:p-4 rounded-xl border border-indigo-200 dark:border-indigo-900 shadow-md animate-in slide-in-from-top-2 duration-150 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-800 pb-2">
            <div className="flex items-center gap-2 text-xs font-bold text-slate-900 dark:text-white">
              <Sparkles className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
              <span>Importar Itens do Pedido (Identificação Automática de ISBN, Quantidade e Desconto %)</span>
            </div>

            {/* Alternador de Origem igual ao DBM Order */}
            <div className="inline-flex rounded-lg p-0.5 bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700">
              <button
                type="button"
                onClick={() => setIntakeSource('text')}
                className={`px-2.5 py-1 rounded-md text-xs font-bold transition-all cursor-pointer ${
                  intakeSource === 'text'
                    ? 'bg-white dark:bg-slate-900 text-indigo-600 shadow-xs'
                    : 'text-slate-500 hover:text-slate-800'
                }`}
              >
                ✉️ E-mail / Texto
              </button>
              <button
                type="button"
                onClick={() => {
                  setIntakeSource('excel');
                  if (uploadedFile && uploadedFile.name.toLowerCase().endsWith('.pdf')) {
                    setUploadedFile(null);
                  }
                }}
                className={`px-2.5 py-1 rounded-md text-xs font-bold transition-all cursor-pointer ${
                  intakeSource === 'excel'
                    ? 'bg-white dark:bg-slate-900 text-emerald-600 shadow-xs'
                    : 'text-slate-500 hover:text-slate-800'
                }`}
              >
                📊 Planilha (.xlsx / .xls / .csv)
              </button>
              <button
                type="button"
                onClick={() => {
                  setIntakeSource('pdf');
                  if (uploadedFile && !uploadedFile.name.toLowerCase().endsWith('.pdf')) {
                    setUploadedFile(null);
                  }
                }}
                className={`px-2.5 py-1 rounded-md text-xs font-bold transition-all cursor-pointer ${
                  intakeSource === 'pdf'
                    ? 'bg-white dark:bg-slate-900 text-rose-600 shadow-xs'
                    : 'text-slate-500 hover:text-slate-800'
                }`}
              >
                📄 PDF
              </button>
            </div>
          </div>

          {intakeSource === 'text' && (
            <textarea
              rows={3}
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              placeholder="Cole aqui o corpo do e-mail, mensagem de WhatsApp ou tabela copiada do Excel com ISBNs e quantidades (ex: 9788535914849 10)..."
              className="w-full rounded-lg border border-slate-200 bg-slate-50 p-2.5 font-mono text-xs text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
            />
          )}

          {intakeSource === 'excel' && (
            <div className="border border-dashed border-emerald-300 dark:border-emerald-800 rounded-lg p-3 text-center bg-emerald-50/20">
              <input
                type="file"
                accept=".xlsx,.xls,.csv,.txt"
                id="b2b-desk-excel-file"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0] || null;
                  if (f && f.size > 10 * 1024 * 1024) {
                    toast.error('O arquivo excede o limite máximo permitido de 10 MB para planilhas.');
                    e.target.value = '';
                    return;
                  }
                  setUploadedFile(f);
                }}
              />
              <label
                htmlFor="b2b-desk-excel-file"
                className="cursor-pointer text-xs text-emerald-700 dark:text-emerald-400 font-bold flex items-center justify-center gap-2"
              >
                <FileSpreadsheet className="h-4 w-4" />
                {uploadedFile
                  ? `${uploadedFile.name} (Clique para trocar)`
                  : 'Clique para selecionar Planilha (.xlsx, .xls ou .csv) — Máx. 10 MB'}
              </label>
            </div>
          )}

          {intakeSource === 'pdf' && (
            <div className="border border-dashed border-rose-300 dark:border-rose-800 rounded-lg p-3 text-center bg-rose-50/20">
              <input
                type="file"
                accept=".pdf"
                id="b2b-desk-pdf-file"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0] || null;
                  if (f && f.size > 10 * 1024 * 1024) {
                    toast.error('O arquivo excede o limite máximo permitido de 10 MB para PDFs.');
                    e.target.value = '';
                    return;
                  }
                  setUploadedFile(f);
                }}
              />
              <label
                htmlFor="b2b-desk-pdf-file"
                className="cursor-pointer text-xs text-rose-700 dark:text-rose-400 font-bold flex items-center justify-center gap-2"
              >
                <FileText className="h-4 w-4" />
                {uploadedFile
                  ? `${uploadedFile.name} (Clique para trocar)`
                  : 'Clique para selecionar Ordem de Compra em PDF — Máx. 10 MB'}
              </label>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <span className="text-xs text-slate-400">
              Os itens importados são analisados automaticamente no Hórus ERP com as Políticas Comerciais ativas e preservam 100% da quantidade original solicitada pelo cliente.
            </span>
            <button
              type="button"
              onClick={handleSmartImportFromDrawer}
              disabled={isAnalysing}
              className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold shadow-xs transition-all disabled:opacity-50 cursor-pointer"
            >
              {isAnalysing ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
              <span>⚡ Analisar e Carregar na Grade</span>
            </button>
          </div>
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════════════ */}
      {/* 4. A GRADE ESTILO EXCEL / DBM NO TOPO (HERO / PROTAGONISTA DA TELA)  */}
      {/* ═══════════════════════════════════════════════════════════════════ */}
      <div
        className={`bg-white dark:bg-slate-900 border transition-all duration-150 overflow-hidden flex flex-col ${
          isGridMaximized
            ? 'fixed inset-2 sm:inset-3 z-50 rounded-xl border-indigo-500 shadow-2xl'
            : 'rounded-xl border-slate-200 dark:border-slate-800 shadow-sm'
        }`}
      >
        {/* Barra 1: Toolbar de Filtros, Situação, Colunas Visíveis, Exportar Excel e Tela Cheia */}
        <div className="px-3 py-2 bg-slate-50/95 dark:bg-slate-900/95 border-b border-slate-200/80 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2.5">
          {/* Esquerda da Toolbar: Busca Rápida + Filtros de Situação */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <input
                type="text"
                value={gridSearch}
                onChange={(e) => setGridSearch(e.target.value)}
                placeholder="Filtrar por ISBN, título, autor..."
                className="w-48 sm:w-60 pl-7 pr-2 py-1 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs text-slate-800 dark:text-slate-200 focus:outline-none focus:ring-1 focus:ring-indigo-500 shadow-2xs"
              />
              <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2 top-1.5" />
            </div>

            <div className="inline-flex rounded-md p-0.5 bg-slate-200/60 dark:bg-slate-800 text-xs font-bold">
              <button
                type="button"
                onClick={() => setSituationFilter('ALL')}
                className={`px-2 py-0.5 rounded cursor-pointer ${
                  situationFilter === 'ALL'
                    ? 'bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-xs'
                    : 'text-slate-500'
                }`}
              >
                Todos ({analysedItems.length})
              </button>
              <button
                type="button"
                onClick={() => setSituationFilter('DISPONIVEL')}
                className={`px-2 py-0.5 rounded cursor-pointer ${
                  situationFilter === 'DISPONIVEL'
                    ? 'bg-emerald-600 text-white shadow-xs'
                    : 'text-slate-500'
                }`}
              >
                Disponíveis ({summary['reservado_total'] || 0})
              </button>
              <button
                type="button"
                onClick={() => setSituationFilter('PARCIAL')}
                className={`px-2 py-0.5 rounded cursor-pointer ${
                  situationFilter === 'PARCIAL'
                    ? 'bg-amber-600 text-white shadow-xs'
                    : 'text-slate-500'
                }`}
              >
                Parciais ({summary['atendimento_parcial_sem_reserva'] || 0})
              </button>
              <button
                type="button"
                onClick={() => setSituationFilter('CONSIG_BLOCK')}
                className={`px-2 py-0.5 rounded cursor-pointer ${
                  situationFilter === 'CONSIG_BLOCK'
                    ? 'bg-amber-700 text-white shadow-xs'
                    : 'text-slate-500'
                }`}
              >
                Bloq. Consig ({summary['bloqueado_consignacao'] || 0})
              </button>
              <button
                type="button"
                onClick={() => setSituationFilter('FALTA')}
                className={`px-2 py-0.5 rounded cursor-pointer ${
                  situationFilter === 'FALTA'
                    ? 'bg-rose-600 text-white shadow-xs'
                    : 'text-slate-500'
                }`}
              >
                Faltas / Cortes ({totals.cutTitles})
              </button>
            </div>
          </div>

          {/* Direita da Toolbar: Janela de Vendas + Toggles de Colunas + Exportar Excel + Tela Cheia */}
          <div className="flex flex-wrap items-center gap-2">
            {/* Parametrização Rápida do Período VD/AC do Cliente */}
            <div
              className="flex items-center gap-1.5 px-2 py-1 bg-white dark:bg-slate-800 rounded-lg border border-slate-200 dark:border-slate-700 text-xs shadow-2xs"
              title="Janela em dias para Venda Direta (VD) e Acerto (AC) deste cliente"
            >
              <Clock className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
              <span className="text-xs font-bold uppercase text-slate-500">Período Cli:</span>
              <input
                type="number"
                min={1}
                max={365}
                value={clientSalesDays}
                onChange={(e) => {
                  const val = Math.max(1, Math.min(365, parseInt(e.target.value, 10) || 1));
                  setClientSalesDays(val);
                  saveDeskConfig({ clientSalesDays: val });
                }}
                onBlur={() => {
                  if (currentOrderId) fetchOrderDetails(currentOrderId, true, clientSalesDays);
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && currentOrderId) {
                    e.currentTarget.blur();
                    fetchOrderDetails(currentOrderId, true, clientSalesDays);
                  }
                }}
                className="w-12 rounded border border-slate-300 dark:border-slate-600 bg-slate-50 dark:bg-slate-900 px-1 py-0.5 text-center text-xs font-bold text-indigo-600 dark:text-indigo-400 font-mono focus:ring-1 focus:ring-indigo-500"
              />
              <span className="text-xs text-slate-400">d</span>
            </div>

            <div className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 shadow-2xs text-xs">
              <Columns3 className="h-3.5 w-3.5 text-slate-400 mr-0.5" />
              <span className="text-xs font-bold uppercase text-slate-400 hidden xl:inline mr-1">Colunas:</span>
              <button
                type="button"
                onClick={() => handleToggleColumnVisibility('isbn')}
                className={`px-1.5 py-0.5 rounded font-semibold transition-all border cursor-pointer ${
                  showIsbnInGrid
                    ? 'bg-slate-800 text-white border-slate-800 dark:bg-indigo-600 dark:border-indigo-500'
                    : 'bg-slate-100 text-slate-400 border-slate-200 dark:bg-slate-900 dark:border-slate-700 line-through'
                }`}
              >
                ISBN
              </button>
              <button
                type="button"
                onClick={() => handleToggleColumnVisibility('cover')}
                className={`px-1.5 py-0.5 rounded font-semibold transition-all border cursor-pointer ${
                  showCoverPriceInGrid
                    ? 'bg-slate-800 text-white border-slate-800 dark:bg-indigo-600 dark:border-indigo-500'
                    : 'bg-slate-100 text-slate-400 border-slate-200 dark:bg-slate-900 dark:border-slate-700 line-through'
                }`}
              >
                Capa
              </button>
              <button
                type="button"
                onClick={() => handleToggleColumnVisibility('discount')}
                className={`px-1.5 py-0.5 rounded font-semibold transition-all border cursor-pointer ${
                  showDiscountInGrid
                    ? 'bg-slate-800 text-white border-slate-800 dark:bg-indigo-600 dark:border-indigo-500'
                    : 'bg-slate-100 text-slate-400 border-slate-200 dark:bg-slate-900 dark:border-slate-700 line-through'
                }`}
              >
                Desconto
              </button>
              <button
                type="button"
                onClick={() => handleToggleColumnVisibility('sales')}
                className={`px-1.5 py-0.5 rounded font-semibold transition-all border cursor-pointer ${
                  showSalesInGrid
                    ? 'bg-slate-800 text-white border-slate-800 dark:bg-indigo-600 dark:border-indigo-500'
                    : 'bg-slate-100 text-slate-400 border-slate-200 dark:bg-slate-900 dark:border-slate-700 line-through'
                }`}
                title="Exibir ou ocultar colunas segregadas de Venda Direta (VD), Acerto (AC) e Soma (TOT)"
              >
                VD / AC
              </button>
            </div>

            <button
              type="button"
              onClick={handleExportToExcel}
              disabled={analysedItems.length === 0}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-white dark:bg-slate-800 hover:bg-emerald-50 text-emerald-700 dark:text-emerald-400 border border-emerald-300 dark:border-emerald-700 text-xs font-bold shadow-2xs transition-colors disabled:opacity-40 cursor-pointer"
              title="Exportar planilha com comparativo Solicitado vs Aprovado"
            >
              <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-600" />
              <span className="hidden sm:inline">Exportar Excel</span>
            </button>

            {currentOrderId && !isSentToHorus && !isCancelled && analysedItems.length > 0 && (
              <button
                type="button"
                onClick={() => setShowClearItemsModal(true)}
                disabled={isClearingItems || isAnalysing}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-white dark:bg-slate-800 hover:bg-rose-50 dark:hover:bg-rose-950/40 text-rose-700 dark:text-rose-400 border border-rose-300 dark:border-rose-800 text-xs font-bold shadow-2xs transition-colors disabled:opacity-40 cursor-pointer"
                title="Limpar todos os itens deste pedido para ler/importar novamente do zero"
              >
                <RotateCcw className="h-3.5 w-3.5 text-rose-600 dark:text-rose-400" />
                <span className="hidden sm:inline">Limpar Pedido</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => setIsGridMaximized(!isGridMaximized)}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-semibold transition-all border shadow-2xs shrink-0 cursor-pointer ${
                isGridMaximized
                  ? 'bg-slate-800 text-white border-slate-800 hover:bg-slate-700'
                  : 'bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 border-slate-300 dark:border-slate-700 hover:bg-slate-50'
              }`}
            >
              {isGridMaximized ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
              <span className="hidden sm:inline">{isGridMaximized ? 'Sair Tela Cheia' : 'Tela Cheia'}</span>
            </button>
          </div>
        </div>

        {/* Barra 2: Abas Comerciais no Estilo DBM Order */}
        <div className="px-3 pt-2 bg-slate-50/80 dark:bg-slate-850/50 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2 overflow-x-auto">
          <div className="flex items-center gap-1 shrink-0">
            {/* 1. Pedidos (Análise B2B / Hórus) */}
            <button
              type="button"
              onClick={() => setActiveTab('pedido')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-t-md border-t-2 border-x transition-all shrink-0 cursor-pointer ${
                activeTab === 'pedido'
                  ? 'bg-white dark:bg-slate-900 border-slate-800 dark:border-indigo-400 text-slate-900 dark:text-white border-b-white dark:border-b-slate-900 -mb-px shadow-2xs'
                  : 'bg-transparent border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 hover:bg-slate-100/60'
              }`}
            >
              <Package className="h-3.5 w-3.5 text-slate-500" />
              <span>Pedidos (Análise Hórus)</span>
              <span className="px-1.5 py-0.2 rounded-full text-xs font-mono font-bold bg-slate-200/70 text-slate-800 dark:bg-slate-800 dark:text-slate-200">
                {analysedItems.length}
              </span>
            </button>

            {/* 2. Reposição (Giro) */}
            <button
              type="button"
              onClick={() => setActiveTab('reposicao')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-t-md border-t-2 border-x transition-all shrink-0 cursor-pointer ${
                activeTab === 'reposicao'
                  ? 'bg-white dark:bg-slate-900 border-slate-800 dark:border-indigo-400 text-slate-900 dark:text-white border-b-white dark:border-b-slate-900 -mb-px shadow-2xs'
                  : 'bg-transparent border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 hover:bg-slate-100/60'
              }`}
            >
              <RotateCcw className="h-3.5 w-3.5 text-emerald-600" />
              <span>Reposição (Giro)</span>
              {reposicaoSuggestions.length > 0 && (
                <span className="px-1.5 py-0.2 rounded-full text-xs font-mono font-bold bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
                  {reposicaoSuggestions.length}
                </span>
              )}
            </button>

            {/* 3. Novidades (Lançamentos Hórus) */}
            <button
              type="button"
              onClick={() => setActiveTab('novidades')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-t-md border-t-2 border-x transition-all shrink-0 cursor-pointer ${
                activeTab === 'novidades'
                  ? 'bg-white dark:bg-slate-900 border-slate-800 dark:border-indigo-400 text-slate-900 dark:text-white border-b-white dark:border-b-slate-900 -mb-px shadow-2xs'
                  : 'bg-transparent border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 hover:bg-slate-100/60'
              }`}
            >
              <Sparkles className="h-3.5 w-3.5 text-amber-500" />
              <span>Novidades</span>
              {novidadesSuggestions.length > 0 && (
                <span className="px-1.5 py-0.2 rounded-full text-xs font-mono font-bold bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
                  {novidadesSuggestions.length}
                </span>
              )}
            </button>

            <div className="h-4 w-px bg-slate-300 dark:bg-slate-700 mx-1 shrink-0" />

            {/* 4. Itens Originais (Solicitado vs Atendido) */}
            <button
              type="button"
              onClick={() => setActiveTab('originais')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-t-md border-t-2 border-x transition-all shrink-0 cursor-pointer ${
                activeTab === 'originais'
                  ? 'bg-white dark:bg-slate-900 border-indigo-600 dark:border-indigo-400 text-indigo-700 dark:text-indigo-300 border-b-white dark:border-b-slate-900 -mb-px shadow-2xs'
                  : 'bg-transparent border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 hover:bg-slate-100/60'
              }`}
            >
              <Layers className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
              <span>Solicitado vs Atendido (Histórico)</span>
              <span className="px-1.5 py-0.2 rounded-full text-xs font-mono font-bold bg-indigo-100 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300">
                {originalItemsList.length}
              </span>
            </button>

            {/* 5. Logs & Auditoria */}
            {timelineLogs.length > 0 && (
              <button
                type="button"
                onClick={() => setActiveTab('logs')}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-t-md border-t-2 border-x transition-all shrink-0 cursor-pointer ${
                  activeTab === 'logs'
                    ? 'bg-white dark:bg-slate-900 border-slate-800 dark:border-indigo-400 text-slate-900 dark:text-white border-b-white dark:border-b-slate-900 -mb-px shadow-2xs'
                    : 'bg-transparent border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 hover:bg-slate-100/60'
                }`}
              >
                <History className="h-3.5 w-3.5 text-slate-500" />
                <span>Logs ({timelineLogs.length})</span>
              </button>
            )}
          </div>

          <div className="hidden lg:flex items-center gap-2 pb-1 text-xs text-slate-400 shrink-0">
            <span title="Arraste a borda direita de qualquer cabeçalho da tabela para ajustar a largura da coluna">
              ↔ Colunas redimensionáveis
            </span>
            <button
              type="button"
              onClick={handleResetColumnWidths}
              className="text-slate-400 hover:text-indigo-600 underline cursor-pointer"
            >
              Restaurar
            </button>
          </div>
        </div>

        {/* ── SUB-BARRA 1: DIGITAÇÃO MANUAL RÁPIDA POR TECLADO (ABA PEDIDOS) ── */}
        {activeTab === 'pedido' && !isSentToHorus && !isCancelled && (
          <div className="px-3 py-2 bg-slate-50/90 dark:bg-slate-850/60 border-b border-slate-200 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2 flex-1 min-w-[280px]">
              <span className="text-xs font-bold text-slate-700 dark:text-slate-200 flex items-center gap-1 shrink-0">
                <Plus className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
                Digitação Rápida:
              </span>

              {/* Campo 1: Busca de Produto (ISBN, Código ou Título) */}
              <div ref={manualDropdownWrapperRef} className="relative flex-1 max-w-md min-w-[220px]">
                <input
                  ref={manualSearchInputRef}
                  type="text"
                  disabled={!activeCustomer}
                  value={manualQuery}
                  onChange={(e) => {
                    setManualQuery(e.target.value);
                    if (
                      selectedManualProduct &&
                      e.target.value !== `${selectedManualProduct.isbn} - ${selectedManualProduct.title}`
                    ) {
                      setSelectedManualProduct(null);
                    }
                  }}
                  onFocus={() => {
                    if (manualSuggestions.length > 0) setShowManualDropdown(true);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'ArrowDown') {
                      e.preventDefault();
                      if (manualSuggestions.length > 0) {
                        setShowManualDropdown(true);
                        setSelectedSuggestionIdx((prev) => (prev + 1) % manualSuggestions.length);
                      }
                    } else if (e.key === 'ArrowUp') {
                      e.preventDefault();
                      if (manualSuggestions.length > 0) {
                        setShowManualDropdown(true);
                        setSelectedSuggestionIdx(
                          (prev) => (prev - 1 + manualSuggestions.length) % manualSuggestions.length
                        );
                      }
                    } else if (e.key === 'Enter') {
                      e.preventDefault();
                      if (showManualDropdown && manualSuggestions[selectedSuggestionIdx]) {
                        handleSelectManualSuggestion(manualSuggestions[selectedSuggestionIdx]);
                      } else {
                        manualQtyInputRef.current?.focus();
                        manualQtyInputRef.current?.select();
                      }
                    } else if (e.key === 'Escape') {
                      setShowManualDropdown(false);
                    }
                  }}
                  placeholder={
                    activeCustomer
                      ? 'Digite ISBN (13 dígitos) ou Título e tecle Enter...'
                      : 'Selecione o cliente na barra superior primeiro...'
                  }
                  className="w-full pl-2.5 pr-7 py-1 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-900 dark:text-white font-mono focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:opacity-50"
                />
                {isSearchingManual && (
                  <RefreshCw className="h-3.5 w-3.5 text-indigo-500 animate-spin absolute right-2 top-1.5" />
                )}

                {showManualDropdown && manualSuggestions.length > 0 && (
                  <div className="absolute left-0 right-0 mt-1 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-xl z-40 max-h-64 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
                    {manualSuggestions.map((sug, sIdx) => (
                      <button
                        key={`${sug.isbn}-${sIdx}`}
                        type="button"
                        onClick={() => handleSelectManualSuggestion(sug)}
                        className={`w-full px-3 py-1.5 text-left text-xs flex items-center justify-between gap-2 transition-colors cursor-pointer ${
                          sIdx === selectedSuggestionIdx
                            ? 'bg-indigo-50 dark:bg-indigo-950/60 text-indigo-950 dark:text-indigo-200 font-semibold'
                            : 'hover:bg-slate-50 dark:hover:bg-slate-800/60 text-slate-700 dark:text-slate-300'
                        }`}
                      >
                        <div className="min-w-0 flex-1">
                          <div className="truncate font-sans font-medium text-slate-900 dark:text-white">
                            {sug.title}
                          </div>
                          <div className="text-xs font-mono text-slate-500 flex items-center gap-2">
                            <span>ISBN: {sug.isbn}</span>
                            {sug.publisher && (
                              <>
                                <span>•</span>
                                <span>{sug.publisher}</span>
                              </>
                            )}
                          </div>
                        </div>
                        <div className="text-right font-mono shrink-0">
                          <span className="text-xs font-bold text-slate-800 dark:text-slate-200 block">
                            {Number(sug.coverPrice || 0).toLocaleString('pt-BR', {
                              style: 'currency',
                              currency: 'BRL',
                            })}
                          </span>
                        </div>
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Campo 2: Quantidade */}
              <div className="flex items-center gap-1">
                <label className="text-xs uppercase font-bold text-slate-500">Qtd:</label>
                <input
                  ref={manualQtyInputRef}
                  type="number"
                  min={1}
                  disabled={!activeCustomer}
                  value={manualQty}
                  onChange={(e) => setManualQty(Math.max(1, parseInt(e.target.value, 10) || 1))}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      if (showQuickDiscountInput && manualDiscInputRef.current) {
                        manualDiscInputRef.current.focus();
                        manualDiscInputRef.current.select();
                      } else {
                        handleAddManualProductToOrder();
                      }
                    }
                  }}
                  className="w-16 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-center text-xs font-mono font-bold text-slate-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:opacity-50"
                />
              </div>

              {/* Campo 3: Desconto % */}
              {showQuickDiscountInput && (
                <div className="flex items-center gap-1">
                  <label className="text-xs uppercase font-bold text-slate-500">Desc%:</label>
                  <input
                    ref={manualDiscInputRef}
                    type="number"
                    min={0}
                    max={100}
                    step={0.5}
                    disabled={!activeCustomer}
                    value={manualDiscount}
                    onChange={(e) => setManualDiscount(Math.min(100, Math.max(0, parseFloat(e.target.value) || 0)))}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        handleAddManualProductToOrder();
                      }
                    }}
                    className="w-16 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-right text-xs font-mono font-bold text-slate-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:opacity-50"
                  />
                </div>
              )}

              <button
                type="button"
                disabled={!activeCustomer || !manualQuery.trim() || isAnalysing}
                onClick={handleAddManualProductToOrder}
                className="inline-flex items-center gap-1 px-3 py-1 rounded-md bg-slate-800 hover:bg-slate-700 dark:bg-indigo-600 dark:hover:bg-indigo-500 text-white text-xs font-semibold transition-colors disabled:opacity-40 cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Incluir (Enter)</span>
              </button>
            </div>

            <span className="text-xs text-slate-400 font-mono hidden xl:inline">
              ⌨️ Digite ISBN/Título ➔ Enter ➔ Qtd ➔ Enter ➔ Incluir
            </span>
          </div>
        )}

        {/* ═════════════════════════════════════════════════════════════════ */}
        {/* ABA 1: GRADE PRINCIPAL DE PEDIDOS (ESTILO EXCEL / DBM ORDER)     */}
        {/* ═════════════════════════════════════════════════════════════════ */}
        {activeTab === 'pedido' && (
          <div
            className={`overflow-x-auto overflow-y-auto transition-all ${
              isGridMaximized
                ? 'flex-1 min-h-0'
                : showHistoryCards
                ? 'max-h-[calc(100vh-330px)] min-h-[420px]'
                : 'max-h-[calc(100vh-240px)] min-h-[520px]'
            }`}
          >
            <table
              className="text-left border-collapse text-xs select-text"
              style={{
                tableLayout: 'fixed',
                width: `${
                  (columnWidths.rowNum || 36) +
                  (columnWidths.situation || 86) +
                  (showIsbnInGrid ? columnWidths.isbn || 118 : 0) +
                  (columnWidths.title || 270) +
                  (columnWidths.author || 145) +
                  (showCoverPriceInGrid ? columnWidths.coverPrice || 82 : 0) +
                  (showDiscountInGrid
                    ? (columnWidths.discountPercent || 68) +
                      (columnWidths.netPrice || 82) +
                      (columnWidths.subtotal || 92)
                    : 0) +
                  (columnWidths.requestedQty || 64) +
                  (columnWidths.approvedQty || 72) +
                  (columnWidths.consignedQty || 68) +
                  (columnWidths.horusStock || 72) +
                  (showSalesInGrid
                    ? (columnWidths.cliVdPeriod || 68) +
                      (columnWidths.cliAcPeriod || 68) +
                      (columnWidths.cliTotPeriod || 72) +
                      (columnWidths.genVd365 || 66) +
                      (columnWidths.genAc365 || 66) +
                      (columnWidths.genTot365 || 72)
                    : 0) +
                  (columnWidths.action || 148)
                }px`,
              }}
            >
              <thead className="sticky top-0 z-20 shadow-xs">
                <tr className="bg-slate-100 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-xs font-extrabold uppercase tracking-tight text-slate-700 dark:text-slate-200">
                  <th
                    style={{ width: columnWidths.rowNum || 36 }}
                    className="py-1.5 px-1 text-center text-slate-400 border-r border-slate-200/70 dark:border-slate-700/60"
                  >
                    #
                  </th>

                  <th
                    style={{ width: columnWidths.situation }}
                    onClick={() => handleSortColumn('situation')}
                    className="group relative py-1.5 px-1.5 cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="truncate">Sit.</span>
                      {renderSortIcon('situation')}
                    </div>
                    <div
                      onMouseDown={(e) => handleStartColumnResize(e, 'situation')}
                      onClick={(e) => e.stopPropagation()}
                      className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                    />
                  </th>

                  {showIsbnInGrid && (
                    <th
                      style={{ width: columnWidths.isbn }}
                      onClick={() => handleSortColumn('isbn')}
                      className="group relative py-1.5 px-1.5 font-mono cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60"
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className="truncate">ISBN</span>
                        {renderSortIcon('isbn')}
                      </div>
                      <div
                        onMouseDown={(e) => handleStartColumnResize(e, 'isbn')}
                        onClick={(e) => e.stopPropagation()}
                        className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                      />
                    </th>
                  )}

                  <th
                    style={{ width: columnWidths.title }}
                    onClick={() => handleSortColumn('title')}
                    className="group relative py-1.5 px-1.5 cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="truncate">Título / Obra</span>
                      {renderSortIcon('title')}
                    </div>
                    <div
                      onMouseDown={(e) => handleStartColumnResize(e, 'title')}
                      onClick={(e) => e.stopPropagation()}
                      className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                    />
                  </th>

                  <th
                    style={{ width: columnWidths.author }}
                    onClick={() => handleSortColumn('author')}
                    className="group relative py-1.5 px-1.5 cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="truncate">Autor / Editora</span>
                      {renderSortIcon('author')}
                    </div>
                    <div
                      onMouseDown={(e) => handleStartColumnResize(e, 'author')}
                      onClick={(e) => e.stopPropagation()}
                      className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                    />
                  </th>

                  {showCoverPriceInGrid && (
                    <th
                      style={{ width: columnWidths.coverPrice }}
                      onClick={() => handleSortColumn('coverPrice')}
                      className="group relative py-1.5 px-1.5 text-right cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60"
                    >
                      <div className="flex items-center justify-end gap-1">
                        <span className="truncate">Capa</span>
                        {renderSortIcon('coverPrice')}
                      </div>
                      <div
                        onMouseDown={(e) => handleStartColumnResize(e, 'coverPrice')}
                        onClick={(e) => e.stopPropagation()}
                        className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                      />
                    </th>
                  )}

                  {showDiscountInGrid && (
                    <th
                      style={{ width: columnWidths.discountPercent }}
                      onClick={() => handleSortColumn('discountPercent')}
                      className="group relative py-1.5 px-1 text-right cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60"
                    >
                      <div className="flex items-center justify-end gap-1">
                        <span className="truncate">Desc%</span>
                        {renderSortIcon('discountPercent')}
                      </div>
                      <div
                        onMouseDown={(e) => handleStartColumnResize(e, 'discountPercent')}
                        onClick={(e) => e.stopPropagation()}
                        className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                      />
                    </th>
                  )}

                  {showDiscountInGrid && (
                    <th
                      style={{ width: columnWidths.netPrice }}
                      onClick={() => handleSortColumn('netPrice')}
                      className="group relative py-1.5 px-1.5 text-right cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60"
                    >
                      <div className="flex items-center justify-end gap-1">
                        <span className="truncate">Líq.</span>
                        {renderSortIcon('netPrice')}
                      </div>
                      <div
                        onMouseDown={(e) => handleStartColumnResize(e, 'netPrice')}
                        onClick={(e) => e.stopPropagation()}
                        className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                      />
                    </th>
                  )}

                  <th
                    style={{ width: columnWidths.requestedQty }}
                    onClick={() => handleSortColumn('requestedQty')}
                    className="group relative py-1.5 px-1 text-center cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60"
                    title="Quantidade originalmente solicitada pelo cliente (preservada para histórico)"
                  >
                    <div className="flex items-center justify-center gap-1">
                      <span className="truncate">Pedida</span>
                      {renderSortIcon('requestedQty')}
                    </div>
                    <div
                      onMouseDown={(e) => handleStartColumnResize(e, 'requestedQty')}
                      onClick={(e) => e.stopPropagation()}
                      className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                    />
                  </th>

                  <th
                    style={{ width: columnWidths.approvedQty }}
                    onClick={() => handleSortColumn('approvedQty')}
                    className="group relative py-1.5 px-1 text-center cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60"
                    title="Quantidade aprovada que será efetivamente enviada ao Hórus ERP"
                  >
                    <div className="flex items-center justify-center gap-1">
                      <span className="truncate">Aprov.</span>
                      {renderSortIcon('approvedQty')}
                    </div>
                    <div
                      onMouseDown={(e) => handleStartColumnResize(e, 'approvedQty')}
                      onClick={(e) => e.stopPropagation()}
                      className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                    />
                  </th>

                  {showDiscountInGrid && (
                    <th
                      style={{ width: columnWidths.subtotal }}
                      onClick={() => handleSortColumn('subtotal')}
                      className="group relative py-1.5 px-1.5 text-right cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60"
                    >
                      <div className="flex items-center justify-end gap-1">
                        <span className="truncate">Subtotal</span>
                        {renderSortIcon('subtotal')}
                      </div>
                      <div
                        onMouseDown={(e) => handleStartColumnResize(e, 'subtotal')}
                        onClick={(e) => e.stopPropagation()}
                        className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                      />
                    </th>
                  )}

                  <th
                    style={{ width: columnWidths.consignedQty }}
                    onClick={() => handleSortColumn('consignedQty')}
                    className="group relative py-1.5 px-1 text-center cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60"
                    title="Saldo atualmente consignado neste cliente no Hórus"
                  >
                    <div className="flex items-center justify-center gap-1">
                      <span className="truncate">Consig</span>
                      {renderSortIcon('consignedQty')}
                    </div>
                    <div
                      onMouseDown={(e) => handleStartColumnResize(e, 'consignedQty')}
                      onClick={(e) => e.stopPropagation()}
                      className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                    />
                  </th>

                  <th
                    style={{ width: columnWidths.horusStock }}
                    onClick={() => handleSortColumn('horusStock')}
                    className="group relative py-1.5 px-1.5 text-right cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60"
                  >
                    <div className="flex items-center justify-end gap-1">
                      <span className="truncate">Estoque</span>
                      {renderSortIcon('horusStock')}
                    </div>
                    <div
                      onMouseDown={(e) => handleStartColumnResize(e, 'horusStock')}
                      onClick={(e) => e.stopPropagation()}
                      className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                    />
                  </th>

                  {/* Bloco Segregado: Venda Direta (VD), Acerto Consignação (AC) e Soma (TOT) */}
                  {showSalesInGrid && (
                    <>
                      <th
                        style={{ width: columnWidths.cliVdPeriod }}
                        onClick={() => handleSortColumn('cliVdPeriod')}
                        className="group relative py-1.5 px-1 text-center cursor-pointer hover:bg-emerald-100/70 dark:hover:bg-emerald-950/40 select-none border-r border-slate-200/70 dark:border-slate-700/60 bg-emerald-50/40 dark:bg-emerald-950/20 text-emerald-800 dark:text-emerald-300"
                        title={`Venda Direta (VD) deste cliente nos últimos ${clientSalesDays} dias`}
                      >
                        <div className="flex items-center justify-center gap-0.5">
                          <span className="truncate">VD({clientSalesDays}d)</span>
                          {renderSortIcon('cliVdPeriod')}
                        </div>
                        <div
                          onMouseDown={(e) => handleStartColumnResize(e, 'cliVdPeriod')}
                          onClick={(e) => e.stopPropagation()}
                          className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                        />
                      </th>

                      <th
                        style={{ width: columnWidths.cliAcPeriod }}
                        onClick={() => handleSortColumn('cliAcPeriod')}
                        className="group relative py-1.5 px-1 text-center cursor-pointer hover:bg-sky-100/70 dark:hover:bg-sky-950/40 select-none border-r border-slate-200/70 dark:border-slate-700/60 bg-sky-50/40 dark:bg-sky-950/20 text-sky-800 dark:text-sky-300"
                        title={`Acerto de Consignação (AC) deste cliente nos últimos ${clientSalesDays} dias`}
                      >
                        <div className="flex items-center justify-center gap-0.5">
                          <span className="truncate">AC({clientSalesDays}d)</span>
                          {renderSortIcon('cliAcPeriod')}
                        </div>
                        <div
                          onMouseDown={(e) => handleStartColumnResize(e, 'cliAcPeriod')}
                          onClick={(e) => e.stopPropagation()}
                          className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                        />
                      </th>

                      <th
                        style={{ width: columnWidths.cliTotPeriod }}
                        onClick={() => handleSortColumn('cliTotPeriod')}
                        className="group relative py-1.5 px-1 text-center cursor-pointer hover:bg-indigo-100/70 dark:hover:bg-indigo-950/40 select-none border-r border-slate-300 dark:border-slate-600 bg-indigo-50/40 dark:bg-indigo-950/20 text-indigo-800 dark:text-indigo-300"
                        title={`Total Cliente (VD + AC) nos últimos ${clientSalesDays} dias`}
                      >
                        <div className="flex items-center justify-center gap-0.5">
                          <span className="truncate">TOT({clientSalesDays}d)</span>
                          {renderSortIcon('cliTotPeriod')}
                        </div>
                        <div
                          onMouseDown={(e) => handleStartColumnResize(e, 'cliTotPeriod')}
                          onClick={(e) => e.stopPropagation()}
                          className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                        />
                      </th>

                      <th
                        style={{ width: columnWidths.genVd365 }}
                        onClick={() => handleSortColumn('genVd365')}
                        className="group relative py-1.5 px-1 text-center cursor-pointer hover:bg-emerald-100/70 dark:hover:bg-emerald-950/40 select-none border-r border-slate-200/70 dark:border-slate-700/60 text-emerald-800 dark:text-emerald-300"
                        title="Venda Direta Geral da Editora/Distribuidora nos últimos 365 dias (12M)"
                      >
                        <div className="flex items-center justify-center gap-0.5">
                          <span className="truncate">VD365</span>
                          {renderSortIcon('genVd365')}
                        </div>
                        <div
                          onMouseDown={(e) => handleStartColumnResize(e, 'genVd365')}
                          onClick={(e) => e.stopPropagation()}
                          className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                        />
                      </th>

                      <th
                        style={{ width: columnWidths.genAc365 }}
                        onClick={() => handleSortColumn('genAc365')}
                        className="group relative py-1.5 px-1 text-center cursor-pointer hover:bg-sky-100/70 dark:hover:bg-sky-950/40 select-none border-r border-slate-200/70 dark:border-slate-700/60 text-sky-800 dark:text-sky-300"
                        title="Acerto de Consignação Geral da Editora/Distribuidora nos últimos 365 dias (12M)"
                      >
                        <div className="flex items-center justify-center gap-0.5">
                          <span className="truncate">AC365</span>
                          {renderSortIcon('genAc365')}
                        </div>
                        <div
                          onMouseDown={(e) => handleStartColumnResize(e, 'genAc365')}
                          onClick={(e) => e.stopPropagation()}
                          className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                        />
                      </th>

                      <th
                        style={{ width: columnWidths.genTot365 }}
                        onClick={() => handleSortColumn('genTot365')}
                        className="group relative py-1.5 px-1 text-center cursor-pointer hover:bg-slate-200/70 dark:hover:bg-slate-700/70 select-none border-r border-slate-200/70 dark:border-slate-700/60 text-slate-900 dark:text-white"
                        title="Soma Geral 365 dias (VD365 + AC365) — Passe o mouse na célula para ver também o 365d deste cliente"
                      >
                        <div className="flex items-center justify-center gap-0.5">
                          <span className="truncate">TOT365</span>
                          {renderSortIcon('genTot365')}
                        </div>
                        <div
                          onMouseDown={(e) => handleStartColumnResize(e, 'genTot365')}
                          onClick={(e) => e.stopPropagation()}
                          className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-indigo-500/60"
                        />
                      </th>
                    </>
                  )}

                  <th style={{ width: columnWidths.action }} className="py-1.5 px-1 text-center">
                    Decisão / Ação
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800 font-mono text-xs font-bold">
                {filteredAndSortedItems.length === 0 ? (
                  <tr>
                    <td colSpan={20} className="py-14 text-center text-slate-400 font-sans text-xs">
                      {!activeCustomer ? (
                        <span>
                          Selecione um <b>Cliente</b> na barra superior e importe uma planilha Excel, cole um e-mail ou use a <b>Digitação Rápida</b> acima.
                        </span>
                      ) : analysedItems.length === 0 ? (
                        <span>
                          Nenhum item na grade. Use a gaveta <b>&ldquo;Importar Pedido&rdquo;</b> acima ou digite o ISBN na <b>Digitação Rápida</b>.
                        </span>
                      ) : (
                        <span>Nenhum item localizado para o filtro informado.</span>
                      )}
                    </td>
                  </tr>
                ) : (
                  filteredAndSortedItems.map((item, idx) => {
                    const isCut = CUT_SITUATIONS.includes(item.partner_situation);
                    const draft = inlineDrafts[item.item_id] || {};
                    const currentQty =
                      draft.qty !== undefined ? draft.qty : isCut ? 0 : (item.approved_qty ?? item.requested_qty);
                    const currentDisc =
                      draft.discount !== undefined ? draft.discount : Number(item.discount_percent || 0);
                    const netPrice = Number(item.price_gross || 0) * (1 - currentDisc / 100);
                    const subtotal = isCut ? 0 : netPrice * currentQty;
                    const isSelected = selectedRowId === item.item_id;
                    const sitShort = SITUATION_SHORT_LABELS[item.partner_situation] || {
                      label: item.partner_situation,
                      style: 'bg-slate-100 text-slate-700 border-slate-300',
                    };

                    return (
                      <tr
                        key={item.item_id || `${item.isbn}-${idx}`}
                        onClick={() => setSelectedRowId(item.item_id)}
                        className={`transition-colors border-b border-slate-100 dark:border-slate-800/80 cursor-pointer ${
                          isSelected
                            ? 'bg-slate-100 dark:bg-slate-800 ring-1 ring-inset ring-slate-300 dark:ring-slate-600'
                            : isCut
                            ? 'bg-rose-50/25 dark:bg-rose-950/10 hover:bg-rose-50/40'
                            : idx % 2 === 1
                            ? 'bg-slate-50/40 dark:bg-slate-850/20 hover:bg-slate-100/60 dark:hover:bg-slate-800/60'
                            : 'hover:bg-slate-100/60 dark:hover:bg-slate-800/60'
                        }`}
                      >
                        {/* # Seletor de Linha Estilo Access / Excel */}
                        <td
                          className={`py-1 px-1 text-center text-xs font-sans font-bold select-none border-r border-slate-100 dark:border-slate-800/60 ${
                            isSelected ? 'bg-slate-800 text-white' : 'text-slate-500'
                          }`}
                        >
                          {isSelected ? '▶' : idx + 1}
                        </td>

                        {/* Situação Curta */}
                        <td className="py-1 px-1.5 whitespace-nowrap overflow-hidden text-ellipsis border-r border-slate-100 dark:border-slate-800/60">
                          <span
                            className={`inline-flex items-center px-1.5 py-0.5 rounded text-xs font-bold border ${sitShort.style}`}
                            title={SITUATION_LABELS[item.partner_situation] || item.partner_situation}
                          >
                            {sitShort.label}
                          </span>
                        </td>

                        {/* ISBN */}
                        {showIsbnInGrid && (
                          <td
                            className="py-1 px-1.5 font-bold text-slate-800 dark:text-slate-200 font-mono text-xs truncate border-r border-slate-100 dark:border-slate-800/60"
                            title={item.isbn}
                          >
                            {item.isbn}
                          </td>
                        )}

                        {/* Título + Alertas de Consignação / Notas */}
                        <td
                          className="py-1 px-1.5 overflow-hidden border-r border-slate-100 dark:border-slate-800/60"
                          title={item.title}
                        >
                          <div className="font-sans font-bold text-slate-900 dark:text-white truncate text-[13px]">
                            {item.title || 'Item não encontrado no Hórus'}
                          </div>
                          {(item.consigned_stock > 0 || item.notes) && (
                            <div className="font-sans text-xs truncate leading-tight flex items-center gap-1.5">
                              {item.consigned_stock > 0 && (
                                <span className="text-amber-700 dark:text-amber-400 font-bold">
                                  ⚠ Já possui {item.consigned_stock} un. consignadas
                                </span>
                              )}
                              {item.notes && <span className="text-slate-500 truncate">• {item.notes}</span>}
                            </div>
                          )}
                        </td>

                        {/* Autor / Editora */}
                        <td
                          className="py-1 px-1.5 font-sans text-xs font-semibold text-slate-600 dark:text-slate-300 truncate border-r border-slate-100 dark:border-slate-800/60"
                          title={`${item.author || ''} • ${item.publisher || ''}`}
                        >
                          {item.publisher || item.author || '—'}
                        </td>

                        {/* Preço Capa */}
                        {showCoverPriceInGrid && (
                          <td className="py-1 px-1.5 text-right text-slate-800 dark:text-slate-200 font-mono text-xs font-bold truncate border-r border-slate-100 dark:border-slate-800/60">
                            {Number(item.price_gross || 0).toLocaleString('pt-BR', {
                              style: 'currency',
                              currency: 'BRL',
                            })}
                          </td>
                        )}

                        {/* Desconto % (Inline Editável com Setas / Enter) */}
                        {showDiscountInGrid && (
                          <td className="py-1 px-1 text-right border-r border-slate-100 dark:border-slate-800/60">
                            <input
                              id={`b2b-cell-discount-${idx}`}
                              type="number"
                              disabled={isSentToHorus || isCancelled}
                              value={currentDisc}
                              min={0}
                              max={100}
                              step={0.5}
                              onFocus={(e) => {
                                e.currentTarget.select();
                                setSelectedRowId(item.item_id);
                              }}
                              onKeyDown={(e) =>
                                handleCellKeyDown(e, idx, 'discount', filteredAndSortedItems.length)
                              }
                              onChange={(e) => {
                                const val = Math.min(100, Math.max(0, parseFloat(e.target.value) || 0));
                                setInlineDrafts((prev) => ({
                                  ...prev,
                                  [item.item_id]: { ...prev[item.item_id], discount: val },
                                }));
                              }}
                              onBlur={() => {
                                if (
                                  draft.discount !== undefined &&
                                  draft.discount !== Number(item.discount_percent || 0)
                                ) {
                                  handleUpdateItemInline(item, { discount_percent: draft.discount });
                                }
                              }}
                              className="w-full max-w-[58px] rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-1 py-0.5 text-right text-xs font-bold text-slate-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-indigo-500 font-mono disabled:opacity-60"
                            />
                          </td>
                        )}

                        {/* Preço Líquido */}
                        {showDiscountInGrid && (
                          <td className="py-1 px-1.5 text-right font-bold text-slate-900 dark:text-white font-mono text-xs truncate border-r border-slate-100 dark:border-slate-800/60">
                            {netPrice.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })}
                          </td>
                        )}

                        {/* Qtd Pedida (Original Solicitada pelo Cliente) */}
                        <td className="py-1 px-1 text-center font-mono text-xs text-slate-600 dark:text-slate-400 border-r border-slate-100 dark:border-slate-800/60">
                          {item.requested_qty}
                        </td>

                        {/* Qtd Aprovada (Inline Editável com Setas / Enter) */}
                        <td className="py-1 px-1 text-center border-r border-slate-100 dark:border-slate-800/60">
                          <input
                            id={`b2b-cell-qty-${idx}`}
                            type="number"
                            disabled={isSentToHorus || isCancelled}
                            value={currentQty}
                            min={0}
                            onFocus={(e) => {
                              e.currentTarget.select();
                              setSelectedRowId(item.item_id);
                            }}
                            onKeyDown={(e) => handleCellKeyDown(e, idx, 'qty', filteredAndSortedItems.length)}
                            onChange={(e) => {
                              const val = Math.max(0, parseInt(e.target.value, 10) || 0);
                              setInlineDrafts((prev) => ({
                                ...prev,
                                [item.item_id]: { ...prev[item.item_id], qty: val },
                              }));
                            }}
                            onBlur={() => {
                              if (draft.qty !== undefined && draft.qty !== item.approved_qty) {
                                const nextSit =
                                  draft.qty === 0
                                    ? 'item_rejeitado'
                                    : draft.qty < item.requested_qty
                                    ? 'atendimento_parcial_sem_reserva'
                                    : 'reservado_total';
                                handleUpdateItemInline(item, {
                                  approved_qty: draft.qty,
                                  partner_situation: nextSit,
                                });
                              }
                            }}
                            className={`w-full max-w-[58px] rounded border px-1 py-0.5 text-center text-xs font-extrabold focus:outline-none focus:ring-1 font-mono disabled:opacity-60 ${
                              currentQty > 0
                                ? 'border-emerald-400 bg-emerald-50/40 dark:bg-emerald-950/30 text-emerald-900 dark:text-emerald-200 focus:ring-emerald-500'
                                : 'border-rose-300 bg-rose-50/40 dark:bg-rose-950/30 text-rose-700 dark:text-rose-300 focus:ring-rose-500'
                            }`}
                          />
                        </td>

                        {/* Subtotal */}
                        {showDiscountInGrid && (
                          <td className="py-1 px-1.5 text-right font-extrabold text-slate-900 dark:text-white font-mono text-xs truncate border-r border-slate-100 dark:border-slate-800/60">
                            {subtotal.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })}
                          </td>
                        )}

                        {/* Consignado no Cliente */}
                        <td className="py-1 px-1 text-center font-mono border-r border-slate-100 dark:border-slate-800/60">
                          {item.consigned_stock > 0 ? (
                            <span
                              className="inline-block px-1.5 py-0.5 rounded bg-amber-100 dark:bg-amber-950/60 text-amber-800 dark:text-amber-300 font-bold text-xs"
                              title={`${item.consigned_stock} unidades atualmente consignadas neste cliente`}
                            >
                              {item.consigned_stock}
                            </span>
                          ) : (
                            <span className="text-slate-400 text-xs">0</span>
                          )}
                        </td>

                        {/* Estoque Hórus */}
                        <td className="py-1 px-1.5 text-right font-mono border-r border-slate-100 dark:border-slate-800/60">
                          <span
                            className={`font-bold text-xs ${
                              item.horus_stock >= item.requested_qty
                                ? 'text-emerald-600 dark:text-emerald-400'
                                : item.horus_stock > 0
                                ? 'text-amber-600 dark:text-amber-400'
                                : 'text-rose-600 dark:text-rose-400'
                            }`}
                          >
                            {item.horus_stock}
                          </span>
                        </td>

                        {/* Colunas Segregadas: VD (Venda Direta), AC (Acerto Consig.) e TOT (Soma) */}
                        {showSalesInGrid && (() => {
                          const sm = item.sales_metrics || {};
                          const cliVd = Number(sm.cli_vd_period || 0);
                          const cliAc = Number(sm.cli_ac_period || 0);
                          const cliTot = Number(sm.cli_tot_period ?? cliVd + cliAc);
                          const genVd365 = Number(sm.gen_vd_365 || 0);
                          const genAc365 = Number(sm.gen_ac_365 || 0);
                          const genTot365 = Number(sm.gen_tot_365 ?? genVd365 + genAc365);
                          const cliVd365 = Number(sm.cli_vd_365 || 0);
                          const cliAc365 = Number(sm.cli_ac_365 || 0);
                          const cliTot365 = Number(sm.cli_tot_365 ?? cliVd365 + cliAc365);
                          return (
                            <>
                              <td
                                className="py-1 px-1 text-center font-mono text-xs border-r border-slate-100 dark:border-slate-800/60 bg-emerald-50/20 dark:bg-emerald-950/10"
                                title={`Cliente (${clientSalesDays}d) — Venda Direta: ${cliVd} un`}
                              >
                                <span className={cliVd > 0 ? 'text-emerald-700 dark:text-emerald-400 font-bold' : 'text-slate-400'}>
                                  {cliVd}
                                </span>
                              </td>
                              <td
                                className="py-1 px-1 text-center font-mono text-xs border-r border-slate-100 dark:border-slate-800/60 bg-sky-50/20 dark:bg-sky-950/10"
                                title={`Cliente (${clientSalesDays}d) — Acerto Consignação: ${cliAc} un`}
                              >
                                <span className={cliAc > 0 ? 'text-sky-700 dark:text-sky-400 font-bold' : 'text-slate-400'}>
                                  {cliAc}
                                </span>
                              </td>
                              <td
                                className="py-1 px-1 text-center font-mono text-xs border-r border-slate-200 dark:border-slate-700 bg-indigo-50/25 dark:bg-indigo-950/15"
                                title={`Cliente (${clientSalesDays}d) — Total: ${cliTot} un (VD: ${cliVd} + AC: ${cliAc})`}
                              >
                                <span className={cliTot > 0 ? 'text-indigo-700 dark:text-indigo-300 font-extrabold' : 'text-slate-400'}>
                                  {cliTot}
                                </span>
                              </td>
                              <td
                                className="py-1 px-1 text-center font-mono text-xs border-r border-slate-100 dark:border-slate-800/60"
                                title={`Geral 365d — Venda Direta: ${genVd365} un | Somente este cliente 365d: ${cliVd365} un`}
                              >
                                <span className={genVd365 > 0 ? 'text-emerald-700 dark:text-emerald-400 font-bold' : 'text-slate-400'}>
                                  {genVd365}
                                </span>
                              </td>
                              <td
                                className="py-1 px-1 text-center font-mono text-xs border-r border-slate-100 dark:border-slate-800/60"
                                title={`Geral 365d — Acerto Consignação: ${genAc365} un | Somente este cliente 365d: ${cliAc365} un`}
                              >
                                <span className={genAc365 > 0 ? 'text-sky-700 dark:text-sky-400 font-bold' : 'text-slate-400'}>
                                  {genAc365}
                                </span>
                              </td>
                              <td
                                className="py-1 px-1 text-center font-mono text-xs border-r border-slate-100 dark:border-slate-800/60"
                                title={`Geral 365d: ${genTot365} un (VD ${genVd365} + AC ${genAc365}) | Este Cliente 365d: ${cliTot365} un (VD ${cliVd365} + AC ${cliAc365})`}
                              >
                                <span className={genTot365 > 0 ? 'text-slate-900 dark:text-white font-extrabold' : 'text-slate-400'}>
                                  {genTot365}
                                </span>
                              </td>
                            </>
                          );
                        })()}

                        {/* Decisão / Ação */}
                        <td className="py-1 px-1.5 text-center">
                          <div className="flex items-center justify-center gap-1">
                            <select
                              disabled={isSentToHorus || isCancelled || updatingItem === item.item_id}
                              value={item.partner_situation || ''}
                              onChange={(e) =>
                                handleUpdateItemInline(item, { partner_situation: e.target.value })
                              }
                              className="w-full max-w-[112px] text-xs font-sans font-semibold border border-slate-200 dark:border-slate-700 rounded bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 py-0.5 px-1 focus:ring-1 focus:ring-indigo-500 outline-none disabled:opacity-50"
                            >
                              {Object.entries(SITUATION_LABELS).map(([k, v]) => (
                                <option key={k} value={k}>
                                  {v}
                                </option>
                              ))}
                            </select>

                            {isRecebidoOnly && !isCancelled && (
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  handleRemoveItem(item.item_id);
                                }}
                                className="p-1 text-slate-400 hover:text-rose-600 rounded transition-colors cursor-pointer"
                                title="Remover item"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        )}

        {/* ═════════════════════════════════════════════════════════════════ */}
        {/* ABAS 2 E 3: SUGESTÕES DE REPOSIÇÃO (GIRO) E NOVIDADES (HÓRUS)     */}
        {/* ═════════════════════════════════════════════════════════════════ */}
        {(activeTab === 'reposicao' || activeTab === 'novidades') && (
          <div className="p-3 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-slate-100 dark:border-slate-800">
              <div className="text-xs text-slate-600 dark:text-slate-300 font-medium">
                {activeTab === 'reposicao'
                  ? 'Sugestões de Reposição calculadas com base no giro de vendas (BI Hórus) e estoque disponível real.'
                  : 'Sugestões de Novidades e Lançamentos do acervo com saldo disponível no Hórus ERP.'}
              </div>
              <button
                type="button"
                disabled={!currentOrderId || loadingSuggestions}
                onClick={() => fetchSuggestions(currentOrderId)}
                className="inline-flex items-center gap-1.5 px-3 py-1 rounded-md bg-slate-800 hover:bg-slate-700 dark:bg-indigo-600 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loadingSuggestions ? 'animate-spin' : ''}`} />
                <span>Atualizar Sugestões</span>
              </button>
            </div>

            {!currentOrderId ? (
              <div className="py-12 text-center text-xs text-slate-400">
                Inicie o pedido selecionando o cliente e importando ou digitando o primeiro item para carregar as sugestões personalizadas.
              </div>
            ) : loadingSuggestions ? (
              <div className="py-12 text-center text-xs text-slate-400">
                <Loader2 className="h-5 w-5 animate-spin mx-auto mb-2 text-indigo-500" />
                Consultando giro de vendas e novidades com saldo no Hórus...
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="bg-slate-100 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-xs font-extrabold uppercase text-slate-700 dark:text-slate-200">
                      <th className="py-2 px-3">Tipo</th>
                      <th className="py-2 px-3">ISBN</th>
                      <th className="py-2 px-3">Título / Editora</th>
                      <th className="py-2 px-3">Motivo Comercial</th>
                      <th className="py-2 px-3 text-center">Estoque Hórus</th>
                      <th className="py-2 px-3 text-right">Preço Capa</th>
                      <th className="py-2 px-3 text-right">Incluir no Pedido</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 font-mono">
                    {(activeTab === 'reposicao' ? reposicaoSuggestions : novidadesSuggestions).length === 0 ? (
                      <tr>
                        <td colSpan={7} className="py-10 text-center text-slate-400 font-sans">
                          Nenhuma sugestão disponível nesta categoria no momento.
                        </td>
                      </tr>
                    ) : (
                      (activeTab === 'reposicao' ? reposicaoSuggestions : novidadesSuggestions).map((sug) => {
                        const isRepos =
                          sug.category === 'REPOSICAO_CLIENTE' ||
                          sug.category === 'REPOSICAO_GIRO' ||
                          sug.type === 'REPOSICAO';
                        const sugStock = Number(sug.stock_balance ?? sug.horus_stock ?? 0);
                        const sugPrice = Number(sug.price ?? sug.price_gross ?? 0);
                        return (
                          <tr
                            key={sug.isbn}
                            className="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition-colors"
                          >
                            <td className="py-2 px-3 font-sans">
                              <span
                                className={`px-2 py-0.5 rounded text-xs font-bold border ${
                                  isRepos
                                    ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800'
                                    : 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800'
                                }`}
                              >
                                {isRepos ? 'Reposição' : 'Novidade'}
                              </span>
                            </td>
                            <td className="py-2 px-3 font-bold text-slate-800 dark:text-slate-200">{sug.isbn}</td>
                            <td className="py-2 px-3 font-sans">
                              <div className="font-bold text-slate-900 dark:text-white text-[13px]">{sug.title}</div>
                              <div className="text-xs text-slate-500">
                                {sug.brand || sug.publisher || sug.author || '—'}
                              </div>
                            </td>
                            <td className="py-2 px-3 font-sans text-xs text-slate-600 dark:text-slate-300">
                              {sug.reason}
                            </td>
                            <td className="py-2 px-3 text-center">
                              <span className="px-2 py-0.5 rounded bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 font-bold">
                                {sugStock} un
                              </span>
                            </td>
                            <td className="py-2 px-3 text-right font-bold">
                              {sugPrice.toLocaleString('pt-BR', {
                                style: 'currency',
                                currency: 'BRL',
                              })}
                            </td>
                            <td className="py-2 px-3 text-right font-sans">
                              {!isSentToHorus && !isCancelled && (
                                <div className="inline-flex items-center gap-1.5">
                                  <input
                                    type="number"
                                    min={1}
                                    max={sugStock || 999}
                                    value={suggestionQtyMap[sug.isbn] || sug.suggested_qty || 1}
                                    onChange={(e) =>
                                      setSuggestionQtyMap({
                                        ...suggestionQtyMap,
                                        [sug.isbn]: Math.max(1, parseInt(e.target.value, 10) || 1),
                                      })
                                    }
                                    className="w-14 px-1.5 py-1 text-center font-mono font-bold text-xs border border-slate-300 dark:border-slate-700 rounded bg-white dark:bg-slate-800"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => handleAddSuggestionToOrder(sug)}
                                    disabled={addingSuggestionIsbn === sug.isbn}
                                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
                                  >
                                    {addingSuggestionIsbn === sug.isbn ? (
                                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                    ) : (
                                      <Plus className="h-3.5 w-3.5" />
                                    )}
                                    <span>Incluir</span>
                                  </button>
                                </div>
                              )}
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {/* ═════════════════════════════════════════════════════════════════ */}
        {/* ABA 4: HISTÓRICO ORIGINAL (SOLICITADO PELO CLIENTE VS ATENDIDO)   */}
        {/* ═════════════════════════════════════════════════════════════════ */}
        {activeTab === 'originais' && (
          <div className="p-3 space-y-2">
            <div className="text-xs text-slate-600 dark:text-slate-300 font-medium pb-2 border-b border-slate-100 dark:border-slate-800">
              Registro histórico integral do pedido original do cliente: mesmo quando itens são cortados ou bloqueados antes do envio ao Hórus, a quantidade original solicitada permanece gravada aqui para análise de demanda reprimida.
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-100 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-xs font-extrabold uppercase text-slate-700 dark:text-slate-200">
                    <th className="py-2 px-3">ISBN</th>
                    <th className="py-2 px-3">Título</th>
                    <th className="py-2 px-3 text-center">Qtd. Solicitada (Cliente)</th>
                    <th className="py-2 px-3 text-center">Qtd. Atendida (Hórus)</th>
                    <th className="py-2 px-3 text-center">Corte / Demanda Reprimida</th>
                    <th className="py-2 px-3">Situação</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800 font-mono">
                  {originalItemsList.map((item: any) => {
                    const req = Number(item.quantidade || 0);
                    const app = Number(item.quantidadeAprovada ?? req);
                    const diff = Math.max(0, req - app);
                    const sitKey = item.situacaoAnalise || item.situacao_parceiro || '';
                    return (
                      <tr key={item.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                        <td className="py-2 px-3 font-bold text-indigo-600 dark:text-indigo-400">
                          {item.isbn13 || item.isbn}
                        </td>
                        <td className="py-2 px-3 font-sans font-bold text-slate-900 dark:text-white">
                          {item.titulo || '—'}
                        </td>
                        <td className="py-2 px-3 text-center font-bold">{req} un</td>
                        <td className="py-2 px-3 text-center font-bold text-emerald-600">{app} un</td>
                        <td className="py-2 px-3 text-center">
                          {diff > 0 ? (
                            <span className="px-2 py-0.5 rounded bg-rose-50 text-rose-700 dark:bg-rose-950/40 dark:text-rose-300 font-bold">
                              -{diff} un
                            </span>
                          ) : (
                            <span className="text-emerald-600">100% Atendido</span>
                          )}
                        </td>
                        <td className="py-2 px-3 font-sans">
                          <span className="text-xs font-bold text-slate-700 dark:text-slate-300">
                            {SITUATION_LABELS[sitKey] || sitKey || 'Aguardando Análise'}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* ═════════════════════════════════════════════════════════════════ */}
        {/* ABA 5: LOGS & AUDITORIA DO PEDIDO                                 */}
        {/* ═════════════════════════════════════════════════════════════════ */}
        {activeTab === 'logs' && (
          <div className="p-4 space-y-2">
            {timelineLogs.map((lg: any) => (
              <div
                key={lg.id}
                className="flex items-center justify-between text-xs p-2.5 rounded-lg bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-800"
              >
                <div className="flex items-center gap-2">
                  <span className="font-mono font-bold text-indigo-600 dark:text-indigo-400">
                    {lg.old_status || 'INÍCIO'} → {lg.new_status}
                  </span>
                  <span className="text-slate-600 dark:text-slate-300">{lg.note || lg.details}</span>
                </div>
                <span className="text-slate-400 font-mono">
                  {lg.created_at ? new Date(lg.created_at).toLocaleString('pt-BR') : ''}
                </span>
              </div>
            ))}
          </div>
        )}

        {/* ── RODAPÉ TOTALIZADOR ESTILO ACCESS / DBM (Sempre Visível) ───────── */}
        <div className="p-2.5 bg-slate-100 dark:bg-slate-850 border-t border-slate-300 dark:border-slate-700 flex flex-col md:flex-row items-center justify-between gap-3 text-xs">
          {/* Esquerda: Resumo das Políticas Comerciais Ativas */}
          <div className="flex flex-wrap items-center gap-2 w-full md:w-auto">
            <span className="font-bold text-slate-700 dark:text-slate-300 flex items-center gap-1">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
              Política Ativa:
            </span>
            <span className="px-2 py-0.5 rounded bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 font-semibold">
              {typeOrder === 'V'
                ? policies?.direct_sale_pass_through
                  ? 'Venda Direta: Passa Direto'
                  : 'Venda Direta: Padrão'
                : `Consig. Estoque Mín: ${policies?.consign_low_stock_threshold ?? 5} un`}
            </span>
            {typeOrder === 'C' && (
              <span className="px-2 py-0.5 rounded bg-indigo-50 dark:bg-indigo-950/50 border border-indigo-200 dark:border-indigo-800 text-indigo-700 dark:text-indigo-300 font-semibold">
                {policies?.consign_existing_balance_mode === 'BLOCK_IF_CONSIGNED'
                  ? 'Já Consignado: Bloquear'
                  : policies?.consign_existing_balance_mode === 'DEDUCT_TO_CEILING'
                  ? `Já Consignado: Abater até Teto (${policies?.max_consign_client_units ?? 10} un)`
                  : 'Já Consignado: Apenas Alertar'}
              </span>
            )}
            {lastAnalysedAt && (
              <span className="text-slate-400 font-mono">• Últ. análise: {lastAnalysedAt}</span>
            )}
          </div>

          {/* Direita: Totais Gerais Estilo DBM Order */}
          <div className="flex flex-wrap items-center gap-4 sm:gap-5 shrink-0 text-right">
            <div>
              <span className="text-xs uppercase text-slate-400 block font-bold">Títulos</span>
              <span className="font-mono font-bold text-slate-900 dark:text-white">
                {totals.approvedTitles} / {totals.totalTitles}
              </span>
            </div>

            <div>
              <span className="text-xs uppercase text-slate-400 block font-bold">Peças (Aprov / Ped)</span>
              <span className="font-mono font-bold text-slate-900 dark:text-white">
                {totals.totalApproved} / {totals.totalRequested}
              </span>
            </div>

            <div>
              <span className="text-xs uppercase text-slate-400 block font-bold">Total Capa</span>
              <span className="font-mono text-slate-500 dark:text-slate-400">
                {totals.totalGross.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })}
              </span>
            </div>

            <div className="pl-4 border-l border-slate-300 dark:border-slate-700">
              <span className="text-xs uppercase text-slate-400 block font-bold">Total Líquido Aprovado</span>
              <span className="text-base font-mono font-black text-emerald-600 dark:text-emerald-400">
                {totals.totalNet.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* ═══════════════════════════════════════════════════════════════════ */}
      {/* MODAL 1: GUIA RÁPIDO — B2B ORDER DESK (ORDER PADRÃO)                */}
      {/* ═══════════════════════════════════════════════════════════════════ */}
      {isRulesGuideOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-sm animate-in fade-in duration-150">
          <div className="w-full max-w-2xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-2xl p-5 space-y-4 max-h-[90vh] flex flex-col">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
              <div className="flex items-center gap-2 font-bold text-slate-900 dark:text-white text-sm">
                <HelpCircle className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
                <span>Guia Rápido — B2B Order Desk (Mesa de Pedidos Padrão B2B)</span>
              </div>
              <button
                type="button"
                onClick={() => setIsRulesGuideOpen(false)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-2.5 overflow-y-auto pr-1 flex-1 text-xs text-slate-600 dark:text-slate-300">
              <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-850 border border-slate-200 dark:border-slate-800 space-y-1">
                <div className="font-bold text-slate-900 dark:text-white">
                  1. Fluxo na Barra Superior (Cliente ➔ Operação ➔ Importar ou Digitar)
                </div>
                <p>
                  Selecione o <b>Cliente</b> no topo da tela, escolha se o pedido é <b>Venda Direta</b> ou <b>Consignação</b> e clique em <b>Importar Pedido</b> (Excel, PDF ou E-mail/Texto) ou utilize a barra de <b>Digitação Rápida</b>.
                </p>
              </div>

              <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-850 border border-slate-200 dark:border-slate-800 space-y-1">
                <div className="font-bold text-slate-900 dark:text-white">
                  2. Políticas Comerciais Inteligentes (Venda vs. Consignação)
                </div>
                <p>
                  • <b>Venda Direta</b>: Pode passar direto sem travas de consignação.<br />
                  • <b>Consignação</b>: Respeita o estoque mínimo da editora (para não esgotar os últimos exemplares em consignação) e verifica se o cliente já possui aquele ISBN consignado (podendo <i>Abater até o Teto</i>, <i>Bloquear</i> ou <i>Apenas Alertar</i>).
                </p>
              </div>

              <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-850 border border-slate-200 dark:border-slate-800 space-y-1">
                <div className="font-bold text-slate-900 dark:text-white">
                  3. Envio Estrito ao Hórus + Histórico Original Preservado
                </div>
                <p>
                  Ao clicar em <b>Enviar p/ Hórus</b>, o sistema envia ao ERP apenas os itens aprovados (`Aprov. &gt; 0`), mas preserva 100% da quantidade originalmente pedida pelo cliente na coluna <b>Pedida</b> e na aba <b>Solicitado vs Atendido</b>.
                </p>
              </div>
            </div>

            <div className="flex justify-end pt-2 border-t border-slate-100 dark:border-slate-800">
              <button
                type="button"
                onClick={() => setIsRulesGuideOpen(false)}
                className="px-4 py-1.5 rounded-xl bg-slate-900 dark:bg-indigo-600 text-white text-xs font-bold cursor-pointer"
              >
                Entendi
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════════════ */}
      {/* MODAL 2: OBSERVAÇÕES & REFERÊNCIA DO PEDIDO                         */}
      {/* ═══════════════════════════════════════════════════════════════════ */}
      {showNotesModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-sm">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl w-full max-w-lg overflow-hidden shadow-2xl">
            <div className="flex justify-between items-center p-4 border-b border-slate-200 dark:border-slate-800">
              <h3 className="font-bold text-sm text-slate-900 dark:text-white">
                Referência & Observações do Pedido
              </h3>
              <button
                type="button"
                onClick={() => setShowNotesModal(false)}
                className="text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 space-y-3">
              <div>
                <label className="text-xs font-bold uppercase text-slate-500 block mb-1">
                  Referência do Pedido do Cliente (OC / Ref.)
                </label>
                <input
                  type="text"
                  disabled={isSentToHorus}
                  value={editableRef}
                  onChange={(e) => setEditableRef(e.target.value)}
                  placeholder="Ex: OC-99412"
                  className="w-full p-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white outline-none"
                />
              </div>
              <div>
                <label className="text-xs font-bold uppercase text-slate-500 block mb-1">
                  Observações para Nota Fiscal / Hórus (OBS_PEDIDO)
                </label>
                <textarea
                  rows={4}
                  disabled={isSentToHorus}
                  value={editableNotes}
                  onChange={(e) => setEditableNotes(e.target.value)}
                  placeholder="Instruções de faturamento, transportadora ou observações..."
                  className="w-full p-2.5 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white outline-none"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowNotesModal(false)}
                  className="px-4 py-1.5 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 text-xs font-bold cursor-pointer"
                >
                  Fechar
                </button>
                {!isSentToHorus && (
                  <button
                    type="button"
                    onClick={handleSaveOrderHeaderMeta}
                    disabled={savingNotes}
                    className="px-4 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold cursor-pointer"
                  >
                    {savingNotes ? 'Salvando...' : 'Salvar'}
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════════════ */}
      {/* MODAL 3: DETALHAMENTO FINANCEIRO & CONSIGNAÇÃO DO CLIENTE           */}
      {/* ═══════════════════════════════════════════════════════════════════ */}
      {showFinancialModal && fin && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-sm">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl w-full max-w-xl overflow-hidden shadow-2xl">
            <div className="flex justify-between items-center p-4 border-b border-slate-200 dark:border-slate-800">
              <h3 className="font-bold text-sm text-slate-900 dark:text-white flex items-center gap-2">
                <Wallet className="w-4 h-4 text-indigo-600" />
                Raio-X Financeiro & Consignação — {activeCustomer?.name}
              </h3>
              <button
                type="button"
                onClick={() => setShowFinancialModal(false)}
                className="text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-5 space-y-4 text-xs">
              <div className="grid grid-cols-3 gap-3">
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700">
                  <span className="text-slate-400 font-bold uppercase block">Limite Total</span>
                  <span className="text-sm font-black font-mono text-slate-900 dark:text-white">
                    R$ {Number(activeCustomer?.credit_limit || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}
                  </span>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700">
                  <span className="text-slate-400 font-bold uppercase block">Débitos em Aberto</span>
                  <span className="text-sm font-black font-mono text-amber-600">
                    R$ {Number(activeCustomer?.open_debts || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}
                  </span>
                </div>
                <div className="p-3 rounded-xl bg-emerald-50/60 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-800">
                  <span className="text-emerald-700 dark:text-emerald-400 font-bold uppercase block">Disponível</span>
                  <span className="text-sm font-black font-mono text-emerald-700 dark:text-emerald-300">
                    R$ {Number(activeCustomer?.available_credit || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}
                  </span>
                </div>
              </div>
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => setShowFinancialModal(false)}
                  className="px-4 py-1.5 rounded-xl bg-slate-900 dark:bg-slate-800 text-white text-xs font-bold cursor-pointer"
                >
                  Fechar
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════════════ */}
      {/* MODAL 4: POLÍTICAS COMERCIAIS DA MESA & PREFERÊNCIAS DA GRADE       */}
      {/* ═══════════════════════════════════════════════════════════════════ */}
      {showPoliciesModal && policies && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-sm">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl w-full max-w-2xl overflow-hidden shadow-2xl flex flex-col max-h-[90vh]">
            <div className="flex justify-between items-center p-4 border-b border-slate-200 dark:border-slate-800">
              <div className="flex items-center gap-2 font-bold text-sm text-slate-900 dark:text-white">
                <Settings2 className="w-4 h-4 text-indigo-600" />
                <span>Políticas Comerciais & Preferências do B2B Order Desk</span>
              </div>
              <button
                type="button"
                onClick={() => setShowPoliciesModal(false)}
                className="text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSavePolicies} className="p-5 overflow-y-auto space-y-4 flex-1 text-xs">
              <div className="p-3.5 rounded-xl bg-emerald-50/50 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-800/60 space-y-2">
                <div className="font-bold text-emerald-900 dark:text-emerald-300">
                  1. Pedidos de Venda Direta (Tipo &ldquo;V&rdquo;)
                </div>
                <label className="flex items-center justify-between gap-3 cursor-pointer">
                  <span className="text-slate-700 dark:text-slate-200 font-semibold">
                    Passar Venda Direta direto (ignorar travas de estoque mínimo de consignação)
                  </span>
                  <input
                    type="checkbox"
                    checked={policies.direct_sale_pass_through}
                    onChange={(e) => setPolicies({ ...policies, direct_sale_pass_through: e.target.checked })}
                    className="w-4 h-4 accent-emerald-600 rounded"
                  />
                </label>
              </div>

              <div className="p-3.5 rounded-xl bg-amber-50/50 dark:bg-amber-950/20 border border-amber-200 dark:border-amber-800/60 space-y-3">
                <div className="font-bold text-amber-900 dark:text-amber-300">
                  2. Pedidos de Consignação (Tipo &ldquo;C&rdquo;) — Proteção de Acervo
                </div>
                <label className="flex items-center justify-between gap-3 cursor-pointer">
                  <span className="text-slate-700 dark:text-slate-200 font-semibold">
                    Bloquear consignação quando estoque na editora estiver abaixo do mínimo
                  </span>
                  <input
                    type="checkbox"
                    checked={policies.block_consign_low_stock}
                    onChange={(e) => setPolicies({ ...policies, block_consign_low_stock: e.target.checked })}
                    className="w-4 h-4 accent-amber-600 rounded"
                  />
                </label>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="font-bold text-slate-600 dark:text-slate-300 block mb-1">
                      Estoque Mínimo p/ Consignar (un.)
                    </label>
                    <input
                      type="number"
                      min={0}
                      value={policies.consign_low_stock_threshold}
                      onChange={(e) =>
                        setPolicies({
                          ...policies,
                          consign_low_stock_threshold: Math.max(0, parseInt(e.target.value, 10) || 0),
                        })
                      }
                      className="w-full p-2 font-mono font-bold rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800"
                    />
                  </div>
                  <div>
                    <label className="font-bold text-slate-600 dark:text-slate-300 block mb-1">
                      Estoque de Segurança Geral (Buffer)
                    </label>
                    <input
                      type="number"
                      min={0}
                      value={policies.min_stock_buffer}
                      onChange={(e) =>
                        setPolicies({
                          ...policies,
                          min_stock_buffer: Math.max(0, parseInt(e.target.value, 10) || 0),
                        })
                      }
                      className="w-full p-2 font-mono font-bold rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800"
                    />
                  </div>
                </div>
              </div>

              <div className="p-3.5 rounded-xl bg-indigo-50/50 dark:bg-indigo-950/20 border border-indigo-200 dark:border-indigo-800/60 space-y-3">
                <div className="font-bold text-indigo-900 dark:text-indigo-300">
                  3. Regra para Livros que o Cliente Já Possui Consignado no Hórus
                </div>
                <select
                  value={policies.consign_existing_balance_mode}
                  onChange={(e) => setPolicies({ ...policies, consign_existing_balance_mode: e.target.value })}
                  className="w-full p-2 font-bold rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800"
                >
                  <option value="DEDUCT_TO_CEILING">
                    Abater até o Teto por ISBN (Aprova diferença até o limite máximo)
                  </option>
                  <option value="BLOCK_IF_CONSIGNED">
                    Bloquear se já tiver saldo consignado no cliente
                  </option>
                  <option value="WARN_ONLY">
                    Apenas Alertar na tela (Não bloquear quantidade automaticamente)
                  </option>
                </select>

                {policies.consign_existing_balance_mode === 'DEDUCT_TO_CEILING' && (
                  <div>
                    <label className="font-bold text-slate-600 dark:text-slate-300 block mb-1">
                      Teto Máximo de Unidades Consignadas por ISBN no Cliente
                    </label>
                    <input
                      type="number"
                      min={1}
                      value={policies.max_consign_client_units}
                      onChange={(e) =>
                        setPolicies({
                          ...policies,
                          max_consign_client_units: Math.max(1, parseInt(e.target.value, 10) || 1),
                        })
                      }
                      className="w-40 p-2 font-mono font-bold rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800"
                    />
                  </div>
                )}
              </div>

              {/* Seção 4: Matriz Fiscal de Vendas & Acertos (CFOP + Opcional COD_PARAM_FISCAL) */}
              <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-850/40 border border-slate-200 dark:border-slate-700 space-y-3">
                <div className="font-bold text-slate-900 dark:text-slate-100">
                  4. Matriz Fiscal de Vendas (VD) & Acertos de Consignação (AC) — Padrão CONFAZ + Exceção Hórus
                </div>
                <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
                  Por padrão o cálculo utiliza os CFOPs oficiais (SPED/CONFAZ) separando <strong>VD</strong> (Venda Direta) e <strong>AC</strong> (Acerto de Consignação). Caso utilize algum parâmetro fiscal atípico no Hórus, informe opcionalmente o <code>COD_PARAM_FISCAL</code> abaixo.
                </p>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="font-bold text-emerald-700 dark:text-emerald-400 block mb-1">
                      CFOPs de Venda Direta (VD)
                    </label>
                    <input
                      type="text"
                      value={policies.direct_sale_cfops || ''}
                      onChange={(e) => setPolicies({ ...policies, direct_sale_cfops: e.target.value })}
                      placeholder="5101, 5102, 5107, 5108, 6101, 6102..."
                      className="w-full p-2 font-mono text-xs rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800"
                    />
                  </div>
                  <div>
                    <label className="font-bold text-sky-700 dark:text-sky-400 block mb-1">
                      CFOPs de Acerto Consignação (AC)
                    </label>
                    <input
                      type="text"
                      value={policies.settlement_cfops || ''}
                      onChange={(e) => setPolicies({ ...policies, settlement_cfops: e.target.value })}
                      placeholder="5113, 5114, 5115, 6113, 6114, 6115"
                      className="w-full p-2 font-mono text-xs rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800"
                    />
                  </div>
                  <div>
                    <label className="font-bold text-slate-600 dark:text-slate-300 block mb-1">
                      Exceção COD_PARAM_FISCAL — VD (Opcional)
                    </label>
                    <input
                      type="text"
                      value={policies.direct_sale_param_fiscais || ''}
                      onChange={(e) => setPolicies({ ...policies, direct_sale_param_fiscais: e.target.value })}
                      placeholder="Ex: 10, 12 (deixe vazio p/ usar apenas CFOP)"
                      className="w-full p-2 font-mono text-xs rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800"
                    />
                  </div>
                  <div>
                    <label className="font-bold text-slate-600 dark:text-slate-300 block mb-1">
                      Exceção COD_PARAM_FISCAL — AC (Opcional)
                    </label>
                    <input
                      type="text"
                      value={policies.settlement_param_fiscais || ''}
                      onChange={(e) => setPolicies({ ...policies, settlement_param_fiscais: e.target.value })}
                      placeholder="Ex: 25, 26 (deixe vazio p/ usar apenas CFOP)"
                      className="w-full p-2 font-mono text-xs rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800"
                    />
                  </div>
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-3 border-t border-slate-200 dark:border-slate-800">
                <button
                  type="button"
                  onClick={() => setShowPoliciesModal(false)}
                  className="px-4 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-bold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={savingPolicies}
                  className="px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-bold cursor-pointer"
                >
                  {savingPolicies ? 'Salvando...' : 'Salvar e Reavaliar Grade'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════════════ */}
      {/* MODAL 5: CANCELAMENTO DE PEDIDO NA MESA                             */}
      {/* ═══════════════════════════════════════════════════════════════════ */}
      {showCancelModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-sm">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl w-full max-w-md overflow-hidden shadow-2xl">
            <div className="flex justify-between items-center p-4 border-b border-slate-200 dark:border-slate-800">
              <h3 className="font-bold text-sm text-slate-900 dark:text-white flex items-center gap-2">
                <XCircle className="w-4 h-4 text-rose-500" />
                Cancelar Pedido #{currentOrderId}
              </h3>
              <button
                type="button"
                onClick={() => setShowCancelModal(false)}
                className="text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 space-y-3 text-xs">
              <textarea
                rows={3}
                value={cancelReason}
                onChange={(e) => setCancelReason(e.target.value)}
                placeholder="Informe o motivo do cancelamento para auditoria..."
                className="w-full p-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white outline-none"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowCancelModal(false)}
                  className="px-4 py-1.5 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-bold cursor-pointer"
                >
                  Voltar
                </button>
                <button
                  type="button"
                  onClick={handleConfirmCancelOrder}
                  disabled={isCancelling}
                  className="px-4 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-500 text-white font-bold cursor-pointer"
                >
                  {isCancelling ? 'Cancelando...' : 'Confirmar Cancelamento'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════════════ */}
      {/* MODAL 6: CONFIRMAR LIMPEZA DE ITENS DO PEDIDO                       */}
      {/* ═══════════════════════════════════════════════════════════════════ */}
      {showClearItemsModal && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4"
          onClick={() => !isClearingItems && setShowClearItemsModal(false)}
        >
          <div
            className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 max-w-md w-full shadow-2xl overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-4 border-b border-rose-200 dark:border-rose-900/50 bg-rose-50/60 dark:bg-rose-950/30 flex items-center justify-between gap-2">
              <h3 className="text-sm font-black text-rose-800 dark:text-rose-300 flex items-center gap-2">
                <RotateCcw className="w-4 h-4 shrink-0" />
                <span>Limpar Itens do Pedido #{currentOrderId}</span>
              </h3>
              <button
                type="button"
                disabled={isClearingItems}
                onClick={() => setShowClearItemsModal(false)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-700 cursor-pointer disabled:opacity-40"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4 text-[13px]">
              <p className="text-slate-700 dark:text-slate-300 leading-relaxed">
                Todos os <strong className="font-mono text-rose-700 dark:text-rose-400">{analysedItems.length} título(s)</strong>{' '}
                (<strong className="font-mono">{totals.totalRequested} un</strong>) atualmente na grade serão removidos para que você possa ler o pedido novamente do zero.
              </p>

              <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 text-xs text-slate-600 dark:text-slate-300 space-y-1">
                <div>• O <strong>cliente</strong>, tipo de operação (<strong>{typeOrder === 'C' ? 'Consignação' : 'Venda Direta'}</strong>), referência e logs serão mantidos.</div>
                <div>• A gaveta de importação será aberta automaticamente após a limpeza.</div>
              </div>

              <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
                <button
                  type="button"
                  disabled={isClearingItems}
                  onClick={() => setShowClearItemsModal(false)}
                  className="px-4 py-2 rounded-xl border border-slate-200 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer disabled:opacity-40"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  disabled={isClearingItems}
                  onClick={handleClearOrderItems}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold shadow-xs transition-colors cursor-pointer disabled:opacity-50"
                >
                  {isClearingItems ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RotateCcw className="w-3.5 h-3.5" />}
                  <span>{isClearingItems ? 'Limpando...' : 'Confirmar e Limpar'}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════════════ */}
      {/* MODAL 7: CONCILIAÇÃO DE NOVA LEITURA (LIMPAR vs UNIFICAR E SOMAR)   */}
      {/* ═══════════════════════════════════════════════════════════════════ */}
      {pendingImportChoice && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/65 backdrop-blur-xs flex items-center justify-center p-4"
          onClick={() => !isAnalysing && setPendingImportChoice(null)}
        >
          <div
            className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 max-w-xl w-full shadow-2xl overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-4 border-b border-indigo-200 dark:border-indigo-900/50 bg-indigo-50/70 dark:bg-indigo-950/40 flex items-center justify-between gap-2">
              <h3 className="text-sm font-black text-indigo-900 dark:text-indigo-200 flex items-center gap-2">
                <Layers className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
                <span>Este pedido (#{currentOrderId}) já possui itens — Como deseja prosseguir?</span>
              </h3>
              <button
                type="button"
                disabled={isAnalysing}
                onClick={() => setPendingImportChoice(null)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-700 cursor-pointer disabled:opacity-40"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4">
              {/* Resumo comparativo instantâneo */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center">
                <div className="p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700">
                  <span className="text-xs font-bold text-slate-500 block">Pedido Atual</span>
                  <span className="text-sm font-black font-mono text-slate-900 dark:text-white">
                    {analysedItems.length} tít.
                  </span>
                  <span className="text-xs font-mono text-slate-500 block">{totals.totalRequested} un</span>
                </div>
                <div className="p-2.5 rounded-xl bg-indigo-50/70 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-800">
                  <span className="text-xs font-bold text-indigo-700 dark:text-indigo-300 block">Nova Leitura</span>
                  <span className="text-sm font-black font-mono text-indigo-900 dark:text-indigo-200">
                    {pendingImportChoice.incomingTitles} tít.
                  </span>
                  <span className="text-xs font-mono text-indigo-600 dark:text-indigo-400 block">
                    {pendingImportChoice.incomingUnits} un
                  </span>
                </div>
                <div className="p-2.5 rounded-xl bg-amber-50/70 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800">
                  <span className="text-xs font-bold text-amber-700 dark:text-amber-300 block">Em Comum</span>
                  <span className="text-sm font-black font-mono text-amber-900 dark:text-amber-200">
                    {pendingImportChoice.overlappingTitles} ISBN
                  </span>
                  <span className="text-xs text-amber-700 dark:text-amber-400 block">serão somados</span>
                </div>
                <div className="p-2.5 rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-800">
                  <span className="text-xs font-bold text-emerald-700 dark:text-emerald-300 block">Novos ISBNs</span>
                  <span className="text-sm font-black font-mono text-emerald-900 dark:text-emerald-200">
                    +{pendingImportChoice.newTitles}
                  </span>
                  <span className="text-xs text-emerald-700 dark:text-emerald-400 block">acrescentados</span>
                </div>
              </div>

              {/* Opções de decisão */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <button
                  type="button"
                  disabled={isAnalysing}
                  onClick={() =>
                    executeImportIntoExistingOrder(
                      pendingImportChoice.items,
                      pendingImportChoice.channelLabel,
                      'merge'
                    )
                  }
                  className="text-left p-4 rounded-xl border-2 border-indigo-200 dark:border-indigo-800 hover:border-indigo-500 bg-indigo-50/40 dark:bg-indigo-950/25 hover:bg-indigo-50 dark:hover:bg-indigo-950/50 transition-all cursor-pointer disabled:opacity-50 space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[13px] font-black text-indigo-800 dark:text-indigo-200 flex items-center gap-1.5">
                      <Plus className="w-4 h-4" />
                      Unificar e Somar
                    </span>
                    <span className="px-2 py-0.5 rounded-md bg-indigo-600 text-white text-xs font-bold">
                      Conciliar
                    </span>
                  </div>
                  <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                    Mantém o pedido atual, <strong>soma as quantidades</strong> dos{' '}
                    <strong>{pendingImportChoice.overlappingTitles}</strong> ISBN(s) em comum, acrescenta os{' '}
                    <strong>{pendingImportChoice.newTitles}</strong> novo(s) e reanalisa tudo no Hórus.
                  </p>
                </button>

                <button
                  type="button"
                  disabled={isAnalysing}
                  onClick={() =>
                    executeImportIntoExistingOrder(
                      pendingImportChoice.items,
                      pendingImportChoice.channelLabel,
                      'replace'
                    )
                  }
                  className="text-left p-4 rounded-xl border-2 border-rose-200 dark:border-rose-900 hover:border-rose-500 bg-rose-50/40 dark:bg-rose-950/20 hover:bg-rose-50 dark:hover:bg-rose-950/40 transition-all cursor-pointer disabled:opacity-50 space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[13px] font-black text-rose-800 dark:text-rose-200 flex items-center gap-1.5">
                      <RotateCcw className="w-4 h-4" />
                      Limpar e Substituir
                    </span>
                    <span className="px-2 py-0.5 rounded-md bg-rose-600 text-white text-xs font-bold">
                      Do Zero
                    </span>
                  </div>
                  <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                    Remove os <strong>{analysedItems.length}</strong> título(s) atuais e carrega apenas os{' '}
                    <strong>{pendingImportChoice.incomingTitles}</strong> título(s) desta nova leitura, analisando no Hórus.
                  </p>
                </button>
              </div>

              {isAnalysing && (
                <div className="flex items-center justify-center gap-2 text-xs font-bold text-indigo-600 dark:text-indigo-400 pt-1">
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>Processando conciliação e reanalisando no Hórus ERP...</span>
                </div>
              )}

              <div className="flex justify-end pt-2 border-t border-slate-100 dark:border-slate-800">
                <button
                  type="button"
                  disabled={isAnalysing}
                  onClick={() => setPendingImportChoice(null)}
                  className="px-4 py-2 rounded-xl border border-slate-200 dark:border-slate-700 text-xs font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer disabled:opacity-40"
                >
                  Cancelar
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════════════ */}
      {/* MODAL 6: RETORNO CLARO DA API B2B DO HÓRUS ERP                      */}
      {/* ═══════════════════════════════════════════════════════════════════ */}
      {horusSendFeedback?.open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-sm animate-in fade-in duration-150">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl w-full max-w-xl overflow-hidden shadow-2xl">
            <div
              className={`flex justify-between items-center p-4 border-b ${
                horusSendFeedback.success
                  ? 'bg-emerald-50/70 dark:bg-emerald-950/30 border-emerald-200 dark:border-emerald-800/60'
                  : 'bg-rose-50/70 dark:bg-rose-950/30 border-rose-200 dark:border-rose-800/60'
              }`}
            >
              <div className="flex items-center gap-2.5">
                {horusSendFeedback.success ? (
                  <CheckCircle2 className="w-5 h-5 text-emerald-600 dark:text-emerald-400 shrink-0" />
                ) : (
                  <AlertCircle className="w-5 h-5 text-rose-600 dark:text-rose-400 shrink-0" />
                )}
                <div>
                  <span className="text-xs font-bold uppercase tracking-wider text-slate-500 block leading-none">
                    Retorno Oficial da API B2B do Hórus ERP
                  </span>
                  <h3 className="font-black text-sm text-slate-900 dark:text-white mt-0.5">
                    {horusSendFeedback.title}
                  </h3>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setHorusSendFeedback(null)}
                className="text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4 text-xs">
              {/* Mensagem Principal retornada pela API do Hórus */}
              <div
                className={`p-3.5 rounded-xl border font-medium leading-relaxed ${
                  horusSendFeedback.success
                    ? 'bg-emerald-50/40 dark:bg-emerald-950/20 border-emerald-200 dark:border-emerald-800/50 text-emerald-950 dark:text-emerald-200'
                    : 'bg-rose-50/40 dark:bg-rose-950/20 border-rose-200 dark:border-rose-800/50 text-rose-950 dark:text-rose-200'
                }`}
              >
                <div className="font-bold uppercase text-xs opacity-70 mb-1">Mensagem do Hórus ERP:</div>
                <div className="text-[13px] font-bold">{horusSendFeedback.apiMessage}</div>
                {horusSendFeedback.altStatusMessage && (
                  <div className="mt-1.5 text-xs opacity-85">
                    Status ERP: <strong>{horusSendFeedback.altStatusMessage}</strong>
                  </div>
                )}
                {horusSendFeedback.hint && (
                  <div className="mt-2 pt-2 border-t border-current/15 text-xs">
                    💡 <strong>Orientação:</strong> {horusSendFeedback.hint}
                  </div>
                )}
              </div>

              {/* Contadores de Transmissão (quando aplicável) */}
              {(horusSendFeedback.success || (horusSendFeedback.itemsRejectedHorus && horusSendFeedback.itemsRejectedHorus.length > 0)) && (
                <div className="grid grid-cols-3 gap-2.5">
                  <div className="p-2.5 rounded-xl bg-emerald-50/50 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-800/60 text-center">
                    <span className="text-xs font-bold text-emerald-700 dark:text-emerald-400 block">
                      Aceitos no Hórus
                    </span>
                    <span className="text-lg font-black font-mono text-emerald-700 dark:text-emerald-300">
                      {horusSendFeedback.itemsSent ?? 0}
                    </span>
                  </div>
                  <div className="p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 text-center">
                    <span className="text-xs font-bold text-slate-500 block">Cortados (Política)</span>
                    <span className="text-lg font-black font-mono text-slate-700 dark:text-slate-200">
                      {horusSendFeedback.itemsSkippedPolicy ?? 0}
                    </span>
                  </div>
                  <div className="p-2.5 rounded-xl bg-amber-50/50 dark:bg-amber-950/20 border border-amber-200 dark:border-amber-800/60 text-center">
                    <span className="text-xs font-bold text-amber-700 dark:text-amber-400 block">
                      Rejeitados API Hórus
                    </span>
                    <span className="text-lg font-black font-mono text-amber-700 dark:text-amber-300">
                      {horusSendFeedback.itemsRejectedHorus?.length ?? 0}
                    </span>
                  </div>
                </div>
              )}

              {/* Lista de Itens Rejeitados Individualmente pela API Hórus (InsItensPedidoVenda) */}
              {horusSendFeedback.itemsRejectedHorus && horusSendFeedback.itemsRejectedHorus.length > 0 && (
                <div className="rounded-xl border border-amber-200 dark:border-amber-800 overflow-hidden">
                  <div className="px-3 py-2 bg-amber-50 dark:bg-amber-950/40 font-bold text-amber-900 dark:text-amber-200 flex items-center gap-1.5">
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                    <span>Itens rejeitados durante o envio ao Hórus (InsItensPedidoVenda):</span>
                  </div>
                  <div className="max-h-44 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
                    {horusSendFeedback.itemsRejectedHorus.map((rej, i) => (
                      <div key={`${rej.isbn}-${i}`} className="px-3 py-2 bg-white dark:bg-slate-900 flex flex-col gap-0.5">
                        <div className="flex items-center justify-between font-mono font-bold text-slate-800 dark:text-slate-200">
                          <span>{rej.isbn} {rej.title ? `— ${rej.title}` : ''}</span>
                          <span>Qtd: {rej.qty}</span>
                        </div>
                        <div className="text-rose-600 dark:text-rose-400 font-semibold">
                          Retorno Hórus: {rej.horus_message}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Detalhe Técnico Recolhível (somente se houve erro detalhado) */}
              {horusSendFeedback.rawDetail && (
                <details className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-2.5">
                  <summary className="cursor-pointer font-bold text-slate-500 select-none">
                    Ver detalhes técnicos do envio (payload Hórus)
                  </summary>
                  <pre className="mt-2 whitespace-pre-wrap break-all font-mono text-[11px] text-slate-600 dark:text-slate-400">
                    {horusSendFeedback.rawDetail}
                  </pre>
                </details>
              )}

              <div className="flex justify-end gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
                {!horusSendFeedback.success &&
                  horusSendFeedback.reason === 'missing_id_guid' &&
                  activeCustomer?.id && (
                    <button
                      type="button"
                      disabled={isSyncingGuid}
                      onClick={() => handleSyncCustomerGuid(activeCustomer.id)}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-bold disabled:opacity-50 cursor-pointer"
                    >
                      {isSyncingGuid ? (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      ) : (
                        <RefreshCw className="w-4 h-4" />
                      )}
                      <span>{isSyncingGuid ? 'Buscando ID_GUID...' : 'Buscar ID_GUID no Hórus'}</span>
                    </button>
                  )}
                <button
                  type="button"
                  onClick={() => setHorusSendFeedback(null)}
                  className="px-5 py-2 rounded-xl bg-slate-900 dark:bg-indigo-600 hover:opacity-90 text-white font-bold cursor-pointer"
                >
                  Entendido
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
