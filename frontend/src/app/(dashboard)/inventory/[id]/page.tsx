'use client';

import { useState, useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { motion } from 'framer-motion';
import { 
  Boxes, 
  ArrowLeft, 
  Download, 
  ScanBarcode, 
  Lock, 
  Clock, 
  CheckCircle2, 
  AlertTriangle, 
  Layers, 
  Users, 
  Upload, 
  Loader2, 
  FileSpreadsheet,
  RefreshCw,
  Search,
  Filter,
  QrCode,
  Copy,
  Check,
  ExternalLink,
  ShieldCheck,
  Pencil,
  Edit3,
  Ban,
  Sliders,
  MapPin,
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  KeyRound,
  Trash2,
  Database,
  Building2
} from 'lucide-react';
import { getToken, getUser } from '@/lib/auth';
import { toast } from 'sonner';

interface InventoryDetail {
  id: number;
  company_id: number;
  code: string;
  name: string;
  status: 'EM_ANDAMENTO' | 'AUDITANDO' | 'FINALIZADO' | 'CANCELADO';
  description?: string;
  supervisor_pin?: string;
  total_expected_skus: number;
  total_scanned_items: number;
  total_sessions: number;
  open_sessions: number;
  access_token?: string;
  is_public_access_enabled?: boolean;
  require_third_count?: boolean;
  branch_id?: number | null;
  cod_local_estoque?: string | null;
  branch_name?: string | null;
  created_at: string;
  finalized_at?: string;
}

interface SellerBranchOption {
  id: number;
  nome: string;
  cod_empresa: string;
  cod_filial: string;
  cod_local?: string | null;
  cod_local_estoque: string[];
  active: boolean;
}

interface SessionItem {
  id: number;
  location: string;
  session_type: string;
  round_number: number;
  status: string;
  total_scans: number;
  started_at: string;
  closed_at?: string;
  operator_name: string;
}

interface DiscrepancyItem {
  isbn: string;
  title: string;
  publisher?: string;
  category?: string;
  default_location?: string;
  location: string;
  count_1_qty: number;
  count_2_qty: number;
  count_3_qty?: number;
  difference: number;
  has_divergence: boolean;
  validated_qty: number;
  operator_name?: string;
}

interface SkuSummaryItem {
  isbn: string;
  title: string;
  publisher?: string;
  category?: string;
  default_location?: string;
  locations_list: string[];
  total_count_1: number;
  total_count_2: number;
  total_count_3?: number;
  total_validated_qty: number;
  has_divergence: boolean;
}

export default function InventoryDetailPage() {
  const params = useParams();
  const router = useRouter();
  const inventoryId = params.id as string;
  const user = getUser();
  const companyId = user?.company_id;

  const [inventory, setInventory] = useState<InventoryDetail | null>(null);
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [discrepancies, setDiscrepancies] = useState<DiscrepancyItem[]>([]);
  const [skuSummaries, setSkuSummaries] = useState<SkuSummaryItem[]>([]);
  const [auditSubTab, setAuditSubTab] = useState<'sku_summary' | 'location_detail'>('sku_summary');
  const [activeTab, setActiveTab] = useState<'sessions' | 'discrepancies' | 'upload'>('sessions');
  const [loading, setLoading] = useState(true);
  const [finalizing, setFinalizing] = useState(false);
  const [showFinalizeModal, setShowFinalizeModal] = useState(false);
  const [exportingExcel, setExportingExcel] = useState(false);
  const [showExportModal, setShowExportModal] = useState(false);
  const [exportIncludeUncounted, setExportIncludeUncounted] = useState(false);
  const [exportProgress, setExportProgress] = useState(0);
  const [exportStageText, setExportStageText] = useState('');
  const [exportCompletedInfo, setExportCompletedInfo] = useState<{
    filename: string;
    sizeKb: string;
    blobUrl: string;
  } | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [showShareModal, setShowShareModal] = useState(false);
  const [copiedLink, setCopiedLink] = useState(false);
  const [regeneratingToken, setRegeneratingToken] = useState(false);
  const [togglingThirdCount, setTogglingThirdCount] = useState(false);

  async function handleToggleThirdCount(require: boolean) {
    if (!inventory || !companyId) return;
    setTogglingThirdCount(true);
    try {
      const token = getToken();
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const res = await fetch(`${baseUrl}/companies/${companyId}/inventory/${inventoryId}/toggle-third-count`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`
        },
        body: JSON.stringify({ require_third_count: require })
      });
      if (!res.ok) {
        const err = await res.json();
        toast.error(err.detail || 'Erro ao alterar opção de 3ª contagem.');
        return;
      }
      const updated = await res.json();
      setInventory(updated);
      toast.success(require ? '3ª Contagem ativada para desempates!' : '3ª Contagem desativada.');
    } catch (e: any) {
      console.error(e);
      toast.error('Erro ao conectar com o servidor.');
    } finally {
      setTogglingThirdCount(false);
    }
  }

  // Modal de Edição da Senha do Supervisor (PIN)
  const [showEditPinModal, setShowEditPinModal] = useState(false);
  const [newPinInput, setNewPinInput] = useState('');
  const [showNewPin, setShowNewPin] = useState(false);
  const [submittingPinChange, setSubmittingPinChange] = useState(false);

  // Visibilidade de senhas nos modais e cabeçalho
  const [showHeaderPin, setShowHeaderPin] = useState(false);
  const [showAdjustPin, setShowAdjustPin] = useState(false);
  const [showCancelPassword, setShowCancelPassword] = useState(false);
  const [showSellerPassword, setShowSellerPassword] = useState(false);

  async function handleUpdatePin(e: React.FormEvent) {
    e.preventDefault();
    if (!inventory || !companyId) return;
    const cleanPin = newPinInput.trim();
    if (!cleanPin) {
      toast.error('Informe a nova senha do supervisor.');
      return;
    }
    setSubmittingPinChange(true);
    try {
      const token = getToken();
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const res = await fetch(`${baseUrl}/companies/${companyId}/inventory/${inventoryId}/supervisor-pin`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`
        },
        body: JSON.stringify({ supervisor_pin: cleanPin })
      });
      if (!res.ok) {
        const err = await res.json();
        toast.error(err.detail || 'Erro ao alterar a senha do supervisor.');
        return;
      }
      const updated = await res.json();
      setInventory(updated);
      toast.success('Senha do supervisor (PIN) alterada com sucesso!');
      setShowEditPinModal(false);
    } catch (e: any) {
      console.error(e);
      toast.error('Erro ao conectar com o servidor.');
    } finally {
      setSubmittingPinChange(false);
    }
  }

  // Modal de Status / Cancelamento com Senha de Usuário Seller
  const [showStatusModal, setShowStatusModal] = useState(false);
  const [targetStatus, setTargetStatus] = useState<'EM_ANDAMENTO' | 'AUDITANDO' | 'FINALIZADO' | 'CANCELADO'>('EM_ANDAMENTO');
  const [sellerPassword, setSellerPassword] = useState('');
  const [submittingStatusChange, setSubmittingStatusChange] = useState(false);

  // Upload adicional
  const [extraFile, setExtraFile] = useState<File | null>(null);
  const [uploadingExtra, setUploadingExtra] = useState(false);

  // Horus Direct (Carga de Catálogo em Lotes + Sincronização de Gavetas Pós-Inventário)
  const [horusDirectEnabled, setHorusDirectEnabled] = useState(false);
  const [branches, setBranches] = useState<SellerBranchOption[]>([]);
  const [horusImportBranchId, setHorusImportBranchId] = useState<string>('');
  const [horusImportLocal, setHorusImportLocal] = useState<string>('');
  const [horusImportOnlyStock, setHorusImportOnlyStock] = useState<boolean>(true);
  const [importingHorusCatalog, setImportingHorusCatalog] = useState<boolean>(false);
  const [horusImportProgress, setHorusImportProgress] = useState<{
    status: 'idle' | 'running' | 'completed' | 'error' | 'cancelled';
    phase: string;
    total_items: number;
    processed_items: number;
    with_gaveta_count: number;
    total_expected_skus: number;
    current_batch: number;
    total_batches: number;
    percent: number;
    completed_safely: boolean;
    cancel_requested?: boolean;
    message?: string;
    error_detail?: string | null;
    branch_name?: string;
    cod_local_estoque?: string;
  } | null>(null);
  const [dismissedImportBanner, setDismissedImportBanner] = useState(false);

  // Modal de Sincronização Pós-Inventário (Endereçamento Cronuz + Gavetas Horus)
  const [showSyncAddressesModal, setShowSyncAddressesModal] = useState(false);
  const [syncBranchId, setSyncBranchId] = useState<string>('');
  const [syncLocal, setSyncLocal] = useState<string>('');
  const [syncCronuzFlag, setSyncCronuzFlag] = useState<boolean>(true);
  const [syncHorusFlag, setSyncHorusFlag] = useState<boolean>(true);
  const [syncCronuzMode, setSyncCronuzMode] = useState<'replace_counted' | 'append'>('replace_counted');
  const [syncHorusMode, setSyncHorusMode] = useState<'replace' | 'append'>('replace');
  const [syncingAddresses, setSyncingAddresses] = useState<boolean>(false);
  const [syncAddressesProgress, setSyncAddressesProgress] = useState<{
    status: 'idle' | 'running' | 'completed' | 'error';
    phase?: string;
    percent: number;
    completed_safely: boolean;
    total_skus_counted: number;
    processed_skus: number;
    total_shelf_entries: number;
    branch_name?: string;
    cod_local_estoque?: string | null;
    cronuz_inserted: number;
    cronuz_updated: number;
    cronuz_synced_from_horus: number;
    horus_mode?: string;
    horus_sync?: {
      attempted: boolean;
      mode?: string;
      updated: number;
      inserted: number;
      not_found: number;
      cronuz_synced_from_horus?: number;
      not_found_sample?: string[];
      errors?: string[];
    };
    finished_at?: string | null;
    message?: string;
    error_detail?: string | null;
  } | null>(null);
  const [dismissedSyncBanner, setDismissedSyncBanner] = useState<boolean>(false);

  // Filtros & Paginação High Performance
  const [searchQuery, setSearchQuery] = useState('');
  const [locationFilter, setLocationFilter] = useState('');
  const [sessionSearchQuery, setSessionSearchQuery] = useState('');
  const [sessionStatusFilter, setSessionStatusFilter] = useState<'all' | 'active' | 'canceled'>('all');
  const [onlyDivergent, setOnlyDivergent] = useState(false);
  const [statusFilter, setStatusFilter] = useState<'all' | 'counted' | 'uncounted'>('all');
  const [currentPage, setCurrentPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [includeUncounted, setIncludeUncounted] = useState(false);
  const [loadingSkuSummary, setLoadingSkuSummary] = useState(false);

  useEffect(() => {
    setCurrentPage(1);
  }, [searchQuery, locationFilter, onlyDivergent, statusFilter, auditSubTab]);

  // Modal de Ajuste de Quantidade por SKU
  const [skuAdjustModal, setSkuAdjustModal] = useState<{
    isbn: string;
    title: string;
    current_qty: number;
    locations: string[];
  } | null>(null);
  const [skuAdjustNewQty, setSkuAdjustNewQty] = useState<number>(0);
  const [skuAdjustLocation, setSkuAdjustLocation] = useState<string>('');
  const [submittingSkuAdjust, setSubmittingSkuAdjust] = useState(false);

  // Modal de Confirmacao de Cancelamento / Reativacao com Senha/PIN
  const [cancelModal, setCancelModal] = useState<{
    type: 'session' | 'restore_session' | 'empty_sessions' | 'sku' | 'shelf_item';
    title: string;
    description: string;
    targetId?: number;
    location?: string;
    isbn?: string;
  } | null>(null);
  const [cancelPasswordInput, setCancelPasswordInput] = useState('');
  const [submittingCancel, setSubmittingCancel] = useState(false);

  async function handleExportSessionExcel(sessionId: number, location: string) {
    if (!companyId || !inventoryId) return;
    try {
      const token = getToken();
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      toast.info(`Gerando Excel da prateleira "${location}"...`);
      const res = await fetch(
        `${baseUrl}/companies/${companyId}/inventory/${inventoryId}/sessions/${sessionId}/export-excel`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (!res.ok) throw new Error('Falha ao exportar planilha da prateleira.');
      const blob = await res.blob();
      const safeLoc = (location || 'PRATELEIRA').replace(/[^a-zA-Z0-9_-]/g, '_');
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `Prateleira_${safeLoc}_Sessao_${sessionId}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      toast.success(`Excel da prateleira "${location}" baixado com sucesso!`);
    } catch (err: any) {
      toast.error(err.message || 'Erro ao baixar Excel da prateleira.');
    }
  }

  async function handleConfirmCancelWithPassword(e: React.FormEvent) {
    e.preventDefault();
    if (!cancelModal || !companyId || !inventoryId) return;
    if (!cancelPasswordInput.trim()) {
      toast.error('Digite a senha de login ou PIN do supervisor para confirmar.');
      return;
    }
    setSubmittingCancel(true);
    try {
      const token = getToken();
      const headers = {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`
      };
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const pin_or_password = cancelPasswordInput.trim();

      let url = '';
      let method = 'PUT';
      let body: any = { pin_or_password };

      if (cancelModal.type === 'session' && cancelModal.targetId) {
        url = `${baseUrl}/companies/${companyId}/inventory/${inventoryId}/sessions/${cancelModal.targetId}/cancel`;
        method = 'PUT';
      } else if (cancelModal.type === 'restore_session' && cancelModal.targetId) {
        url = `${baseUrl}/companies/${companyId}/inventory/${inventoryId}/sessions/${cancelModal.targetId}/restore`;
        method = 'PUT';
      } else if (cancelModal.type === 'empty_sessions') {
        url = `${baseUrl}/companies/${companyId}/inventory/${inventoryId}/sessions/empty/cancel`;
        method = 'POST';
      } else if (cancelModal.type === 'sku' && cancelModal.isbn) {
        url = `${baseUrl}/companies/${companyId}/inventory/${inventoryId}/sku/${cancelModal.isbn}/cancel-scans`;
        method = 'POST';
      } else if (cancelModal.type === 'shelf_item' && cancelModal.location && cancelModal.isbn) {
        url = `${baseUrl}/companies/${companyId}/inventory/${inventoryId}/audit-adjust`;
        method = 'POST';
        body = {
          pin: pin_or_password,
          location: cancelModal.location,
          isbn: cancelModal.isbn,
          new_quantity: 0
        };
      }

      const res = await fetch(url, {
        method,
        headers,
        body: JSON.stringify(body)
      });

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Erro ao processar solicitação.');
      }

      const data = await res.json();
      toast.success(data.message || 'Operação realizada com sucesso!');
      setCancelModal(null);
      setCancelPasswordInput('');
      loadData();
    } catch (err: any) {
      toast.error(err.message || 'Falha ao processar solicitação.');
    } finally {
      setSubmittingCancel(false);
    }
  }

  async function handleSaveSkuAdjust(e: React.FormEvent) {
    e.preventDefault();
    if (!skuAdjustModal || !companyId || !inventoryId) return;
    setSubmittingSkuAdjust(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/companies/${companyId}/inventory/${inventoryId}/sku/${skuAdjustModal.isbn}/adjust-quantity`,
        {
          method: 'PUT',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`
          },
          body: JSON.stringify({
            new_quantity: skuAdjustNewQty,
            location: skuAdjustLocation.trim() || (skuAdjustModal.locations[0] || 'AJUSTE-GESTAO')
          })
        }
      );
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Erro ao ajustar quantidade do SKU.');
      }
      const data = await res.json();
      toast.success(data.message || 'Quantidade ajustada com sucesso!');
      setSkuAdjustModal(null);
      loadData();
    } catch (err: any) {
      toast.error(err.message || 'Falha ao ajustar quantidade.');
    } finally {
      setSubmittingSkuAdjust(false);
    }
  }

  async function handleToggleIncludeUncounted(include: boolean) {
    setIncludeUncounted(include);
    setCurrentPage(1);
    if (!companyId || !inventoryId) return;
    setLoadingSkuSummary(true);
    try {
      const token = getToken();
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const res = await fetch(
        `${baseUrl}/companies/${companyId}/inventory/${inventoryId}/sku-summary?include_uncounted=${include}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (res.ok) {
        setSkuSummaries(await res.json());
      }
    } catch (err) {
      toast.error('Erro ao carregar itens da base.');
    } finally {
      setLoadingSkuSummary(false);
    }
  }

  // Modais de Manutenção na Auditoria
  const [adjustItem, setAdjustItem] = useState<{
    location: string;
    isbn: string;
    title: string;
    round_number: number;
    current_qty: number;
  } | null>(null);
  const [adjustPin, setAdjustPin] = useState('');
  const [adjustNewQty, setAdjustNewQty] = useState<number>(0);
  const [submittingAdjust, setSubmittingAdjust] = useState(false);

  const [editProductItem, setEditProductItem] = useState<{
    isbn: string;
    title: string;
    publisher: string;
  } | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editPublisher, setEditPublisher] = useState('');
  const [submittingProductEdit, setSubmittingProductEdit] = useState(false);

  // Modal de Edição / Renomeação de Prateleira
  const [renameLocationModal, setRenameLocationModal] = useState<{
    oldLocation: string;
    sessionId?: number;
    roundNumber?: number;
    isbn?: string;
    productTitle?: string;
  } | null>(null);
  const [newLocationInput, setNewLocationInput] = useState('');
  const [renameScope, setRenameScope] = useState<'all' | 'session' | 'isbn'>('all');
  const [submittingRenameLocation, setSubmittingRenameLocation] = useState(false);

  async function handleRenameLocation(e: React.FormEvent) {
    e.preventDefault();
    if (!renameLocationModal || !companyId || !inventoryId) return;
    const cleanNew = newLocationInput.trim().toUpperCase();
    if (!cleanNew) {
      toast.error('Informe o novo nome da prateleira.');
      return;
    }
    setSubmittingRenameLocation(true);
    try {
      const token = getToken();
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const res = await fetch(`${baseUrl}/companies/${companyId}/inventory/${inventoryId}/rename-location`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`
        },
        body: JSON.stringify({
          old_location: renameLocationModal.oldLocation,
          new_location: cleanNew,
          session_id: renameLocationModal.sessionId,
          isbn: renameLocationModal.isbn,
          scope: renameScope
        })
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Erro ao editar nome da prateleira.');
      }
      const data = await res.json();
      toast.success(data.message || 'Nome da prateleira atualizado com sucesso!');
      setRenameLocationModal(null);
      loadData();
    } catch (err: any) {
      toast.error(err.message || 'Falha ao renomear prateleira.');
    } finally {
      setSubmittingRenameLocation(false);
    }
  }

  function handleCopyLink(url: string) {
    if (typeof navigator !== 'undefined' && navigator.clipboard) {
      navigator.clipboard.writeText(url);
    }
    setCopiedLink(true);
    toast.success('Link do operador copiado com sucesso!');
    setTimeout(() => setCopiedLink(false), 2500);
  }

  async function handleRegenerateToken() {
    if (!companyId || !inventoryId) return;
    if (!window.confirm('Deseja realmente gerar um novo link de acesso? O link anterior deixará de funcionar imediatamente.')) {
      return;
    }
    setRegeneratingToken(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/companies/${companyId}/inventory/${inventoryId}/regenerate-token`,
        {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` }
        }
      );
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Erro ao gerar novo link.');
      }
      const data = await res.json();
      setInventory(prev => prev ? { ...prev, access_token: data.access_token } : null);
      toast.success('Novo link gerado com sucesso!');
    } catch (err: any) {
      toast.error(err.message || 'Falha ao regenerar link.');
    } finally {
      setRegeneratingToken(false);
    }
  }

  async function loadData() {
    if (!companyId || !inventoryId) return;
    try {
      const token = getToken();
      const headers = { Authorization: `Bearer ${token}` };
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

      const [invRes, sessRes, divRes, skuRes, horusRes, importProgRes, syncProgRes] = await Promise.all([
        fetch(`${baseUrl}/companies/${companyId}/inventory/${inventoryId}`, { headers }),
        fetch(`${baseUrl}/companies/${companyId}/inventory/${inventoryId}/sessions-list`, { headers }),
        fetch(`${baseUrl}/companies/${companyId}/inventory/${inventoryId}/discrepancies`, { headers }),
        fetch(`${baseUrl}/companies/${companyId}/inventory/${inventoryId}/sku-summary`, { headers }),
        fetch(`${baseUrl}/companies/${companyId}/inventory/horus-direct/status`, { headers }),
        fetch(`${baseUrl}/companies/${companyId}/inventory/${inventoryId}/import-horus-direct/status`, { headers }),
        fetch(`${baseUrl}/companies/${companyId}/inventory/${inventoryId}/sync-addresses-progress`, { headers }),
      ]);

      let loadedInv: InventoryDetail | null = null;
      if (invRes.ok) {
        loadedInv = await invRes.json();
        setInventory(loadedInv);
      }
      if (sessRes.ok) setSessions(await sessRes.json());
      if (divRes.ok) setDiscrepancies(await divRes.json());
      if (skuRes.ok) setSkuSummaries(await skuRes.json());

      if (importProgRes.ok) {
        const progData = await importProgRes.json();
        if (progData && progData.status && progData.status !== 'idle') {
          setHorusImportProgress(progData);
          if (progData.status === 'running') {
            setDismissedImportBanner(false);
          }
        }
      }

      if (syncProgRes.ok) {
        const syncProgData = await syncProgRes.json();
        if (syncProgData && syncProgData.status && syncProgData.status !== 'idle') {
          setSyncAddressesProgress(syncProgData);
          if (syncProgData.status === 'running') {
            setDismissedSyncBanner(false);
          }
        }
      }

      if (horusRes.ok) {
        const hData = await horusRes.json();
        const enabled = Boolean(hData.horus_sql_enabled);
        setHorusDirectEnabled(enabled);
        setSyncHorusFlag(enabled);
        const brList: SellerBranchOption[] = hData.branches || [];
        setBranches(brList);

        const defaultBranchId = loadedInv?.branch_id
          ? String(loadedInv.branch_id)
          : brList.length > 0
          ? String(brList[0].id)
          : '';
        const matchedBranch = brList.find((b) => String(b.id) === defaultBranchId) || brList[0];
        const defaultLoc =
          loadedInv?.cod_local_estoque ||
          matchedBranch?.cod_local_estoque?.[0] ||
          matchedBranch?.cod_local ||
          '';

        if (!horusImportBranchId && defaultBranchId) setHorusImportBranchId(defaultBranchId);
        if (!horusImportLocal && defaultLoc) setHorusImportLocal(defaultLoc);
        if (!syncBranchId && defaultBranchId) setSyncBranchId(defaultBranchId);
        if (!syncLocal && defaultLoc) setSyncLocal(defaultLoc);
      }
    } catch (err) {
      toast.error('Erro ao carregar dados do inventário.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadData();
  }, [companyId, inventoryId]);

  // Polling em tempo real da barra de carregamento da carga em lotes Horus Direct
  useEffect(() => {
    if (!companyId || !inventoryId) return;
    if (!horusImportProgress || horusImportProgress.status !== 'running') return;

    let cancelled = false;
    const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

    const timer = setInterval(async () => {
      try {
        const token = getToken();
        const res = await fetch(
          `${baseUrl}/companies/${companyId}/inventory/${inventoryId}/import-horus-direct/status`,
          { headers: { Authorization: `Bearer ${token}` } }
        );
        if (!res.ok || cancelled) return;
        const prog = await res.json();
        setHorusImportProgress(prog);

        if (prog.status === 'completed') {
          toast.success(prog.message || 'Carga concluída com 100% de segurança!');
          loadData();
        } else if (prog.status === 'error') {
          toast.error(prog.error_detail || prog.message || 'Erro durante a carga em lotes.');
          loadData();
        } else if (prog.status === 'cancelled') {
          toast.info(prog.message || 'Carga interrompida com segurança.');
          loadData();
        }
      } catch {
        // Mantém polling ativo em caso de oscilação momentânea de rede
      }
    }, 1200);

    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [companyId, inventoryId, horusImportProgress?.status]);

  // Polling em tempo real da barra de progresso da atualização de Endereçamento & Gavetas Horus
  useEffect(() => {
    if (!companyId || !inventoryId) return;
    if (!syncAddressesProgress || syncAddressesProgress.status !== 'running') return;

    let cancelled = false;
    const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

    const timer = setInterval(async () => {
      try {
        const token = getToken();
        const res = await fetch(
          `${baseUrl}/companies/${companyId}/inventory/${inventoryId}/sync-addresses-progress`,
          { headers: { Authorization: `Bearer ${token}` } }
        );
        if (!res.ok || cancelled) return;
        const prog = await res.json();
        setSyncAddressesProgress(prog);

        if (prog.status === 'completed') {
          toast.success(prog.message || 'Atualização de Endereços & Gavetas 100% concluída com segurança!');
          loadData();
        } else if (prog.status === 'error') {
          toast.error(prog.error_detail || prog.message || 'Falha durante a atualização de gavetas.');
        }
      } catch {
        // Mantém polling ativo em caso de oscilação momentânea de rede (sem Failed to fetch falso!)
      }
    }, 1200);

    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [companyId, inventoryId, syncAddressesProgress?.status]);

  async function handleUpdateStatus(e: React.FormEvent) {
    e.preventDefault();
    if (!companyId || !inventoryId) return;
    if (!sellerPassword.trim()) {
      toast.error('Digite a sua senha de usuário logado para confirmar.');
      return;
    }
    setSubmittingStatusChange(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/companies/${companyId}/inventory/${inventoryId}/status`,
        {
          method: 'PUT',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`
          },
          body: JSON.stringify({
            status: targetStatus,
            password: sellerPassword.trim()
          })
        }
      );

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Erro ao alterar status.');
      }

      const data = await res.json();
      toast.success(data.message || 'Status do inventário alterado com sucesso!');
      setShowStatusModal(false);
      setSellerPassword('');
      loadData();
    } catch (err: any) {
      toast.error(err.message || 'Falha ao alterar status.');
    } finally {
      setSubmittingStatusChange(false);
    }
  }

  async function handleImportHorusCatalog(e: React.FormEvent) {
    e.preventDefault();
    if (!companyId || !inventoryId) return;
    if (!horusImportBranchId) {
      toast.error('Selecione a Filial para iniciar a carga.');
      return;
    }
    if (!horusImportLocal.trim()) {
      toast.error('Informe o Local de Estoque da filial.');
      return;
    }
    setImportingHorusCatalog(true);
    setDismissedImportBanner(false);
    try {
      const token = getToken();
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const res = await fetch(`${baseUrl}/companies/${companyId}/inventory/${inventoryId}/import-horus-direct`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          branch_id: Number(horusImportBranchId),
          cod_local_estoque: horusImportLocal.trim(),
          only_with_stock: horusImportOnlyStock,
        }),
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Erro ao iniciar carga de produtos.');
      }
      const data = await res.json();
      if (data.progress) {
        setHorusImportProgress(data.progress);
      }
      toast.info(data.message || 'Carga segura em lotes iniciada!');
    } catch (err: any) {
      toast.error(err.message || 'Falha ao iniciar carga.');
    } finally {
      setImportingHorusCatalog(false);
    }
  }

  async function handleCancelHorusImport() {
    if (!companyId || !inventoryId) return;
    try {
      const token = getToken();
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const res = await fetch(
        `${baseUrl}/companies/${companyId}/inventory/${inventoryId}/import-horus-direct/cancel`,
        {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
        }
      );
      if (res.ok) {
        const data = await res.json();
        if (data.progress) setHorusImportProgress(data.progress);
        toast.info('Interrupção segura solicitada. Aguardando fechamento do lote atual...');
      }
    } catch {
      toast.error('Não foi possível solicitar o cancelamento.');
    }
  }

  async function handleSyncInventoryAddresses(e: React.FormEvent) {
    e.preventDefault();
    if (!companyId || !inventoryId) return;
    if (!syncBranchId) {
      toast.error('Selecione a Filial de destino.');
      return;
    }
    if (!syncCronuzFlag && !syncHorusFlag) {
      toast.error('Selecione ao menos um destino (Cronuz e/ou Horus Direct).');
      return;
    }
    if (syncHorusFlag && !syncLocal.trim()) {
      toast.error('Selecione ou informe o Local de Estoque para atualizar as gavetas no Horus.');
      return;
    }
    setSyncingAddresses(true);
    setDismissedSyncBanner(false);
    try {
      const token = getToken();
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const res = await fetch(`${baseUrl}/companies/${companyId}/inventory/${inventoryId}/sync-addresses`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          branch_id: Number(syncBranchId),
          cod_local_estoque: syncLocal.trim() || null,
          sync_cronuz: syncCronuzFlag,
          sync_horus: syncHorusFlag && horusDirectEnabled,
          cronuz_mode: syncCronuzMode,
          horus_mode: syncHorusMode,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Erro ao iniciar atualização de prateleiras e gavetas.');
      }
      const data = await res.json();
      if (data.progress) {
        setSyncAddressesProgress(data.progress);
      }
      toast.info(data.message || 'Atualização segura em lotes iniciada! Acompanhe na barra de progresso.');
    } catch (err: any) {
      toast.error(err.message || 'Falha ao iniciar atualização de prateleiras/gavetas.');
    } finally {
      setSyncingAddresses(false);
    }
  }

  async function handleFinalize() {
    if (!companyId || !inventoryId) return;
    setFinalizing(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/companies/${companyId}/inventory/${inventoryId}/finalize`,
        {
          method: 'PUT',
          headers: { Authorization: `Bearer ${token}` }
        }
      );

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Erro ao finalizar inventário.');
      }

      toast.success('Inventário finalizado com sucesso! Trava de segurança ativada.');
      setShowFinalizeModal(false);
      loadData();
    } catch (err: any) {
      toast.error(err.message || 'Falha ao finalizar inventário.');
    } finally {
      setFinalizing(false);
    }
  }

  async function handleAdjustQuantity(e: React.FormEvent) {
    e.preventDefault();
    if (!adjustItem || !companyId || !inventoryId) return;
    if (!adjustPin.trim()) {
      toast.error('Digite a senha do supervisor.');
      return;
    }
    setSubmittingAdjust(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/companies/${companyId}/inventory/${inventoryId}/audit-adjust`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`
          },
          body: JSON.stringify({
            pin: adjustPin.trim(),
            location: adjustItem.location,
            isbn: adjustItem.isbn,
            round_number: adjustItem.round_number,
            new_quantity: adjustNewQty
          })
        }
      );

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Erro ao ajustar quantidade.');
      }

      const data = await res.json();
      toast.success(data.message || 'Quantidade ajustada com sucesso!');
      setAdjustItem(null);
      setAdjustPin('');
      loadData();
    } catch (err: any) {
      toast.error(err.message || 'Falha ao ajustar quantidade.');
    } finally {
      setSubmittingAdjust(false);
    }
  }

  async function handleUpdateProduct(e: React.FormEvent) {
    e.preventDefault();
    if (!editProductItem || !companyId || !inventoryId) return;
    setSubmittingProductEdit(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/companies/${companyId}/inventory/${inventoryId}/items/${editProductItem.isbn}`,
        {
          method: 'PUT',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`
          },
          body: JSON.stringify({
            title: editTitle.trim(),
            publisher: editPublisher.trim()
          })
        }
      );

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Erro ao atualizar produto.');
      }

      const data = await res.json();
      toast.success(data.message || 'Produto atualizado com sucesso!');
      setEditProductItem(null);
      loadData();
    } catch (err: any) {
      toast.error(err.message || 'Falha ao atualizar produto.');
    } finally {
      setSubmittingProductEdit(false);
    }
  }

  async function handleExportExcel(includeUncountedFlag = exportIncludeUncounted) {
    if (!companyId || !inventoryId) return;
    setExportingExcel(true);
    setExportError(null);
    setExportCompletedInfo(null);
    setExportProgress(10);
    setExportStageText('Conectando ao servidor e consolidando leituras por prateleira...');

    const progressTimer = setInterval(() => {
      setExportProgress((prev) => {
        if (prev < 65) {
          const next = prev + (includeUncountedFlag ? 3 : 12);
          if (next >= 35 && next < 60) {
            setExportStageText('Montando as 5 abas da planilha Excel (.xlsx)...');
          }
          return Math.min(65, next);
        }
        return prev;
      });
    }, 350);

    try {
      const token = getToken();
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const res = await fetch(
        `${baseUrl}/companies/${companyId}/inventory/${inventoryId}/export-excel?include_uncounted=${includeUncountedFlag}`,
        {
          headers: { Authorization: `Bearer ${token}` }
        }
      );

      clearInterval(progressTimer);

      if (!res.ok) {
        let detail = 'Erro ao gerar planilha no servidor.';
        try {
          const errJson = await res.json();
          if (errJson?.detail) detail = errJson.detail;
        } catch {}
        throw new Error(detail);
      }

      setExportProgress(70);
      setExportStageText('Transferindo arquivo Excel para o seu computador...');

      const contentLength = Number(res.headers.get('Content-Length') || 0);
      let blob: Blob;

      if (res.body && contentLength > 0) {
        const reader = res.body.getReader();
        const chunks: Uint8Array[] = [];
        let receivedLength = 0;

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          if (value) {
            chunks.push(value);
            receivedLength += value.length;
            const pct = 70 + Math.round((receivedLength / contentLength) * 28);
            setExportProgress(Math.min(98, pct));
            const kb = (receivedLength / 1024).toFixed(0);
            const totalKb = (contentLength / 1024).toFixed(0);
            setExportStageText(`Baixando arquivo Excel (${kb} KB de ${totalKb} KB)...`);
          }
        }
        blob = new Blob(chunks as BlobPart[], {
          type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        });
      } else {
        blob = await res.blob();
      }

      const filename = `Relatorio_Inventario_${inventory?.code || inventoryId}_${includeUncountedFlag ? 'COMPLETO' : 'CONTADOS'}.xlsx`;
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();

      const sizeKb = blob.size > 1024 * 1024
        ? `${(blob.size / (1024 * 1024)).toFixed(2)} MB`
        : `${Math.max(1, Math.round(blob.size / 1024))} KB`;

      setExportProgress(100);
      setExportStageText('Relatório 100% gerado e baixado com segurança!');
      setExportCompletedInfo({
        filename,
        sizeKb,
        blobUrl: url
      });
      toast.success('Relatório Excel exportado e baixado com sucesso!');
    } catch (err: any) {
      clearInterval(progressTimer);
      setExportError(err.message || 'Falha ao exportar relatório.');
      toast.error(err.message || 'Falha ao exportar relatório.');
    } finally {
      setExportingExcel(false);
    }
  }

  async function handleUploadExtra(e: React.FormEvent) {
    e.preventDefault();
    if (!extraFile || !companyId || !inventoryId) return;
    setUploadingExtra(true);
    try {
      const token = getToken();
      const formData = new FormData();
      formData.append('file', extraFile);

      const res = await fetch(
        `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/companies/${companyId}/inventory/${inventoryId}/upload-sheet`,
        {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
          body: formData
        }
      );

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Erro no upload.');
      }

      const data = await res.json();
      toast.success(data.message || 'Itens adicionados com sucesso!');
      setExtraFile(null);
      loadData();
      setActiveTab('sessions');
    } catch (err: any) {
      toast.error(err.message || 'Erro ao processar planilha.');
    } finally {
      setUploadingExtra(false);
    }
  }

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center h-64 gap-3">
        <Loader2 className="h-8 w-8 animate-spin text-teal-600" />
        <p className="text-sm text-slate-500">Carregando painel do inventário...</p>
      </div>
    );
  }

  if (!inventory) {
    return (
      <div className="p-8 text-center">
        <p className="text-slate-500">Inventário não encontrado.</p>
        <Link href="/inventory" className="text-teal-600 underline text-sm mt-2 inline-block">
          Voltar para listagem
        </Link>
      </div>
    );
  }

  const isEmAndamento = inventory.status === 'EM_ANDAMENTO';
  const totalDivergences = discrepancies.filter(d => d.has_divergence).length;

  return (
    <div className="p-4 sm:p-8 space-y-6 max-w-7xl mx-auto">
      {/* Voltar */}
      <Link
        href="/inventory"
        className="inline-flex items-center gap-2 text-sm text-slate-500 hover:text-slate-900 dark:hover:text-white transition-colors"
      >
        <ArrowLeft className="h-4 w-4" />
        Voltar para todos os inventários
      </Link>

      {/* Header Principal */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 p-6 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
        <div className="space-y-1">
          <div className="flex items-center gap-2.5 flex-wrap">
            <span className="font-mono text-xs font-bold text-teal-600 dark:text-teal-400 bg-teal-500/10 px-2.5 py-1 rounded-md">
              {inventory.code}
            </span>
            <span className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold ${
              inventory.status === 'EM_ANDAMENTO' 
                ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20'
                : inventory.status === 'AUDITANDO'
                ? 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20'
                : inventory.status === 'CANCELADO'
                ? 'bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20'
                : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700'
            }`}>
              {inventory.status === 'EM_ANDAMENTO' && <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />}
              {inventory.status === 'EM_ANDAMENTO' ? 'Em Andamento' : inventory.status === 'AUDITANDO' ? 'Auditando' : inventory.status === 'CANCELADO' ? 'Cancelado' : 'Finalizado'}
            </span>
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-bold bg-amber-500/10 text-amber-600 border border-amber-500/20" title="Senha de Supervisor para manutenções na contagem">
              <ShieldCheck className="h-3.5 w-3.5" />
              PIN Supervisor: {showHeaderPin ? (inventory.supervisor_pin || '1234') : '••••'}
              <button
                type="button"
                onClick={() => setShowHeaderPin(!showHeaderPin)}
                className="ml-1 p-0.5 rounded hover:bg-amber-500/20 transition-colors"
                title={showHeaderPin ? "Ocultar PIN" : "Mostrar PIN"}
              >
                {showHeaderPin ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
              </button>
              <button
                type="button"
                onClick={() => {
                  setNewPinInput(inventory.supervisor_pin || '1234');
                  setShowEditPinModal(true);
                }}
                className="p-0.5 rounded hover:bg-amber-500/20 transition-colors"
                title="Alterar PIN do Supervisor"
              >
                <Pencil className="h-3 w-3" />
              </button>
            </span>
            {inventory.branch_name && (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border border-indigo-500/20">
                <Building2 className="h-3.5 w-3.5" />
                {inventory.branch_name}
                {inventory.cod_local_estoque ? ` · Local ${inventory.cod_local_estoque}` : ''}
              </span>
            )}
          </div>

          <h1 className="text-2xl font-bold text-slate-900 dark:text-white mt-1">
            {inventory.name}
          </h1>

          {inventory.description && (
            <p className="text-sm text-slate-500 dark:text-slate-400 max-w-2xl">
              {inventory.description}
            </p>
          )}
        </div>

        {/* Botões de Ação */}
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            onClick={loadData}
            title="Recarregar dados"
            className="p-2.5 rounded-xl border border-slate-200 dark:border-slate-800 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-600 dark:text-slate-300 transition-colors"
          >
            <RefreshCw className="h-4 w-4" />
          </button>

          <button
            onClick={() => {
              setExportError(null);
              setExportCompletedInfo(null);
              setExportProgress(0);
              setShowExportModal(true);
            }}
            disabled={exportingExcel}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-800 dark:text-slate-200 text-sm font-semibold shadow-sm transition-colors disabled:opacity-50"
          >
            {exportingExcel ? <Loader2 className="h-4 w-4 animate-spin text-teal-600" /> : <Download className="h-4 w-4 text-teal-600" />}
            Exportar Excel
          </button>

          <button
            onClick={() => {
              setTargetStatus(inventory.status);
              setSellerPassword('');
              setShowStatusModal(true);
            }}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-300 text-sm font-semibold shadow-sm transition-colors"
          >
            <Sliders className="h-4 w-4 text-amber-600 dark:text-amber-400" />
            Alterar Status / Cancelar
          </button>

          {isEmAndamento ? (
            <>
              {inventory.access_token && (
                <button
                  onClick={() => setShowShareModal(true)}
                  className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl border border-teal-500/30 bg-teal-500/10 hover:bg-teal-500/20 text-teal-700 dark:text-teal-300 text-sm font-semibold shadow-sm transition-colors"
                >
                  <QrCode className="h-4 w-4 text-teal-600 dark:text-teal-400" />
                  Link & QR Code Mobile
                </button>
              )}

              {horusImportProgress?.status === 'running' ? (
                <button
                  type="button"
                  disabled
                  className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/30 text-sm font-bold cursor-not-allowed"
                  title="Aguarde a conclusão 100% segura da carga de produtos antes de iniciar a contagem"
                >
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Aguardando Carga ({horusImportProgress.percent.toFixed(0)}%)
                </button>
              ) : (
                <Link
                  href={`/inventory/${inventory.id}/count`}
                  className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-sm font-bold shadow-sm transition-colors"
                >
                  <ScanBarcode className="h-4 w-4" />
                  Iniciar Bipagem / Contagem
                </Link>
              )}
            </>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              {(inventory.status === 'FINALIZADO' || inventory.status === 'AUDITANDO') && (
                <button
                  type="button"
                  onClick={() => {
                    setShowSyncAddressesModal(true);
                  }}
                  className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-bold shadow-sm transition-colors"
                  title="Atualizar Endereçamento Cronuz e subir Gavetas ao Horus"
                >
                  {syncAddressesProgress?.status === 'running' ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Atualizando Gavetas ({Number(syncAddressesProgress.percent || 0).toFixed(0)}%)...
                    </>
                  ) : (
                    <>
                      <MapPin className="h-4 w-4" />
                      {horusDirectEnabled ? 'Atualizar Endereços & Gavetas Horus' : 'Atualizar Endereçamento'}
                    </>
                  )}
                </button>
              )}
              <div className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-500 text-xs font-semibold border border-slate-200 dark:border-slate-700">
                <Lock className="h-3.5 w-3.5" />
                Contagem Bloqueada ({inventory.status})
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Barra de Progresso & Fechamento Seguro da Atualização de Endereçamento & Gavetas Horus */}
      {syncAddressesProgress &&
        syncAddressesProgress.status !== 'idle' &&
        (syncAddressesProgress.status === 'running' || !dismissedSyncBanner) && (
          <div
            className={`rounded-2xl border p-4 sm:p-5 shadow-sm space-y-3 ${
              syncAddressesProgress.status === 'running'
                ? 'border-indigo-300 dark:border-indigo-700 bg-indigo-50/60 dark:bg-indigo-950/30'
                : syncAddressesProgress.status === 'completed' && syncAddressesProgress.completed_safely
                ? 'border-emerald-300 dark:border-emerald-700 bg-emerald-50/70 dark:bg-emerald-950/30'
                : 'border-rose-300 dark:border-rose-700 bg-rose-50/70 dark:bg-rose-950/30'
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                {syncAddressesProgress.status === 'running' ? (
                  <Loader2 className="h-5 w-5 animate-spin text-indigo-600 dark:text-indigo-400 shrink-0" />
                ) : syncAddressesProgress.status === 'completed' && syncAddressesProgress.completed_safely ? (
                  <CheckCircle2 className="h-5 w-5 text-emerald-600 dark:text-emerald-400 shrink-0" />
                ) : (
                  <AlertTriangle className="h-5 w-5 text-rose-600 dark:text-rose-400 shrink-0" />
                )}
                <div>
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                    {syncAddressesProgress.status === 'running'
                      ? 'Atualizando Endereços & Gavetas Horus (Em Lotes Seguros)'
                      : syncAddressesProgress.status === 'completed' && syncAddressesProgress.completed_safely
                      ? 'Endereços & Gavetas 100% Atualizados com Segurança'
                      : 'Falha na Atualização de Endereços & Gavetas'}
                  </h3>
                  <p className="text-xs text-slate-600 dark:text-slate-300 mt-0.5">
                    {syncAddressesProgress.message}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2">
                <span className="font-mono text-sm font-bold text-slate-900 dark:text-white">
                  {Number(syncAddressesProgress.percent || 0).toFixed(1)}%
                </span>
                <button
                  type="button"
                  onClick={() => setShowSyncAddressesModal(true)}
                  className="px-3 py-1.5 rounded-lg border border-indigo-300 dark:border-indigo-700 bg-white dark:bg-slate-900 text-indigo-700 dark:text-indigo-300 text-xs font-bold hover:bg-indigo-50"
                >
                  Detalhes
                </button>
                {syncAddressesProgress.status !== 'running' && (
                  <button
                    type="button"
                    onClick={() => setDismissedSyncBanner(true)}
                    className="p-1 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-white"
                    title="Fechar aviso"
                  >
                    ✕
                  </button>
                )}
              </div>
            </div>

            <div className="w-full h-3 rounded-full bg-slate-200/90 dark:bg-slate-800 overflow-hidden">
              <div
                className={`h-full rounded-full transition-all duration-300 ${
                  syncAddressesProgress.status === 'completed' && syncAddressesProgress.completed_safely
                    ? 'bg-emerald-500'
                    : syncAddressesProgress.status === 'error'
                    ? 'bg-rose-500'
                    : 'bg-indigo-600'
                }`}
                style={{ width: `${Math.min(100, Math.max(2, Number(syncAddressesProgress.percent || 0)))}%` }}
              />
            </div>

            <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-slate-600 dark:text-slate-300">
              <span>
                SKUs: <strong>{(syncAddressesProgress.processed_skus || 0).toLocaleString('pt-BR')}</strong> /{' '}
                <strong>{(syncAddressesProgress.total_skus_counted || 0).toLocaleString('pt-BR')}</strong>
              </span>
              {syncAddressesProgress.horus_sync?.attempted && (
                <span>
                  Horus: <strong>{(syncAddressesProgress.horus_sync.updated || 0).toLocaleString('pt-BR')}</strong> atualizados ·{' '}
                  <strong>{(syncAddressesProgress.horus_sync.inserted || 0).toLocaleString('pt-BR')}</strong> criados ·{' '}
                  <strong>{(syncAddressesProgress.horus_sync.not_found || 0).toLocaleString('pt-BR')}</strong> não encontrados
                </span>
              )}
              <span>
                Cronuz: <strong>{(syncAddressesProgress.cronuz_inserted || 0).toLocaleString('pt-BR')}</strong> inseridos ·{' '}
                <strong>{(syncAddressesProgress.cronuz_updated || 0).toLocaleString('pt-BR')}</strong> atualizados
              </span>
            </div>
          </div>
        )}

      {/* Barra de Progresso & Fechamento Seguro da Carga em Lotes */}
      {horusImportProgress &&
        horusImportProgress.status !== 'idle' &&
        (horusImportProgress.status === 'running' || !dismissedImportBanner) && (
          <div
            className={`rounded-2xl border p-4 sm:p-5 shadow-sm space-y-3 ${
              horusImportProgress.status === 'running'
                ? 'border-indigo-300 dark:border-indigo-700 bg-indigo-50/60 dark:bg-indigo-950/30'
                : horusImportProgress.status === 'completed' && horusImportProgress.completed_safely
                ? 'border-emerald-300 dark:border-emerald-700 bg-emerald-50/70 dark:bg-emerald-950/30'
                : horusImportProgress.status === 'cancelled'
                ? 'border-amber-300 dark:border-amber-700 bg-amber-50/70 dark:bg-amber-950/30'
                : 'border-rose-300 dark:border-rose-700 bg-rose-50/70 dark:bg-rose-950/30'
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                {horusImportProgress.status === 'running' ? (
                  <Loader2 className="h-5 w-5 animate-spin text-indigo-600 dark:text-indigo-400 shrink-0" />
                ) : horusImportProgress.status === 'completed' && horusImportProgress.completed_safely ? (
                  <CheckCircle2 className="h-5 w-5 text-emerald-600 dark:text-emerald-400 shrink-0" />
                ) : (
                  <AlertTriangle className="h-5 w-5 text-rose-600 dark:text-rose-400 shrink-0" />
                )}
                <div>
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                    {horusImportProgress.status === 'running'
                      ? 'Carga de Produtos em Andamento (Em Lotes Seguros)'
                      : horusImportProgress.status === 'completed' && horusImportProgress.completed_safely
                      ? 'Carga Concluída com 100% de Segurança'
                      : horusImportProgress.status === 'cancelled'
                      ? 'Carga Interrompida com Segurança'
                      : 'Falha na Carga de Produtos'}
                  </h3>
                  <p className="text-xs text-slate-600 dark:text-slate-300 mt-0.5">
                    {horusImportProgress.message ||
                      (horusImportProgress.status === 'running'
                        ? 'Processando lotes de produtos...'
                        : '')}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2">
                <span className="font-mono text-sm font-bold text-slate-900 dark:text-white">
                  {Number(horusImportProgress.percent || 0).toFixed(1)}%
                </span>
                {horusImportProgress.status === 'running' ? (
                  <button
                    type="button"
                    onClick={handleCancelHorusImport}
                    disabled={horusImportProgress.cancel_requested}
                    className="px-3 py-1.5 rounded-lg border border-rose-300 dark:border-rose-700 bg-white dark:bg-slate-900 text-rose-600 dark:text-rose-400 text-xs font-bold hover:bg-rose-50 disabled:opacity-50"
                  >
                    {horusImportProgress.cancel_requested ? 'Interrompendo...' : 'Interromper'}
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => setDismissedImportBanner(true)}
                    className="p-1 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-white"
                    title="Fechar aviso"
                  >
                    ✕
                  </button>
                )}
              </div>
            </div>

            {/* Barra de Progresso Real */}
            <div className="w-full h-3 rounded-full bg-slate-200/90 dark:bg-slate-800 overflow-hidden">
              <div
                className={`h-full rounded-full transition-all duration-300 ${
                  horusImportProgress.status === 'completed' && horusImportProgress.completed_safely
                    ? 'bg-emerald-500'
                    : horusImportProgress.status === 'error'
                    ? 'bg-rose-500'
                    : horusImportProgress.status === 'cancelled'
                    ? 'bg-amber-500'
                    : 'bg-indigo-600'
                }`}
                style={{ width: `${Math.min(100, Math.max(2, Number(horusImportProgress.percent || 0)))}%` }}
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600 dark:text-slate-300">
              <div className="flex flex-wrap items-center gap-3">
                <span>
                  Lote:{' '}
                  <strong>
                    {horusImportProgress.current_batch} / {horusImportProgress.total_batches}
                  </strong>
                </span>
                <span>
                  Produtos lidos:{' '}
                  <strong>
                    {(horusImportProgress.processed_items || 0).toLocaleString('pt-BR')} /{' '}
                    {(horusImportProgress.total_items || 0).toLocaleString('pt-BR')}
                  </strong>
                </span>
                <span>
                  Com gaveta:{' '}
                  <strong>{(horusImportProgress.with_gaveta_count || 0).toLocaleString('pt-BR')}</strong>
                </span>
              </div>

              {horusImportProgress.status === 'running' && (
                <span className="font-semibold text-indigo-700 dark:text-indigo-300">
                  Aguarde o fechamento em 100% antes de iniciar a contagem
                </span>
              )}
            </div>

            {horusImportProgress.error_detail && (
              <div className="p-2.5 rounded-xl bg-rose-100/80 dark:bg-rose-950/60 border border-rose-200 dark:border-rose-800 text-xs text-rose-800 dark:text-rose-200 font-mono">
                {horusImportProgress.error_detail}
              </div>
            )}
          </div>
        )}

      {/* KPI Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        <div className="p-4 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">SKUs na Base</span>
          <p className="text-2xl font-bold text-slate-900 dark:text-white mt-1">
            {inventory.total_expected_skus.toLocaleString('pt-BR')}
          </p>
        </div>

        <div className="p-4 rounded-2xl border border-teal-100 dark:border-teal-500/20 bg-teal-50/40 dark:bg-teal-950/20 shadow-sm">
          <span className="text-xs font-semibold uppercase tracking-wider text-teal-600 dark:text-teal-400">Total Bipado</span>
          <p className="text-2xl font-bold text-teal-900 dark:text-teal-200 mt-1">
            {inventory.total_scanned_items.toLocaleString('pt-BR')}
          </p>
        </div>

        <div className="p-4 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">Sessões / Prateleiras</span>
          <p className="text-2xl font-bold text-slate-900 dark:text-white mt-1">
            {inventory.total_sessions}{' '}
            <span className="text-xs font-normal text-slate-400">({inventory.open_sessions} ativas)</span>
          </p>
        </div>

        <div className="p-4 rounded-2xl border border-amber-100 dark:border-amber-500/20 bg-amber-50/40 dark:bg-amber-950/20 shadow-sm">
          <span className="text-xs font-semibold uppercase tracking-wider text-amber-600 dark:text-amber-400">Divergências</span>
          <p className="text-2xl font-bold text-amber-900 dark:text-amber-200 mt-1">
            {totalDivergences}
          </p>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex border-b border-slate-200 dark:border-slate-800 gap-6 text-sm font-semibold">
        <button
          onClick={() => setActiveTab('sessions')}
          className={`pb-3 border-b-2 transition-colors flex items-center gap-2 ${
            activeTab === 'sessions'
              ? 'border-teal-600 text-teal-600 dark:text-teal-400'
              : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
          }`}
        >
          <Layers className="h-4 w-4" />
          Sessões e Prateleiras ({sessions.length})
        </button>

        <button
          onClick={() => setActiveTab('discrepancies')}
          className={`pb-3 border-b-2 transition-colors flex items-center gap-2 ${
            activeTab === 'discrepancies'
              ? 'border-teal-600 text-teal-600 dark:text-teal-400'
              : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
          }`}
        >
          <AlertTriangle className="h-4 w-4" />
          Auditoria & Divergências ({totalDivergences})
        </button>

        {isEmAndamento && (
          <button
            onClick={() => setActiveTab('upload')}
            className={`pb-3 border-b-2 transition-colors flex items-center gap-2 ${
              activeTab === 'upload'
                ? 'border-teal-600 text-teal-600 dark:text-teal-400'
                : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
            }`}
          >
            <Upload className="h-4 w-4" />
            Carga de Produtos
          </button>
        )}
      </div>

      {/* Conteúdo da Tab 1: Sessões */}
      {activeTab === 'sessions' && (() => {
        const filteredSessions = sessions.filter((sess) => {
          if (sessionStatusFilter === 'active' && sess.status === 'CANCELADA') return false;
          if (sessionStatusFilter === 'canceled' && sess.status !== 'CANCELADA') return false;
          if (!sessionSearchQuery.trim()) return true;
          const q = sessionSearchQuery.trim().toLowerCase();
          return (
            sess.location.toLowerCase().includes(q) ||
            (sess.operator_name && sess.operator_name.toLowerCase().includes(q)) ||
            String(sess.id).includes(q)
          );
        });

        return (
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm overflow-hidden">
          <div className="p-4 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="font-bold text-slate-800 dark:text-slate-200 text-sm">
                Histórico de Sessões por Prateleira / Bancada
              </h3>
              <span className="text-xs text-slate-400">
                Exibindo {filteredSessions.length} de {sessions.length} sessões registradas
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="relative w-full sm:w-64">
                <MapPin className="h-3.5 w-3.5 absolute left-3 top-2.5 text-teal-600 dark:text-teal-400" />
                <input
                  type="text"
                  placeholder="Filtrar por bancada/prateleira ou operador..."
                  value={sessionSearchQuery}
                  onChange={(e) => setSessionSearchQuery(e.target.value)}
                  className="w-full pl-8 pr-7 py-1.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent text-slate-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-teal-500"
                />
                {sessionSearchQuery && (
                  <button
                    type="button"
                    onClick={() => setSessionSearchQuery('')}
                    className="absolute right-2 top-2 text-xs text-slate-400 hover:text-slate-600"
                    title="Limpar filtro"
                  >
                    ✕
                  </button>
                )}
              </div>

              <select
                value={sessionStatusFilter}
                onChange={(e: any) => setSessionStatusFilter(e.target.value)}
                className="px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-200 dark:border-slate-700 bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 focus:outline-none"
              >
                <option value="all">Todas as Prateleiras</option>
                <option value="active">Apenas Ativas (Concluídas / Abertas)</option>
                <option value="canceled">Apenas Canceladas</option>
              </select>

              <button
                type="button"
                onClick={() => {
                  setCancelModal({
                    type: 'empty_sessions',
                    title: 'Cancelar Aberturas Zeradas',
                    description: 'Esta ação marcará todas as aberturas sem bips como CANCELADAS. O histórico completo permanecerá registrado na auditoria.'
                  });
                  setCancelPasswordInput('');
                }}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-rose-500/10 text-rose-600 hover:bg-rose-500/20 border border-rose-500/20 transition-colors"
                title="Cancelar todas as aberturas de prateleiras com zero bips (Preserva Histórico)"
              >
                <Ban className="h-3.5 w-3.5" />
                Cancelar Aberturas Zeradas
              </button>
            </div>
          </div>

          {filteredSessions.length === 0 ? (
            <div className="p-12 text-center text-slate-500 text-sm">
              {sessions.length === 0
                ? 'Nenhuma prateleira contada ainda. Clique em "Iniciar Bipagem" para abrir a primeira sessão.'
                : 'Nenhuma bancada/prateleira encontrada para o filtro informado.'}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 dark:bg-slate-800/50 text-slate-500 dark:text-slate-400 text-xs uppercase font-semibold">
                  <tr>
                    <th className="px-4 py-3">Localização / Prateleira</th>
                    <th className="px-4 py-3">Tipo</th>
                    <th className="px-4 py-3">Rodada</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Operador</th>
                    <th className="px-4 py-3">Total Bipado</th>
                    <th className="px-4 py-3">Início</th>
                    <th className="px-4 py-3">Conclusão</th>
                    <th className="px-4 py-3 text-right">Ações</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {filteredSessions.map((sess) => (
                    <tr key={sess.id} className="hover:bg-slate-50/50 dark:hover:bg-white/5 transition-colors">
                      <td className="px-4 py-3 font-bold text-slate-900 dark:text-white">
                        <div className="inline-flex items-center gap-1.5">
                          <span>{sess.location}</span>
                          <button
                            type="button"
                            onClick={() => {
                              setRenameLocationModal({
                                oldLocation: sess.location,
                                sessionId: sess.id,
                                roundNumber: sess.round_number
                              });
                              setNewLocationInput(sess.location);
                              setRenameScope('all');
                            }}
                            className="p-1 rounded-md text-slate-400 hover:text-teal-600 hover:bg-teal-500/10 transition-colors"
                            title="Editar nome da prateleira"
                          >
                            <Pencil className="h-3 w-3" />
                          </button>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <span className={`px-2 py-0.5 rounded-md text-xs font-semibold ${
                          sess.session_type === 'RECONTAGEM_AUDITORIA'
                            ? 'bg-purple-500/10 text-purple-600 dark:text-purple-400'
                            : 'bg-blue-500/10 text-blue-600 dark:text-blue-400'
                        }`}>
                          {sess.session_type === 'RECONTAGEM_AUDITORIA' ? 'Recontagem / Auditoria' : '1ª Contagem'}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-slate-600 dark:text-slate-300 font-mono text-xs">
                        #{sess.round_number}
                      </td>
                      <td className="px-4 py-3">
                        <span className={`px-2 py-0.5 rounded-full text-xs font-semibold ${
                          sess.status === 'CANCELADA'
                            ? 'bg-rose-500/10 text-rose-600 border border-rose-500/20 font-bold'
                            : sess.status === 'ABERTA'
                            ? 'bg-amber-500/10 text-amber-600'
                            : 'bg-emerald-500/10 text-emerald-600'
                        }`}>
                          {sess.status}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-slate-700 dark:text-slate-300">
                        {sess.operator_name}
                      </td>
                      <td className="px-4 py-3 font-bold text-teal-600 dark:text-teal-400">
                        {sess.total_scans} peças
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-500">
                        {sess.started_at ? new Date(sess.started_at).toLocaleString('pt-BR') : '-'}
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-500">
                        {sess.closed_at ? new Date(sess.closed_at).toLocaleString('pt-BR') : '-'}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => handleExportSessionExcel(sess.id, sess.location)}
                            className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-emerald-50 dark:hover:bg-emerald-950/30 text-slate-600 hover:text-emerald-600 dark:text-slate-400 transition-colors inline-flex items-center gap-1 text-xs"
                            title="Baixar Excel com todos os itens conferidos nesta prateleira"
                          >
                            <Download className="h-3.5 w-3.5" />
                            <span className="hidden sm:inline">Excel</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setRenameLocationModal({
                                oldLocation: sess.location,
                                sessionId: sess.id,
                                roundNumber: sess.round_number
                              });
                              setNewLocationInput(sess.location);
                              setRenameScope('all');
                            }}
                            className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-teal-50 dark:hover:bg-teal-950/30 text-slate-600 hover:text-teal-600 dark:text-slate-400 transition-colors inline-flex items-center gap-1 text-xs"
                            title="Editar nome da prateleira"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                            <span className="hidden sm:inline">Renomear</span>
                          </button>
                          {sess.status === 'CANCELADA' ? (
                            <button
                              type="button"
                              onClick={() => {
                                setCancelModal({
                                  type: 'restore_session',
                                  title: `Reativar Prateleira: ${sess.location}`,
                                  description: `Deseja reativar a prateleira '${sess.location}' (${sess.total_scans} un.)? Todas as bipagens desta sessão voltarão a ser contabilizadas no saldo consolidado do inventário.`,
                                  targetId: sess.id,
                                  location: sess.location
                                });
                                setCancelPasswordInput('');
                              }}
                              className="p-1.5 rounded-lg border border-emerald-200 dark:border-emerald-800 bg-emerald-50/70 dark:bg-emerald-950/30 hover:bg-emerald-100 dark:hover:bg-emerald-900/50 text-emerald-700 dark:text-emerald-400 font-semibold transition-colors inline-flex items-center gap-1 text-xs"
                              title="Reverter cancelamento e reativar esta prateleira"
                            >
                              <RefreshCw className="h-3.5 w-3.5" />
                              <span>Reativar</span>
                            </button>
                          ) : (
                            <button
                              type="button"
                              onClick={() => {
                                setCancelModal({
                                  type: 'session',
                                  title: `Cancelar Abertura: ${sess.location}`,
                                  description: `Deseja cancelar a abertura da prateleira '${sess.location}'? As bipagens desta sessão serão desconsideradas no saldo final, porém mantidas no histórico para auditoria.`,
                                  targetId: sess.id,
                                  location: sess.location
                                });
                                setCancelPasswordInput('');
                              }}
                              className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-rose-50 dark:hover:bg-rose-950/30 text-slate-600 hover:text-rose-600 dark:text-slate-400 transition-colors inline-flex items-center gap-1 text-xs"
                              title="Cancelar esta abertura e manter no histórico"
                            >
                              <Ban className="h-3.5 w-3.5" />
                              <span className="hidden sm:inline">Cancelar</span>
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
        );
      })()}

      {/* Conteúdo da Tab 2: Auditoria & Divergências */}
      {activeTab === 'discrepancies' && (() => {
        const availableLocations = Array.from(
          new Set([
            ...sessions.map(s => s.location).filter(Boolean),
            ...discrepancies.map(d => d.location).filter(Boolean)
          ])
        ).sort((a, b) => a.localeCompare(b, 'pt-BR'));

        const locQuery = locationFilter.trim().toLowerCase();

        const filteredDiscrepancies = discrepancies.filter(d => {
          if (onlyDivergent && !d.has_divergence) return false;
          if (locQuery && !d.location.toLowerCase().includes(locQuery)) return false;
          if (!searchQuery) return true;
          const q = searchQuery.toLowerCase();
          return (
            d.isbn.toLowerCase().includes(q) ||
            d.location.toLowerCase().includes(q) ||
            d.title.toLowerCase().includes(q) ||
            (d.operator_name && d.operator_name.toLowerCase().includes(q)) ||
            (d.publisher && d.publisher.toLowerCase().includes(q))
          );
        });

        const filteredSkuSummaries = skuSummaries.filter(s => {
          if (onlyDivergent && !s.has_divergence) return false;
          if (statusFilter === 'counted' && s.total_validated_qty === 0) return false;
          if (statusFilter === 'uncounted' && s.total_validated_qty > 0) return false;
          if (locQuery && !s.locations_list.some(l => l.toLowerCase().includes(locQuery))) return false;
          if (!searchQuery) return true;
          const q = searchQuery.toLowerCase();
          return (
            s.isbn.toLowerCase().includes(q) ||
            s.title.toLowerCase().includes(q) ||
            (s.publisher && s.publisher.toLowerCase().includes(q)) ||
            (s.category && s.category.toLowerCase().includes(q)) ||
            s.locations_list.some(l => l.toLowerCase().includes(q))
          );
        });

        const totalItems = auditSubTab === 'sku_summary' ? filteredSkuSummaries.length : filteredDiscrepancies.length;
        const totalPages = Math.max(1, Math.ceil(totalItems / pageSize));
        const startIndex = (currentPage - 1) * pageSize;
        const endIndex = Math.min(startIndex + pageSize, totalItems);

        const pageSkuSummaries = filteredSkuSummaries.slice(startIndex, endIndex);
        const pageDiscrepancies = filteredDiscrepancies.slice(startIndex, endIndex);

        return (
          <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm overflow-hidden space-y-4 p-4">
            {/* Header da Aba Auditoria */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100 dark:border-slate-800">
              <div>
                <h3 className="font-bold text-slate-800 dark:text-slate-200 text-sm">
                  Auditoria, Saldos Validados e Manutenção
                </h3>
                <p className="text-xs text-slate-400 mt-0.5">
                  Visualização de alta performance com edição direta, exclusão de itens e filtro avançado.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleToggleThirdCount(!inventory?.require_third_count)}
                  disabled={togglingThirdCount}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border transition-colors ${
                    inventory?.require_third_count
                      ? 'bg-indigo-500/10 text-indigo-600 border-indigo-500/30 dark:bg-indigo-950/30 dark:text-indigo-400 dark:border-indigo-800'
                      : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-700'
                  }`}
                  title="Quando ativado, caso haja divergência entre a 1ª e 2ª contagem, o sistema exige uma 3ª contagem (desempate) para permitir a finalização."
                >
                  {togglingThirdCount ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <CheckCircle2 className="h-3.5 w-3.5" />
                  )}
                  {inventory?.require_third_count ? '3ª Contagem Exigida (Ativo)' : 'Exigir 3ª Contagem (Desativado)'}
                </button>

                <button
                  type="button"
                  onClick={() => setOnlyDivergent(!onlyDivergent)}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border transition-colors ${
                    onlyDivergent
                      ? 'bg-amber-500/10 text-amber-600 border-amber-500/30'
                      : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-700'
                  }`}
                >
                  <Filter className="h-3.5 w-3.5" />
                  {onlyDivergent ? 'Mostrando Apenas Divergentes' : 'Filtrar Divergências'}
                </button>

                {auditSubTab === 'sku_summary' && (
                  <>
                    <select
                      value={statusFilter}
                      onChange={(e: any) => setStatusFilter(e.target.value)}
                      className="px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-200 dark:border-slate-700 bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 focus:outline-none"
                    >
                      <option value="all">Todos os Status</option>
                      <option value="counted">Apenas Contados</option>
                      <option value="uncounted">Apenas Não Contados da Base</option>
                    </select>

                    <button
                      type="button"
                      onClick={() => handleToggleIncludeUncounted(!includeUncounted)}
                      disabled={loadingSkuSummary}
                      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border transition-colors ${
                        includeUncounted
                          ? 'bg-purple-500/10 text-purple-600 border-purple-500/30'
                          : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-700'
                      }`}
                    >
                      {loadingSkuSummary ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Eye className="h-3.5 w-3.5" />
                      )}
                      {includeUncounted ? 'Ocultar Não Contados da Base' : 'Incluir Não Contados da Base'}
                    </button>
                  </>
                )}

                {/* Filtro dedicado por Nome de Bancada / Prateleira */}
                <div className="relative w-full sm:w-56">
                  <MapPin className="h-3.5 w-3.5 absolute left-3 top-2.5 text-teal-600 dark:text-teal-400" />
                  <input
                    type="text"
                    list="inventory-locations-datalist"
                    placeholder="Filtrar bancada / prateleira..."
                    value={locationFilter}
                    onChange={(e) => setLocationFilter(e.target.value)}
                    className="w-full pl-8 pr-7 py-1.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent text-slate-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-teal-500"
                  />
                  {locationFilter && (
                    <button
                      type="button"
                      onClick={() => setLocationFilter('')}
                      className="absolute right-2 top-2 text-xs text-slate-400 hover:text-slate-600"
                      title="Limpar filtro de bancada"
                    >
                      ✕
                    </button>
                  )}
                  <datalist id="inventory-locations-datalist">
                    {availableLocations.map((loc) => (
                      <option key={loc} value={loc} />
                    ))}
                  </datalist>
                </div>

                <div className="relative w-full sm:w-60">
                  <Search className="h-4 w-4 absolute left-3 top-2.5 text-slate-400" />
                  <input
                    type="text"
                    placeholder="Buscar ISBN, obra, editora..."
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    className="w-full pl-9 pr-3 py-1.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent focus:outline-none focus:ring-1 focus:ring-teal-500"
                  />
                </div>
              </div>
            </div>

            {/* Sub-abas de Auditoria */}
            <div className="flex border-b border-slate-200 dark:border-slate-800 gap-4 text-xs font-bold">
              <button
                type="button"
                onClick={() => setAuditSubTab('sku_summary')}
                className={`pb-2.5 border-b-2 transition-colors flex items-center gap-1.5 ${
                  auditSubTab === 'sku_summary'
                    ? 'border-teal-600 text-teal-600 dark:text-teal-400'
                    : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
                }`}
              >
                <Boxes className="h-3.5 w-3.5" />
                Resumo Consolidado por SKU ({skuSummaries.length})
              </button>

              <button
                type="button"
                onClick={() => setAuditSubTab('location_detail')}
                className={`pb-2.5 border-b-2 transition-colors flex items-center gap-1.5 ${
                  auditSubTab === 'location_detail'
                    ? 'border-teal-600 text-teal-600 dark:text-teal-400'
                    : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
                }`}
              >
                <MapPin className="h-3.5 w-3.5" />
                Detalhamento por Prateleira ({discrepancies.length})
              </button>
            </div>

            {/* VISÃO 1: Consolidado Geral por SKU */}
            {auditSubTab === 'sku_summary' && (
              <div>
                {filteredSkuSummaries.length === 0 ? (
                  <div className="p-12 text-center text-slate-500 text-sm">
                    Nenhum item encontrado para os filtros selecionados.
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
                    <table className="w-full text-left text-sm">
                      <thead className="bg-slate-50 dark:bg-slate-800/50 text-slate-500 dark:text-slate-400 text-xs uppercase font-semibold">
                        <tr>
                          <th className="px-4 py-3">ISBN / Código</th>
                          <th className="px-4 py-3">Título / Marca</th>
                          <th className="px-4 py-3">Prateleiras Onde Foi Contado</th>
                          <th className="px-4 py-3 text-center">1ª Contagem Total</th>
                          <th className="px-4 py-3 text-center">2ª Contagem Total</th>
                          <th className="px-4 py-3 text-center text-indigo-600 dark:text-indigo-400">3ª Contagem Total</th>
                          <th className="px-4 py-3 text-center bg-teal-500/10 text-teal-700 dark:text-teal-300">
                            Saldo Validado Final
                          </th>
                          <th className="px-4 py-3">Situação</th>
                          <th className="px-4 py-3 text-right">Manutenção / Ações</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                        {pageSkuSummaries.map((s, i) => (
                          <tr key={i} className={`hover:bg-slate-50/50 dark:hover:bg-white/5 transition-colors ${
                            s.has_divergence ? 'bg-amber-50/30 dark:bg-amber-950/10' : ''
                          }`}>
                            <td className="px-4 py-3 font-mono text-xs text-slate-600 dark:text-slate-300 font-bold">
                              {s.isbn}
                            </td>
                            <td className="px-4 py-3 text-slate-800 dark:text-slate-200 max-w-xs">
                              <div className="truncate font-medium" title={s.title}>{s.title}</div>
                              <div className="text-xs text-slate-400">{s.publisher || s.category || 'Sem marca'}</div>
                            </td>
                            <td className="px-4 py-3 max-w-xs">
                              <div className="flex flex-wrap gap-1">
                                {s.locations_list.length > 0 ? (
                                  s.locations_list.map((loc, idx) => (
                                    <button
                                      key={idx}
                                      type="button"
                                      onClick={() => {
                                        setRenameLocationModal({
                                          oldLocation: loc,
                                          isbn: s.isbn,
                                          productTitle: s.title
                                        });
                                        setNewLocationInput(loc);
                                        setRenameScope('all');
                                      }}
                                      title="Clique para editar o nome da prateleira"
                                      className="group inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-100 hover:bg-teal-500/10 dark:bg-slate-800 dark:hover:bg-teal-950/40 text-[11px] font-mono font-semibold text-slate-700 hover:text-teal-700 dark:text-slate-300 dark:hover:text-teal-300 border border-slate-200 hover:border-teal-500/40 dark:border-slate-700 transition-colors"
                                    >
                                      <span>{loc}</span>
                                      <Pencil className="h-2.5 w-2.5 text-slate-400 group-hover:text-teal-600 dark:group-hover:text-teal-400 transition-colors" />
                                    </button>
                                  ))
                                ) : (
                                  <span className="text-xs text-rose-500 font-semibold italic">Não Contado</span>
                                )}
                              </div>
                            </td>
                            <td className="px-4 py-3 text-center font-semibold text-slate-700 dark:text-slate-300">
                              {s.total_count_1}
                            </td>
                            <td className="px-4 py-3 text-center font-semibold text-purple-600 dark:text-purple-400">
                              {s.total_count_2 > 0 ? s.total_count_2 : '-'}
                            </td>
                            <td className="px-4 py-3 text-center font-bold text-indigo-600 dark:text-indigo-400">
                              {s.total_count_3 && s.total_count_3 > 0 ? s.total_count_3 : '-'}
                            </td>
                            <td className="px-4 py-3 text-center font-black text-teal-600 dark:text-teal-400 text-base bg-teal-500/5">
                              {s.total_validated_qty} un
                            </td>
                            <td className="px-4 py-3">
                              {s.total_validated_qty === 0 ? (
                                <span className="inline-flex items-center gap-1 text-xs font-semibold text-rose-500">
                                  Sem Bipagem
                                </span>
                              ) : inventory?.require_third_count && s.has_divergence ? (
                                <span className="inline-flex items-center gap-1 text-xs font-bold text-rose-600 dark:text-rose-400 animate-pulse">
                                  <AlertTriangle className="h-3.5 w-3.5" />
                                  Pendente 3ª Contagem
                                </span>
                              ) : s.has_divergence ? (
                                <span className="inline-flex items-center gap-1 text-xs font-bold text-amber-600 dark:text-amber-400">
                                  <AlertTriangle className="h-3.5 w-3.5" />
                                  Divergente
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-600 dark:text-emerald-400">
                                  <CheckCircle2 className="h-3.5 w-3.5" />
                                  Validado
                                </span>
                              )}
                            </td>
                            <td className="px-4 py-3 text-right">
                              <div className="flex items-center justify-end gap-1.5">
                                {/* Editar Título e Marca */}
                                <button
                                  type="button"
                                  onClick={() => {
                                    setEditProductItem({
                                      isbn: s.isbn,
                                      title: s.title,
                                      publisher: s.publisher || ''
                                    });
                                    setEditTitle(s.title);
                                    setEditPublisher(s.publisher || '');
                                  }}
                                  className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-blue-50 dark:hover:bg-blue-950/30 text-slate-600 hover:text-blue-600 dark:text-slate-400 transition-colors"
                                  title="Editar nome e marca do produto"
                                >
                                  <Edit3 className="h-3.5 w-3.5" />
                                </button>

                                {/* Alterar Quantidade Validada */}
                                <button
                                  type="button"
                                  onClick={() => {
                                    setSkuAdjustModal({
                                      isbn: s.isbn,
                                      title: s.title,
                                      current_qty: s.total_validated_qty,
                                      locations: s.locations_list
                                    });
                                    setSkuAdjustNewQty(s.total_validated_qty);
                                    setSkuAdjustLocation(s.locations_list[0] || 'AJUSTE-GESTAO');
                                  }}
                                  className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-teal-50 dark:hover:bg-teal-950/30 text-slate-600 hover:text-teal-600 dark:text-slate-400 transition-colors"
                                  title="Alterar quantidade contada do SKU"
                                >
                                  <Pencil className="h-3.5 w-3.5" />
                                </button>

                                {/* Cancelar bips apenas deste SKU */}
                                <button
                                  type="button"
                                  onClick={() => {
                                    setCancelModal({
                                      type: 'sku',
                                      title: `Cancelar Apenas Este Item`,
                                      description: `Deseja cancelar SOMENTE as bipagens do produto "${s.title}" (ISBN: ${s.isbn})? As prateleiras onde ele foi bipado (${s.locations_list.join(', ')}) continuarão ATIVAS com todos os demais produtos intactos.`,
                                      isbn: s.isbn
                                    });
                                    setCancelPasswordInput('');
                                  }}
                                  className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-rose-50 dark:hover:bg-rose-950/30 text-slate-600 hover:text-rose-600 dark:text-slate-400 transition-colors"
                                  title="Cancelar apenas as contagens deste item (mantém as prateleiras ativas)"
                                >
                                  <Ban className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {/* VISÃO 2: Detalhamento por Prateleira com Coluna de Operador */}
            {auditSubTab === 'location_detail' && (
              <div>
                {filteredDiscrepancies.length === 0 ? (
                  <div className="p-12 text-center text-slate-500 text-sm">
                    Nenhum item bipado ou auditado até o momento.
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
                    <table className="w-full text-left text-sm">
                      <thead className="bg-slate-50 dark:bg-slate-800/50 text-slate-500 dark:text-slate-400 text-xs uppercase font-semibold">
                        <tr>
                          <th className="px-4 py-3">Localização</th>
                          <th className="px-4 py-3">Operador(es)</th>
                          <th className="px-4 py-3">ISBN / Código</th>
                          <th className="px-4 py-3">Título / Marca</th>
                          <th className="px-4 py-3 text-center">1ª Contagem</th>
                          <th className="px-4 py-3 text-center">2ª Contagem</th>
                          <th className="px-4 py-3 text-center text-indigo-600 dark:text-indigo-400">3ª Contagem (Desempate)</th>
                          <th className="px-4 py-3 text-center">Saldo Validado</th>
                          <th className="px-4 py-3 text-center">Divergência</th>
                          <th className="px-4 py-3">Situação</th>
                          <th className="px-4 py-3 text-right">Manutenção</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                        {pageDiscrepancies.map((d, i) => (
                          <tr key={i} className={`hover:bg-slate-50/50 dark:hover:bg-white/5 transition-colors ${
                            d.has_divergence ? 'bg-amber-50/30 dark:bg-amber-950/10' : ''
                          }`}>
                            <td className="px-4 py-3 font-bold text-slate-900 dark:text-white">
                              <div className="inline-flex items-center gap-1.5">
                                <span>{d.location}</span>
                                <button
                                  type="button"
                                  onClick={() => {
                                    setRenameLocationModal({
                                      oldLocation: d.location,
                                      isbn: d.isbn,
                                      productTitle: d.title
                                    });
                                    setNewLocationInput(d.location);
                                    setRenameScope('all');
                                  }}
                                  className="p-1 rounded-md text-slate-400 hover:text-teal-600 hover:bg-teal-500/10 transition-colors"
                                  title="Editar nome da prateleira"
                                >
                                  <Pencil className="h-3 w-3" />
                                </button>
                              </div>
                            </td>
                            <td className="px-4 py-3 text-slate-700 dark:text-slate-300 text-xs font-semibold">
                              {d.operator_name || '-'}
                            </td>
                            <td className="px-4 py-3 font-mono text-xs text-slate-600 dark:text-slate-300">
                              {d.isbn}
                            </td>
                            <td className="px-4 py-3 text-slate-800 dark:text-slate-200 max-w-xs">
                              <div className="truncate font-medium" title={d.title}>{d.title}</div>
                              <div className="text-xs text-slate-400">{d.publisher || d.category || 'Sem marca'}</div>
                            </td>
                            <td className="px-4 py-3 text-center font-semibold text-slate-700 dark:text-slate-300">
                              {d.count_1_qty}
                            </td>
                            <td className="px-4 py-3 text-center font-semibold text-purple-600 dark:text-purple-400">
                              {d.count_2_qty > 0 ? d.count_2_qty : '-'}
                            </td>
                            <td className="px-4 py-3 text-center font-bold text-indigo-600 dark:text-indigo-400">
                              {d.count_3_qty && d.count_3_qty > 0 ? d.count_3_qty : '-'}
                            </td>
                            <td className="px-4 py-3 text-center font-bold text-teal-600 dark:text-teal-400 bg-teal-500/5">
                              {d.validated_qty}
                            </td>
                            <td className="px-4 py-3 text-center font-bold">
                              <span className={`px-2 py-0.5 rounded-md text-xs ${
                                d.difference === 0
                                  ? 'text-slate-500'
                                  : d.difference > 0
                                  ? 'bg-amber-500/10 text-amber-600'
                                  : 'bg-rose-500/10 text-rose-600'
                              }`}>
                                {d.difference > 0 ? `+${d.difference}` : d.difference}
                              </span>
                            </td>
                            <td className="px-4 py-3">
                              {d.count_3_qty && d.count_3_qty > 0 ? (
                                <span className="inline-flex items-center gap-1 text-xs font-bold text-indigo-600 dark:text-indigo-400">
                                  <CheckCircle2 className="h-3.5 w-3.5" />
                                  3ª Contagem OK
                                </span>
                              ) : inventory?.require_third_count && d.has_divergence ? (
                                <span className="inline-flex items-center gap-1 text-xs font-bold text-rose-600 dark:text-rose-400 animate-pulse">
                                  <AlertTriangle className="h-3.5 w-3.5" />
                                  Pendente 3ª Contagem
                                </span>
                              ) : d.has_divergence ? (
                                <span className="inline-flex items-center gap-1 text-xs font-bold text-amber-600 dark:text-amber-400">
                                  <AlertTriangle className="h-3.5 w-3.5" />
                                  Divergente
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-600 dark:text-emerald-400">
                                  <CheckCircle2 className="h-3.5 w-3.5" />
                                  Validado
                                </span>
                              )}
                            </td>
                            <td className="px-4 py-3 text-right">
                              <div className="flex items-center justify-end gap-1.5">
                                <button
                                  type="button"
                                  onClick={() => {
                                    setAdjustItem({
                                      location: d.location,
                                      isbn: d.isbn,
                                      title: d.title,
                                      round_number: d.count_2_qty > 0 ? 2 : 1,
                                      current_qty: d.validated_qty
                                    });
                                    setAdjustNewQty(d.validated_qty);
                                    setAdjustPin('');
                                  }}
                                  className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-teal-50 dark:hover:bg-teal-950/30 text-slate-600 hover:text-teal-600 dark:text-slate-400 transition-colors"
                                  title="Ajustar quantidade contada (Requer PIN de Supervisor)"
                                >
                                  <Pencil className="h-3.5 w-3.5" />
                                </button>

                                <button
                                  type="button"
                                  onClick={() => {
                                    setEditProductItem({
                                      isbn: d.isbn,
                                      title: d.title,
                                      publisher: d.publisher || ''
                                    });
                                    setEditTitle(d.title);
                                    setEditPublisher(d.publisher || '');
                                  }}
                                  className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-blue-50 dark:hover:bg-blue-950/30 text-slate-600 hover:text-blue-600 dark:text-slate-400 transition-colors"
                                  title="Editar título e editora/marca do produto"
                                >
                                  <Edit3 className="h-3.5 w-3.5" />
                                </button>

                                <button
                                  type="button"
                                  onClick={() => {
                                    setCancelModal({
                                      type: 'shelf_item',
                                      title: `Cancelar Bips na Prateleira`,
                                      description: `Deseja cancelar as bipagens do produto "${d.title}" na prateleira ${d.location}? O histórico será preservado.`,
                                      location: d.location,
                                      isbn: d.isbn
                                    });
                                    setCancelPasswordInput('');
                                  }}
                                  className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-rose-50 dark:hover:bg-rose-950/30 text-slate-600 hover:text-rose-600 dark:text-slate-400 transition-colors"
                                  title="Cancelar bips deste item nesta prateleira"
                                >
                                  <Ban className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {/* Paginação de Alta Performance */}
            {totalItems > 0 && (
              <div className="flex flex-col sm:flex-row items-center justify-between gap-3 pt-3 px-1 text-xs text-slate-500 border-t border-slate-100 dark:border-slate-800">
                <div className="flex items-center gap-2">
                  <span>Exibindo <strong>{startIndex + 1}</strong> - <strong>{endIndex}</strong> de <strong>{totalItems}</strong> registros</span>
                  <span className="text-slate-300 dark:text-slate-700">|</span>
                  <span>Itens por página:</span>
                  <select
                    value={pageSize}
                    onChange={(e) => {
                      setPageSize(Number(e.target.value));
                      setCurrentPage(1);
                    }}
                    className="px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold focus:outline-none"
                  >
                    <option value={25}>25</option>
                    <option value={50}>50</option>
                    <option value={100}>100</option>
                    <option value={250}>250</option>
                  </select>
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={currentPage === 1}
                    onClick={() => setCurrentPage(prev => Math.max(1, prev - 1))}
                    className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 disabled:opacity-30 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                  >
                    <ChevronLeft className="h-4 w-4" />
                  </button>
                  <span className="px-2 font-semibold text-slate-700 dark:text-slate-300">
                    {currentPage} / {totalPages}
                  </span>
                  <button
                    type="button"
                    disabled={currentPage >= totalPages}
                    onClick={() => setCurrentPage(prev => Math.min(totalPages, prev + 1))}
                    className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 disabled:opacity-30 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                  >
                    <ChevronRight className="h-4 w-4" />
                  </button>
                </div>
              </div>
            )}
          </div>
        );
      })()}

      {/* Modal de Manutenção de Quantidade com PIN de Supervisor */}
      {adjustItem && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl max-w-md w-full p-6 space-y-5"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2.5 rounded-xl bg-amber-500/10 text-amber-600">
                  <ShieldCheck className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-bold text-slate-900 dark:text-white text-base">
                    Manutenção de Contagem
                  </h3>
                  <p className="text-xs text-slate-500">Ajuste de quantidade com autorização</p>
                </div>
              </div>
              <button
                onClick={() => setAdjustItem(null)}
                className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-white"
              >
                ✕
              </button>
            </div>

            <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 text-xs space-y-1">
              <p><strong className="text-slate-700 dark:text-slate-300">Prateleira:</strong> {adjustItem.location}</p>
              <p><strong className="text-slate-700 dark:text-slate-300">ISBN:</strong> {adjustItem.isbn}</p>
              <p><strong className="text-slate-700 dark:text-slate-300">Obra:</strong> {adjustItem.title}</p>
              <p><strong className="text-slate-700 dark:text-slate-300">Qtd Atual Validada:</strong> {adjustItem.current_qty} un</p>
            </div>

            <form onSubmit={handleAdjustQuantity} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Nova Quantidade para esta Prateleira:
                </label>
                <input
                  type="number"
                  min="0"
                  required
                  value={adjustNewQty}
                  onChange={(e) => setAdjustNewQty(parseInt(e.target.value) || 0)}
                  className="w-full px-3.5 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm font-bold text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Senha do Supervisor (PIN):
                </label>
                <div className="relative">
                  <input
                    type={showAdjustPin ? "text" : "password"}
                    name="supervisor_pin_no_save"
                    autoComplete="new-password"
                    data-lpignore="true"
                    data-1p-ignore="true"
                    required
                    placeholder="Digite o PIN de supervisor"
                    value={adjustPin}
                    onChange={(e) => setAdjustPin(e.target.value)}
                    className="w-full pl-3.5 pr-10 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-amber-500 font-mono"
                  />
                  <button
                    type="button"
                    onClick={() => setShowAdjustPin(!showAdjustPin)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                  >
                    {showAdjustPin ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
                <p className="text-[11px] text-slate-400 mt-1">Informe a senha do supervisor autorizando o ajuste.</p>
              </div>

              <div className="flex items-center justify-end gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() => setAdjustItem(null)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={submittingAdjust}
                  className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold transition-colors disabled:opacity-50"
                >
                  {submittingAdjust ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
                  Confirmar Ajuste
                </button>
              </div>
            </form>
          </motion.div>
        </div>
      )}

      {/* Modal de Edição de Produto (Título / Marca) */}
      {editProductItem && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl max-w-md w-full p-6 space-y-5"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2.5 rounded-xl bg-blue-500/10 text-blue-600">
                  <Edit3 className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-bold text-slate-900 dark:text-white text-base">
                    Editar Cadastro do Produto
                  </h3>
                  <p className="text-xs text-slate-500">Atualizar título ou marca/editora</p>
                </div>
              </div>
              <button
                onClick={() => setEditProductItem(null)}
                className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-white"
              >
                ✕
              </button>
            </div>

            <p className="text-xs text-slate-500">
              ISBN: <strong className="font-mono text-slate-800 dark:text-slate-200">{editProductItem.isbn}</strong>
            </p>

            <form onSubmit={handleUpdateProduct} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Título da Obra:
                </label>
                <input
                  type="text"
                  required
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  className="w-full px-3.5 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Marca / Editora / Fabricante:
                </label>
                <input
                  type="text"
                  value={editPublisher}
                  onChange={(e) => setEditPublisher(e.target.value)}
                  placeholder="Ex: Companhia das Letras, Panini..."
                  className="w-full px-3.5 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>

              <div className="flex items-center justify-end gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() => setEditProductItem(null)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={submittingProductEdit}
                  className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold transition-colors disabled:opacity-50"
                >
                  {submittingProductEdit ? <Loader2 className="h-4 w-4 animate-spin" /> : <Edit3 className="h-4 w-4" />}
                  Salvar Alterações
                </button>
              </div>
            </form>
          </motion.div>
        </div>
      )}

      {/* Modal de Ajuste de Quantidade por SKU */}
      {skuAdjustModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl max-w-md w-full p-6 space-y-5"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2.5 rounded-xl bg-teal-500/10 text-teal-600">
                  <Pencil className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-bold text-slate-900 dark:text-white text-base">
                    Alterar Quantidade Contada
                  </h3>
                  <p className="text-xs text-slate-500">Manutenção direta de quantidade do SKU</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setSkuAdjustModal(null)}
                className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-white"
              >
                ✕
              </button>
            </div>

            <div className="space-y-1 text-xs text-slate-500">
              <p>Produto: <strong className="text-slate-800 dark:text-slate-200">{skuAdjustModal.title}</strong></p>
              <p>ISBN: <strong className="font-mono text-slate-800 dark:text-slate-200">{skuAdjustModal.isbn}</strong></p>
            </div>

            <form onSubmit={handleSaveSkuAdjust} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Localização / Prateleira para Registro:
                </label>
                <input
                  type="text"
                  required
                  placeholder="Ex: PRATELEIRA A-01 ou AJUSTE-GESTAO"
                  value={skuAdjustLocation}
                  onChange={(e) => setSkuAdjustLocation(e.target.value)}
                  className="w-full px-3.5 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm text-slate-900 dark:text-white uppercase focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Nova Quantidade Validada (Unidades):
                </label>
                <input
                  type="number"
                  min={0}
                  required
                  value={skuAdjustNewQty}
                  onChange={(e) => setSkuAdjustNewQty(parseInt(e.target.value) || 0)}
                  className="w-full px-3.5 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm text-slate-900 dark:text-white font-bold focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>

              <div className="flex items-center justify-end gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() => setSkuAdjustModal(null)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={submittingSkuAdjust}
                  className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold transition-colors disabled:opacity-50"
                >
                  {submittingSkuAdjust ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
                  Salvar Ajuste
                </button>
              </div>
            </form>
          </motion.div>
        </div>
      )}

      {/* Modal de Confirmação de Cancelamento / Reativação com Senha */}
      {cancelModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl max-w-md w-full p-6 space-y-5"
          >
            <div className="flex items-start justify-between">
              <div className="flex items-center gap-3">
                <div className={`p-3 rounded-2xl ${cancelModal.type === 'restore_session' ? 'bg-emerald-500/10 text-emerald-600' : 'bg-rose-500/10 text-rose-600'}`}>
                  {cancelModal.type === 'restore_session' ? <RefreshCw className="h-6 w-6" /> : <ShieldCheck className="h-6 w-6" />}
                </div>
                <div>
                  <h3 className="font-bold text-slate-900 dark:text-white text-base">
                    {cancelModal.title}
                  </h3>
                  <p className={`text-xs font-semibold ${cancelModal.type === 'restore_session' ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-400'}`}>
                    {cancelModal.type === 'restore_session' ? 'Reverter Cancelamento de Prateleira' : 'Confirmação de Segurança'}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setCancelModal(null)}
                className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-white"
              >
                ✕
              </button>
            </div>

            <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
              {cancelModal.description}
            </p>

            <form onSubmit={handleConfirmCancelWithPassword} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Senha de Login ou PIN do Supervisor:
                </label>
                <div className="relative">
                  <input
                    type={showCancelPassword ? "text" : "password"}
                    name="supervisor_pin_no_save"
                    autoComplete="new-password"
                    data-lpignore="true"
                    data-1p-ignore="true"
                    required
                    autoFocus
                    placeholder="Digite a senha do usuário ou PIN (ex: 1234)"
                    value={cancelPasswordInput}
                    onChange={(e) => setCancelPasswordInput(e.target.value)}
                    className={`w-full pl-3.5 pr-10 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm text-slate-900 dark:text-white focus:outline-none focus:ring-2 ${cancelModal.type === 'restore_session' ? 'focus:ring-emerald-500' : 'focus:ring-rose-500'}`}
                  />
                  <button
                    type="button"
                    onClick={() => setShowCancelPassword(!showCancelPassword)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                  >
                    {showCancelPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
                <p className="text-[11px] text-slate-400 mt-1">
                  🔒 O histórico desta ação ficará armazenado com rastreabilidade total para auditoria.
                </p>
              </div>

              <div className="flex items-center justify-end gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() => setCancelModal(null)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  Voltar
                </button>
                <button
                  type="submit"
                  disabled={submittingCancel}
                  className={`inline-flex items-center gap-2 px-5 py-2 rounded-xl text-white text-xs font-bold transition-colors disabled:opacity-50 shadow-sm ${
                    cancelModal.type === 'restore_session'
                      ? 'bg-emerald-600 hover:bg-emerald-700'
                      : 'bg-rose-600 hover:bg-rose-700'
                  }`}
                >
                  {submittingCancel ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : cancelModal.type === 'restore_session' ? (
                    <RefreshCw className="h-4 w-4" />
                  ) : (
                    <Ban className="h-4 w-4" />
                  )}
                  {cancelModal.type === 'restore_session' ? 'Confirmar Reativação' : 'Confirmar Cancelamento'}
                </button>
              </div>
            </form>
          </motion.div>
        </div>
      )}

      {/* Conteúdo da Tab 3: Carga de Produtos (Planilha + Horus Direct) */}
      {activeTab === 'upload' && isEmAndamento && (
        <div className={`grid grid-cols-1 ${horusDirectEnabled ? 'lg:grid-cols-2' : ''} gap-6`}>
          {horusDirectEnabled && (() => {
            const importBranch = branches.find((b) => String(b.id) === horusImportBranchId);
            return (
              <form
                onSubmit={handleImportHorusCatalog}
                className="rounded-2xl border border-indigo-200 dark:border-indigo-800/60 bg-white dark:bg-slate-900 p-6 shadow-sm space-y-4"
              >
                <div className="flex items-start gap-3">
                  <div className="p-2.5 rounded-xl bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 shrink-0">
                    <Database className="h-5 w-5" />
                  </div>
                  <div>
                    <h3 className="font-bold text-slate-800 dark:text-slate-100 text-sm">
                      Horus Direct
                    </h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                      Importa ISBN, Título, Editora, Categoria e Gavetas.
                    </p>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                      Filial (Logística &gt; Filiais) <span className="text-rose-500">*</span>
                    </label>
                    <select
                      value={horusImportBranchId}
                      onChange={(e) => {
                        setHorusImportBranchId(e.target.value);
                        const br = branches.find((b) => String(b.id) === e.target.value);
                        setHorusImportLocal(br?.cod_local_estoque?.[0] || br?.cod_local || '');
                      }}
                      required
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    >
                      <option value="">Selecione a Filial...</option>
                      {branches.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.nome} (Emp {b.cod_empresa} / Fil {b.cod_filial})
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                      Local de Estoque <span className="text-rose-500">*</span>
                    </label>
                    {importBranch && importBranch.cod_local_estoque.length > 0 ? (
                      <select
                        value={horusImportLocal}
                        onChange={(e) => setHorusImportLocal(e.target.value)}
                        required
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      >
                        <option value="">Selecione o Local...</option>
                        {importBranch.cod_local_estoque.map((loc) => (
                          <option key={loc} value={loc}>
                            Local {loc}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        type="text"
                        required
                        placeholder="Ex: 1"
                        value={horusImportLocal}
                        onChange={(e) => setHorusImportLocal(e.target.value)}
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-xs text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      />
                    )}
                  </div>
                </div>

                <label className="flex items-center gap-2.5 p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={horusImportOnlyStock}
                    onChange={(e) => setHorusImportOnlyStock(e.target.checked)}
                    className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 h-4 w-4"
                  />
                  <span className="text-xs font-medium text-slate-700 dark:text-slate-300">
                    Carregar apenas produtos com saldo &gt; 0 neste local de estoque
                  </span>
                </label>

                <button
                  type="submit"
                  disabled={
                    importingHorusCatalog ||
                    horusImportProgress?.status === 'running' ||
                    !horusImportBranchId
                  }
                  className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold shadow-sm transition-colors disabled:opacity-50"
                >
                  {importingHorusCatalog || horusImportProgress?.status === 'running' ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Database className="h-4 w-4" />
                  )}
                  {horusImportProgress?.status === 'running'
                    ? `Carregando em lotes (${horusImportProgress.percent.toFixed(0)}%)...`
                    : importingHorusCatalog
                    ? 'Iniciando carga segura...'
                    : 'Importar Produtos'}
                </button>
              </form>
            );
          })()}

          <form onSubmit={handleUploadExtra} className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 shadow-sm space-y-4">
            <h3 className="font-bold text-slate-800 dark:text-slate-200 text-sm">
              Importar Planilha (.xlsx / .csv)
            </h3>
            <p className="text-xs text-slate-500">
              Você pode importar planilhas complementares (ISBN, Título, Editora, Categoria, Endereço) para adicionar ou atualizar os itens esperados.
            </p>

            <input
              type="file"
              accept=".xlsx,.csv"
              onChange={(e) => {
                if (e.target.files && e.target.files[0]) setExtraFile(e.target.files[0]);
              }}
              className="block w-full text-xs text-slate-500 file:mr-4 file:py-2 file:px-4 file:rounded-xl file:border-0 file:text-xs file:font-semibold file:bg-teal-50 file:text-teal-700 hover:file:bg-teal-100"
            />

            <button
              type="submit"
              disabled={!extraFile || uploadingExtra}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold shadow-sm transition-colors disabled:opacity-50"
            >
              {uploadingExtra ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
              Carregar Planilha Adicional
            </button>
          </form>
        </div>
      )}

      {/* Modal de Sincronização Pós-Inventário: Prateleiras -> Endereçamento Cronuz & Gavetas Horus Direct */}
      {showSyncAddressesModal && (() => {
        const selectedSyncBranch = branches.find((b) => String(b.id) === syncBranchId);
        return (
          <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
            <motion.div
              initial={{ scale: 0.95, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl max-w-lg w-full p-6 space-y-5 max-h-[90vh] overflow-y-auto"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-3">
                  <div className="p-3 rounded-2xl bg-indigo-500/10 text-indigo-600 dark:text-indigo-400">
                    <MapPin className="h-6 w-6" />
                  </div>
                  <div>
                    <h3 className="font-bold text-slate-900 dark:text-white text-base">
                      Atualizar Endereçamento &amp; Gavetas Horus
                    </h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Grava as prateleiras contadas no Endereçamento e envia as gavetas concatenadas ao Horus Direct em lotes seguros
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setShowSyncAddressesModal(false)}
                  className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-white"
                >
                  ✕
                </button>
              </div>

              <form onSubmit={handleSyncInventoryAddresses} className="space-y-4">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                      Filial de Destino <span className="text-rose-500">*</span>
                    </label>
                    <select
                      value={syncBranchId}
                      onChange={(e) => {
                        setSyncBranchId(e.target.value);
                        const br = branches.find((b) => String(b.id) === e.target.value);
                        setSyncLocal(br?.cod_local_estoque?.[0] || br?.cod_local || '');
                      }}
                      required
                      className="w-full px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    >
                      <option value="">Selecione a Filial...</option>
                      {branches.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.nome} (Emp {b.cod_empresa} / Fil {b.cod_filial})
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                      Local de Estoque {syncHorusFlag && horusDirectEnabled ? <span className="text-rose-500">*</span> : '(Opcional)'}
                    </label>
                    {selectedSyncBranch && selectedSyncBranch.cod_local_estoque.length > 0 ? (
                      <select
                        value={syncLocal}
                        onChange={(e) => setSyncLocal(e.target.value)}
                        required={syncHorusFlag && horusDirectEnabled}
                        className="w-full px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      >
                        <option value="">Selecione o Local...</option>
                        {selectedSyncBranch.cod_local_estoque.map((loc) => (
                          <option key={loc} value={loc}>
                            Local {loc}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        type="text"
                        placeholder="Ex: 1"
                        required={syncHorusFlag && horusDirectEnabled}
                        value={syncLocal}
                        onChange={(e) => setSyncLocal(e.target.value)}
                        className="w-full px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-xs text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      />
                    )}
                  </div>
                </div>

                {/* Destino 1: Cronuz Multi-endereço */}
                <div className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800/40 space-y-2.5">
                  <label className="flex items-start gap-2.5 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={syncCronuzFlag}
                      onChange={(e) => setSyncCronuzFlag(e.target.checked)}
                      className="mt-0.5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 h-4 w-4"
                    />
                    <div className="text-xs">
                      <span className="font-bold text-slate-800 dark:text-slate-100">
                        Atualizar Endereçamento no Cronuz (Multi-Endereço + Saldo Dividido)
                      </span>
                      <p className="text-slate-500 dark:text-slate-400 mt-0.5">
                        Salva todas as prateleiras onde cada livro foi contado com sua respectiva quantidade (ex.: 1 un. na Vitrine e 5 un. na Estante A).
                      </p>
                    </div>
                  </label>

                  {syncCronuzFlag && (
                    <div className="pl-6 flex flex-wrap gap-3 pt-1">
                      <label className="inline-flex items-center gap-1.5 text-xs text-slate-700 dark:text-slate-300 cursor-pointer">
                        <input
                          type="radio"
                          name="syncCronuzMode"
                          checked={syncCronuzMode === 'replace_counted'}
                          onChange={() => setSyncCronuzMode('replace_counted')}
                          className="text-indigo-600"
                        />
                        Substituir endereços dos itens contados
                      </label>
                      <label className="inline-flex items-center gap-1.5 text-xs text-slate-700 dark:text-slate-300 cursor-pointer">
                        <input
                          type="radio"
                          name="syncCronuzMode"
                          checked={syncCronuzMode === 'append'}
                          onChange={() => setSyncCronuzMode('append')}
                          className="text-indigo-600"
                        />
                        Acrescentar aos existentes
                      </label>
                    </div>
                  )}
                </div>

                {/* Destino 2: Horus Direct */}
                {horusDirectEnabled && (
                  <div className="p-3.5 rounded-xl border border-indigo-200 dark:border-indigo-800 bg-indigo-50/50 dark:bg-indigo-950/25 space-y-2.5">
                    <label className="flex items-start gap-2.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={syncHorusFlag}
                        onChange={(e) => setSyncHorusFlag(e.target.checked)}
                        className="mt-0.5 rounded border-indigo-300 text-indigo-600 focus:ring-indigo-500 h-4 w-4"
                      />
                      <div className="text-xs">
                        <span className="font-bold text-indigo-900 dark:text-indigo-200 flex items-center gap-1.5">
                          <Database className="h-3.5 w-3.5" />
                          Atualizar Gavetas no Horus Direct
                        </span>
                        <p className="text-indigo-800/80 dark:text-indigo-300/80 mt-0.5">
                          Itens contados em mais de uma prateleira são concatenados no formato <strong>GAVETA1 | GAVETA2</strong> (até 50 caracteres, começando pela prateleira de maior quantidade).
                        </p>
                      </div>
                    </label>

                    {syncHorusFlag && (
                      <div className="pl-6 grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1">
                        <label
                          className={`flex items-start gap-2 p-2.5 rounded-lg border cursor-pointer transition-colors ${
                            syncHorusMode === 'replace'
                              ? 'border-indigo-500 bg-white dark:bg-slate-900 shadow-xs'
                              : 'border-indigo-200/70 dark:border-indigo-800/70 bg-white/50 dark:bg-slate-900/40'
                          }`}
                        >
                          <input
                            type="radio"
                            name="syncHorusMode"
                            checked={syncHorusMode === 'replace'}
                            onChange={() => setSyncHorusMode('replace')}
                            className="mt-0.5 text-indigo-600"
                          />
                          <div className="text-xs">
                            <div className="font-bold text-slate-800 dark:text-slate-100">
                              Substituir no Horus
                            </div>
                            <p className="text-slate-500 dark:text-slate-400 mt-0.5 leading-snug">
                              Grava apenas as prateleiras contadas neste inventário.
                            </p>
                          </div>
                        </label>

                        <label
                          className={`flex items-start gap-2 p-2.5 rounded-lg border cursor-pointer transition-colors ${
                            syncHorusMode === 'append'
                              ? 'border-indigo-500 bg-white dark:bg-slate-900 shadow-xs'
                              : 'border-indigo-200/70 dark:border-indigo-800/70 bg-white/50 dark:bg-slate-900/40'
                          }`}
                        >
                          <input
                            type="radio"
                            name="syncHorusMode"
                            checked={syncHorusMode === 'append'}
                            onChange={() => {
                              setSyncHorusMode('append');
                              setSyncCronuzMode('append');
                            }}
                            className="mt-0.5 text-indigo-600"
                          />
                          <div className="text-xs">
                            <div className="font-bold text-slate-800 dark:text-slate-100">
                              Concatenar com o Horus
                            </div>
                            <p className="text-slate-500 dark:text-slate-400 mt-0.5 leading-snug">
                              Mantém o que já está no Horus (<strong>GAV_ATUAL | NOVA</strong>) e atualiza o Cronuz automaticamente.
                            </p>
                          </div>
                        </label>
                      </div>
                    )}
                  </div>
                )}

                {syncAddressesProgress && syncAddressesProgress.status !== 'idle' && (
                  <div
                    className={`p-3.5 rounded-xl border text-xs space-y-2.5 ${
                      syncAddressesProgress.status === 'running'
                        ? 'bg-indigo-50/70 dark:bg-indigo-950/30 border-indigo-200 dark:border-indigo-800'
                        : syncAddressesProgress.status === 'completed' && syncAddressesProgress.completed_safely
                        ? 'bg-emerald-50 dark:bg-emerald-950/30 border-emerald-200 dark:border-emerald-800'
                        : 'bg-rose-50 dark:bg-rose-950/30 border-rose-200 dark:border-rose-800'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div
                        className={`font-bold flex items-center gap-1.5 ${
                          syncAddressesProgress.status === 'running'
                            ? 'text-indigo-800 dark:text-indigo-200'
                            : syncAddressesProgress.status === 'completed' && syncAddressesProgress.completed_safely
                            ? 'text-emerald-800 dark:text-emerald-300'
                            : 'text-rose-800 dark:text-rose-300'
                        }`}
                      >
                        {syncAddressesProgress.status === 'running' ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : syncAddressesProgress.status === 'completed' && syncAddressesProgress.completed_safely ? (
                          <CheckCircle2 className="h-4 w-4" />
                        ) : (
                          <AlertTriangle className="h-4 w-4" />
                        )}
                        {syncAddressesProgress.status === 'running'
                          ? 'Atualização Segura em Lotes em Andamento...'
                          : syncAddressesProgress.status === 'completed' && syncAddressesProgress.completed_safely
                          ? 'Atualização 100% Concluída com Segurança!'
                          : 'Falha na Atualização'}
                      </div>
                      <span className="font-mono font-bold text-slate-900 dark:text-white">
                        {Number(syncAddressesProgress.percent || 0).toFixed(1)}%
                      </span>
                    </div>

                    <div className="w-full h-2.5 rounded-full bg-slate-200/90 dark:bg-slate-800 overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all duration-300 ${
                          syncAddressesProgress.status === 'completed' && syncAddressesProgress.completed_safely
                            ? 'bg-emerald-500'
                            : syncAddressesProgress.status === 'error'
                            ? 'bg-rose-500'
                            : 'bg-indigo-600'
                        }`}
                        style={{
                          width: `${Math.min(100, Math.max(2, Number(syncAddressesProgress.percent || 0)))}%`,
                        }}
                      />
                    </div>

                    {syncAddressesProgress.message && (
                      <p className="text-slate-700 dark:text-slate-200 leading-relaxed">
                        {syncAddressesProgress.message}
                      </p>
                    )}

                    {syncAddressesProgress.status === 'running' && (
                      <p className="text-indigo-700/90 dark:text-indigo-300/90">
                        Processando com segurança no servidor — você pode aguardar aqui até 100% ou fechar este modal sem interromper.
                      </p>
                    )}

                    {syncAddressesProgress.status === 'completed' && syncAddressesProgress.completed_safely && (
                      <div className="space-y-1 pt-1 border-t border-emerald-200/70 dark:border-emerald-800/70">
                        <p className="text-emerald-900/90 dark:text-emerald-200">
                          • SKUs contados: <strong>{(syncAddressesProgress.total_skus_counted || 0).toLocaleString('pt-BR')}</strong> ({(syncAddressesProgress.total_shelf_entries || 0).toLocaleString('pt-BR')} posições físicas)
                        </p>
                        <p className="text-emerald-900/90 dark:text-emerald-200">
                          • Cronuz Endereçamento: <strong>{(syncAddressesProgress.cronuz_inserted || 0).toLocaleString('pt-BR')}</strong> inserido(s), <strong>{(syncAddressesProgress.cronuz_updated || 0).toLocaleString('pt-BR')}</strong> atualizado(s)
                          {(syncAddressesProgress.cronuz_synced_from_horus || 0) > 0 && (
                            <> · <strong>{syncAddressesProgress.cronuz_synced_from_horus.toLocaleString('pt-BR')}</strong> gaveta(s) anterior(es) do Horus incorporada(s)</>
                          )}
                        </p>
                        {syncAddressesProgress.horus_sync?.attempted && (
                          <p className="text-emerald-900/90 dark:text-emerald-200">
                            • Horus Direct ({syncAddressesProgress.horus_mode === 'append' ? 'Concatenar' : 'Substituir'}): <strong>{(syncAddressesProgress.horus_sync.updated || 0).toLocaleString('pt-BR')}</strong> atualizado(s), <strong>{(syncAddressesProgress.horus_sync.inserted || 0).toLocaleString('pt-BR')}</strong> criado(s), <strong>{(syncAddressesProgress.horus_sync.not_found || 0).toLocaleString('pt-BR')}</strong> não encontrado(s) no Horus
                          </p>
                        )}
                      </div>
                    )}

                    {syncAddressesProgress.status === 'error' && syncAddressesProgress.error_detail && (
                      <p className="text-rose-700 dark:text-rose-300 font-medium">
                        {syncAddressesProgress.error_detail}
                      </p>
                    )}
                  </div>
                )}

                <div className="flex items-center justify-end gap-2.5 pt-2 border-t border-slate-100 dark:border-slate-800">
                  <button
                    type="button"
                    onClick={() => setShowSyncAddressesModal(false)}
                    className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                  >
                    Fechar
                  </button>
                  <button
                    type="submit"
                    disabled={syncingAddresses || syncAddressesProgress?.status === 'running' || !syncBranchId}
                    className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold shadow-sm transition-colors disabled:opacity-50"
                  >
                    {syncingAddresses || syncAddressesProgress?.status === 'running' ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Database className="h-4 w-4" />
                    )}
                    {syncAddressesProgress?.status === 'running'
                      ? `Sincronizando (${Number(syncAddressesProgress.percent || 0).toFixed(0)}%)...`
                      : syncingAddresses
                      ? 'Iniciando...'
                      : 'Confirmar Atualização'}
                  </button>
                </div>
              </form>
            </motion.div>
          </div>
        );
      })()}

      {/* Modal de Finalização / Trava Geral */}
      {showFinalizeModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-xl max-w-md w-full p-6 space-y-5"
          >
            <div className="p-3 rounded-2xl bg-rose-500/10 text-rose-600 w-fit">
              <Lock className="h-6 w-6" />
            </div>

            <div>
              <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                Finalizar Inventário Geral?
              </h3>
              <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
                Atenção: Ao finalizar, o inventário será <strong className="text-slate-800 dark:text-slate-200">bloqueado permanentemente</strong>.
                Todas as sessões abertas serão encerradas e novos bips serão estritamente rejeitados pelo sistema.
              </p>
            </div>

            <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800 text-xs space-y-1 text-slate-600 dark:text-slate-300">
              <p>• Total apurado: <strong>{inventory.total_scanned_items} peças</strong></p>
              <p>• Total de prateleiras contadas: <strong>{sessions.length}</strong></p>
              <p>• Divergências registradas: <strong>{totalDivergences}</strong></p>
            </div>

            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                type="button"
                onClick={() => setShowFinalizeModal(false)}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleFinalize}
                disabled={finalizing}
                className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold shadow-sm transition-colors disabled:opacity-50"
              >
                {finalizing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Lock className="h-4 w-4" />}
                Confirmar e Travar Inventário
              </button>
            </div>
          </motion.div>
        </div>
      )}

      {/* Modal de Alteração de Status / Cancelamento com Senha de Usuário Seller */}
      {showStatusModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl max-w-md w-full p-6 space-y-5"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2.5 rounded-xl bg-amber-500/10 text-amber-600">
                  <Sliders className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-bold text-slate-900 dark:text-white text-base">
                    Alterar Status do Inventário
                  </h3>
                  <p className="text-xs text-slate-500">Exige confirmação por senha de usuário</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowStatusModal(false)}
                className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-white"
              >
                ✕
              </button>
            </div>

            <form onSubmit={handleUpdateStatus} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-2">
                  Selecione o Novo Status:
                </label>
                <div className="space-y-2">
                  {[
                    { id: 'EM_ANDAMENTO', label: '🟢 Em Andamento', desc: 'Permite iniciar sessões e registrar bips' },
                    { id: 'AUDITANDO', label: '🟡 Auditando', desc: 'Bloqueia bipagem para conferência e auditoria' },
                    { id: 'FINALIZADO', label: '🔒 Finalizado', desc: 'Encerra o inventário e trava bipagens' },
                    { id: 'CANCELADO', label: '🔴 Cancelado', desc: 'Cancela o inventário e rejeita bipagens' }
                  ].map((st) => (
                    <label
                      key={st.id}
                      className={`flex items-start gap-3 p-3 rounded-xl border cursor-pointer transition-colors ${
                        targetStatus === st.id
                          ? 'border-teal-500 bg-teal-500/5 dark:bg-teal-500/10'
                          : 'border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/50'
                      }`}
                    >
                      <input
                        type="radio"
                        name="status_option"
                        value={st.id}
                        checked={targetStatus === st.id}
                        onChange={() => setTargetStatus(st.id as any)}
                        className="mt-0.5 text-teal-600 focus:ring-teal-500"
                      />
                      <div>
                        <span className="text-xs font-bold text-slate-900 dark:text-white block">{st.label}</span>
                        <span className="text-[11px] text-slate-500 dark:text-slate-400">{st.desc}</span>
                      </div>
                    </label>
                  ))}
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Sua Senha de Usuário Seller Logado:
                </label>
                <div className="relative">
                  <input
                    type={showSellerPassword ? "text" : "password"}
                    name="seller_password_no_save"
                    autoComplete="new-password"
                    data-lpignore="true"
                    data-1p-ignore="true"
                    required
                    placeholder="Digite sua senha de login"
                    value={sellerPassword}
                    onChange={(e) => setSellerPassword(e.target.value)}
                    className="w-full pl-3.5 pr-10 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-teal-500"
                  />
                  <button
                    type="button"
                    onClick={() => setShowSellerPassword(!showSellerPassword)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                  >
                    {showSellerPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
                <p className="text-[11px] text-slate-400 mt-1">
                  Confirmação obrigatória para segurança do sistema.
                </p>
              </div>

              <div className="flex items-center justify-end gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() => setShowStatusModal(false)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={submittingStatusChange}
                  className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold transition-colors disabled:opacity-50"
                >
                  {submittingStatusChange ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
                  Confirmar e Salvar Status
                </button>
              </div>
            </form>
          </motion.div>
        </div>
      )}

      {/* Modal de Compartilhamento / QR Code Operador */}
      {showShareModal && inventory.access_token && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl max-w-lg w-full p-6 space-y-6"
          >
            <div className="flex items-start justify-between">
              <div className="flex items-center gap-3">
                <div className="p-3 rounded-2xl bg-teal-500/10 text-teal-600 dark:text-teal-400">
                  <QrCode className="h-6 w-6" />
                </div>
                <div>
                  <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                    Acesso Rápido para Operadores
                  </h3>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Acesso Mobile-First direto (sem login/senha)
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowShareModal(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
              >
                ✕
              </button>
            </div>

            {/* QR Code Container */}
            {(() => {
              const operatorUrl = `${typeof window !== 'undefined' ? window.location.origin : ''}/inventory/op/${inventory.access_token}`;
              const qrImageUrl = `https://api.qrserver.com/v1/create-qr-code/?size=240x240&margin=10&data=${encodeURIComponent(operatorUrl)}`;

              return (
                <div className="space-y-4">
                  <div className="flex flex-col items-center justify-center p-6 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-800 text-center">
                    <div className="p-3 bg-white rounded-2xl shadow-md border border-slate-100">
                      <img
                        src={qrImageUrl}
                        alt="QR Code de Acesso do Operador"
                        className="w-48 h-48 rounded-lg"
                        loading="eager"
                      />
                    </div>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-3 font-medium">
                      Aponte a câmera do celular ou leitor para abrir a tela de bipagem diretamente.
                    </p>
                  </div>

                  {/* Campo com Link Direto */}
                  <div>
                    <label className="text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1.5 block">
                      Link direto (compartilhe via WhatsApp, Telegram ou e-mail):
                    </label>
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        readOnly
                        value={operatorUrl}
                        className="flex-1 px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-xs font-mono text-slate-700 dark:text-slate-300 select-all outline-none"
                      />
                      <button
                        type="button"
                        onClick={() => handleCopyLink(operatorUrl)}
                        className="inline-flex items-center gap-1.5 px-3.5 py-2.5 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold transition-colors whitespace-nowrap shadow-sm"
                      >
                        {copiedLink ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                        {copiedLink ? 'Copiado!' : 'Copiar'}
                      </button>
                      <a
                        href={operatorUrl}
                        target="_blank"
                        rel="noreferrer"
                        className="p-2.5 rounded-xl border border-slate-200 dark:border-slate-800 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-600 dark:text-slate-300 transition-colors"
                        title="Abrir em nova aba"
                      >
                        <ExternalLink className="h-4 w-4" />
                      </a>
                    </div>
                  </div>

                  {/* Instruções passo a passo */}
                  <div className="p-3 rounded-xl bg-teal-500/10 border border-teal-500/20 text-xs text-teal-800 dark:text-teal-300 space-y-1">
                    <p className="font-semibold flex items-center gap-1.5">
                      <CheckCircle2 className="h-3.5 w-3.5" /> Como funciona para a equipe de chão de loja:
                    </p>
                    <p className="text-slate-600 dark:text-slate-300">
                      1. O operador abre o link no smartphone ou tablet (sem necessidade de senha).
                    </p>
                    <p className="text-slate-600 dark:text-slate-300">
                      2. Informa seu nome e a prateleira/estante atual para iniciar a contagem.
                    </p>
                    <p className="text-slate-600 dark:text-slate-300">
                      3. Os bips são armazenados localmente e sincronizados mesmo se houver oscilação de internet.
                    </p>
                  </div>

                  {/* Rodapé do Modal com Regeneração */}
                  <div className="flex items-center justify-between pt-2 border-t border-slate-100 dark:border-slate-800">
                    <button
                      type="button"
                      onClick={handleRegenerateToken}
                      disabled={regeneratingToken}
                      className="inline-flex items-center gap-1.5 text-xs text-slate-500 hover:text-rose-600 dark:hover:text-rose-400 transition-colors disabled:opacity-50"
                    >
                      {regeneratingToken ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                      Regenerar Link de Acesso
                    </button>

                    <button
                      type="button"
                      onClick={() => setShowShareModal(false)}
                      className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                    >
                      Fechar
                    </button>
                  </div>
                </div>
              );
            })()}
          </motion.div>
        </div>
      )}

      {/* Modal de Alteração de Senha do Supervisor (PIN) */}
      {showEditPinModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl max-w-md w-full p-6 space-y-5"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2.5 rounded-xl bg-amber-500/10 text-amber-600">
                  <KeyRound className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-bold text-slate-900 dark:text-white text-base">
                    Alterar PIN do Supervisor
                  </h3>
                  <p className="text-xs text-slate-500">Defina uma nova senha para manutenções e liberações</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowEditPinModal(false)}
                className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-white"
              >
                ✕
              </button>
            </div>

            <form onSubmit={handleUpdatePin} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Nova Senha / PIN do Supervisor:
                </label>
                <div className="relative">
                  <input
                    type={showNewPin ? 'text' : 'password'}
                    required
                    name="supervisor_pin_no_save"
                    autoComplete="new-password"
                    data-lpignore="true"
                    data-1p-ignore="true"
                    placeholder="Digite a nova senha (ex: 1234)"
                    value={newPinInput}
                    onChange={(e) => setNewPinInput(e.target.value)}
                    className="w-full pl-3.5 pr-10 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-amber-500"
                  />
                  <button
                    type="button"
                    onClick={() => setShowNewPin(!showNewPin)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                  >
                    {showNewPin ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
                <p className="text-[11px] text-slate-400 mt-1">
                  Esta senha autoriza ajustes de quantidade e cancelamentos no painel do supervisor e mobile.
                </p>
              </div>

              <div className="flex items-center justify-end gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() => setShowEditPinModal(false)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={submittingPinChange}
                  className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold transition-colors disabled:opacity-50"
                >
                  {submittingPinChange ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
                  Salvar PIN
                </button>
              </div>
            </form>
          </motion.div>
        </div>
      )}

      {/* Modal de Edição / Renomeação de Nome da Prateleira */}
      {renameLocationModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl max-w-md w-full p-6 space-y-5"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2.5 rounded-xl bg-teal-500/10 text-teal-600 dark:text-teal-400">
                  <MapPin className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-bold text-slate-900 dark:text-white text-base">
                    Editar Nome da Prateleira
                  </h3>
                  <p className="text-xs text-slate-500">
                    Atual: <strong className="font-mono text-slate-800 dark:text-slate-200">{renameLocationModal.oldLocation}</strong>
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setRenameLocationModal(null)}
                className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-white"
              >
                ✕
              </button>
            </div>

            <form onSubmit={handleRenameLocation} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Novo Nome da Prateleira / Localização:
                </label>
                <input
                  type="text"
                  required
                  autoFocus
                  placeholder="Ex: JUVENIL 2, HQ 2.1, ROMANCE 8..."
                  value={newLocationInput}
                  onChange={(e) => setNewLocationInput(e.target.value.toUpperCase())}
                  className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm font-mono font-bold text-slate-900 dark:text-white uppercase focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>

              {(renameLocationModal.sessionId || renameLocationModal.isbn) && (
                <div className="space-y-2 pt-1">
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                    Onde aplicar esta alteração?
                  </label>

                  <label className={`flex items-start gap-2.5 p-3 rounded-xl border cursor-pointer transition-colors ${
                    renameScope === 'all'
                      ? 'border-teal-500 bg-teal-500/5 dark:bg-teal-500/10'
                      : 'border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/50'
                  }`}>
                    <input
                      type="radio"
                      name="rename_scope"
                      checked={renameScope === 'all'}
                      onChange={() => setRenameScope('all')}
                      className="mt-0.5 text-teal-600 focus:ring-teal-500"
                    />
                    <div>
                      <span className="text-xs font-bold text-slate-900 dark:text-white block">
                        Renomear a prateleira inteira ("{renameLocationModal.oldLocation}")
                      </span>
                      <span className="text-[11px] text-slate-500 dark:text-slate-400">
                        Atualiza o nome da prateleira para todos os itens e sessões vinculados a ela.
                      </span>
                    </div>
                  </label>

                  {renameLocationModal.sessionId && (
                    <label className={`flex items-start gap-2.5 p-3 rounded-xl border cursor-pointer transition-colors ${
                      renameScope === 'session'
                        ? 'border-teal-500 bg-teal-500/5 dark:bg-teal-500/10'
                        : 'border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/50'
                    }`}>
                      <input
                        type="radio"
                        name="rename_scope"
                        checked={renameScope === 'session'}
                        onChange={() => setRenameScope('session')}
                        className="mt-0.5 text-teal-600 focus:ring-teal-500"
                      />
                      <div>
                        <span className="text-xs font-bold text-slate-900 dark:text-white block">
                          Apenas esta sessão (Rodada #{renameLocationModal.roundNumber || 1})
                        </span>
                        <span className="text-[11px] text-slate-500 dark:text-slate-400">
                          Altera somente o nome desta abertura específica sem afetar outras rodadas.
                        </span>
                      </div>
                    </label>
                  )}

                  {renameLocationModal.isbn && (
                    <label className={`flex items-start gap-2.5 p-3 rounded-xl border cursor-pointer transition-colors ${
                      renameScope === 'isbn'
                        ? 'border-teal-500 bg-teal-500/5 dark:bg-teal-500/10'
                        : 'border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/50'
                    }`}>
                      <input
                        type="radio"
                        name="rename_scope"
                        checked={renameScope === 'isbn'}
                        onChange={() => setRenameScope('isbn')}
                        className="mt-0.5 text-teal-600 focus:ring-teal-500"
                      />
                      <div>
                        <span className="text-xs font-bold text-slate-900 dark:text-white block">
                          Mover apenas este produto ({renameLocationModal.isbn})
                        </span>
                        <span className="text-[11px] text-slate-500 dark:text-slate-400">
                          Transfere apenas "{renameLocationModal.productTitle}" de "{renameLocationModal.oldLocation}" para a nova prateleira.
                        </span>
                      </div>
                    </label>
                  )}
                </div>
              )}

              <div className="flex items-center justify-end gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() => setRenameLocationModal(null)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={submittingRenameLocation}
                  className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold transition-colors disabled:opacity-50"
                >
                  {submittingRenameLocation ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
                  Salvar Prateleira
                </button>
              </div>
            </form>
          </motion.div>
        </div>
      )}

      {/* Modal de Exportação Segura do Relatório Excel com Barra de Progresso */}
      {showExportModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl max-w-lg w-full p-6 space-y-5"
          >
            <div className="flex items-start justify-between">
              <div className="flex items-center gap-3">
                <div className="p-3 rounded-2xl bg-teal-500/10 text-teal-600 dark:text-teal-400">
                  <FileSpreadsheet className="h-6 w-6" />
                </div>
                <div>
                  <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                    Exportar Relatório Excel (.xlsx)
                  </h3>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Planilha consolidada com 5 abas de auditoria e saldos validados
                  </p>
                </div>
              </div>
              {!exportingExcel && (
                <button
                  type="button"
                  onClick={() => setShowExportModal(false)}
                  className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                >
                  ✕
                </button>
              )}
            </div>

            {/* Seletor de Escopo */}
            <div className="space-y-2.5">
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                Selecione o formato de exportação:
              </label>

              <label
                className={`flex items-start gap-3 p-3.5 rounded-xl border cursor-pointer transition-colors ${
                  !exportIncludeUncounted
                    ? 'border-teal-500 bg-teal-500/5 dark:bg-teal-500/10'
                    : 'border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/50'
                } ${exportingExcel ? 'opacity-60 pointer-events-none' : ''}`}
              >
                <input
                  type="radio"
                  name="export_scope"
                  checked={!exportIncludeUncounted}
                  onChange={() => {
                    setExportIncludeUncounted(false);
                    setExportCompletedInfo(null);
                    setExportError(null);
                  }}
                  className="mt-0.5 text-teal-600 focus:ring-teal-500"
                />
                <div className="flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-slate-900 dark:text-white">
                      Apenas Itens Contados / Bipados (Recomendado)
                    </span>
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-teal-500/10 text-teal-600 dark:text-teal-400">
                      Ultra Rápido (~1s)
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                    Exporta todos os SKUs bipados nas prateleiras ({inventory.total_scanned_items.toLocaleString('pt-BR')} peças apuradas em {sessions.length} sessões) nas 5 abas do relatório.
                  </p>
                </div>
              </label>

              <label
                className={`flex items-start gap-3 p-3.5 rounded-xl border cursor-pointer transition-colors ${
                  exportIncludeUncounted
                    ? 'border-teal-500 bg-teal-500/5 dark:bg-teal-500/10'
                    : 'border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/50'
                } ${exportingExcel ? 'opacity-60 pointer-events-none' : ''}`}
              >
                <input
                  type="radio"
                  name="export_scope"
                  checked={exportIncludeUncounted}
                  onChange={() => {
                    setExportIncludeUncounted(true);
                    setExportCompletedInfo(null);
                    setExportError(null);
                  }}
                  className="mt-0.5 text-teal-600 focus:ring-teal-500"
                />
                <div className="flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-slate-900 dark:text-white">
                      Incluir também Não Contados da Base ({inventory.total_expected_skus.toLocaleString('pt-BR')} SKUs)
                    </span>
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-500/10 text-amber-600 dark:text-amber-400">
                      Arquivo Grande
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                    Inclui na planilha todos os {inventory.total_expected_skus.toLocaleString('pt-BR')} itens da carga inicial (mesmo os que ficaram com saldo zero).
                  </p>
                </div>
              </label>
            </div>

            {/* Barra de Progresso em Tempo Real */}
            {(exportingExcel || exportProgress > 0) && !exportError && (
              <div className={`p-4 rounded-xl border space-y-2.5 transition-colors ${
                exportCompletedInfo
                  ? 'border-emerald-500/30 bg-emerald-500/10 dark:bg-emerald-950/20'
                  : 'border-teal-500/30 bg-teal-500/5 dark:bg-slate-800/80'
              }`}>
                <div className="flex items-center justify-between text-xs font-bold">
                  <span className={`flex items-center gap-2 ${
                    exportCompletedInfo ? 'text-emerald-700 dark:text-emerald-300' : 'text-teal-700 dark:text-teal-300'
                  }`}>
                    {exportCompletedInfo ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
                    ) : (
                      <Loader2 className="h-4 w-4 animate-spin text-teal-600 dark:text-teal-400 shrink-0" />
                    )}
                    {exportCompletedInfo ? 'Exportação 100% Concluída com Sucesso!' : exportStageText}
                  </span>
                  <span className="font-mono text-sm font-black text-teal-600 dark:text-teal-400">
                    {exportProgress}%
                  </span>
                </div>

                <div className="w-full h-3 rounded-full bg-slate-200 dark:bg-slate-700 overflow-hidden">
                  <div
                    className={`h-full transition-all duration-300 rounded-full ${
                      exportCompletedInfo
                        ? 'bg-emerald-500'
                        : 'bg-gradient-to-r from-teal-500 to-emerald-500'
                    }`}
                    style={{ width: `${exportProgress}%` }}
                  />
                </div>

                {exportCompletedInfo && (
                  <div className="pt-2 flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-t border-emerald-500/20 text-xs">
                    <div className="text-slate-600 dark:text-slate-300">
                      Arquivo: <strong className="font-mono text-slate-900 dark:text-white">{exportCompletedInfo.filename}</strong> ({exportCompletedInfo.sizeKb})
                    </div>
                    <a
                      href={exportCompletedInfo.blobUrl}
                      download={exportCompletedInfo.filename}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs transition-colors w-fit"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Baixar Novamente
                    </a>
                  </div>
                )}
              </div>
            )}

            {/* Alerta de Erro caso ocorra falha */}
            {exportError && (
              <div className="p-3.5 rounded-xl border border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-400 text-xs font-semibold flex items-center justify-between gap-2">
                <span>⚠️ {exportError}</span>
                <button
                  type="button"
                  onClick={() => handleExportExcel(exportIncludeUncounted)}
                  className="px-3 py-1 rounded-lg bg-rose-600 text-white font-bold hover:bg-rose-700 transition-colors shrink-0"
                >
                  Tentar Novamente
                </button>
              </div>
            )}

            {/* Rodapé do Modal */}
            <div className="flex items-center justify-end gap-2.5 pt-2 border-t border-slate-100 dark:border-slate-800">
              <button
                type="button"
                disabled={exportingExcel}
                onClick={() => setShowExportModal(false)}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors disabled:opacity-40"
              >
                {exportCompletedInfo ? 'Fechar' : 'Cancelar'}
              </button>

              <button
                type="button"
                disabled={exportingExcel}
                onClick={() => handleExportExcel(exportIncludeUncounted)}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold shadow-sm transition-colors disabled:opacity-50"
              >
                {exportingExcel ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Exportando ({exportProgress}%)...
                  </>
                ) : (
                  <>
                    <Download className="h-4 w-4" />
                    {exportCompletedInfo ? 'Gerar Relatório Novamente' : 'Iniciar Exportação Segura'}
                  </>
                )}
              </button>
            </div>
          </motion.div>
        </div>
      )}
    </div>
  );
}
