'use client';

import React, { useState, useEffect, useRef } from 'react';
import {
  MapPin,
  Upload,
  Barcode,
  Search,
  Plus,
  Trash2,
  Edit,
  Download,
  CheckCircle2,
  AlertCircle,
  RefreshCw,
  Wifi,
  WifiOff,
  Layers,
  ArrowRight,
  Database,
  Smartphone,
  FileSpreadsheet,
  X,
  Volume2,
  VolumeX,
  Star,
  CloudUpload,
  CloudDownload,
  Minus,
  Zap,
} from 'lucide-react';
import { toast } from 'sonner';
import { getToken } from '@/lib/auth';
import {
  addPendingScan,
  getPendingScans,
  getPendingScansCount,
  removePendingScan,
  clearPendingScans,
  playSuccessBeep,
  playWarningBeep,
  PendingAddressScanRecord,
} from '@/lib/addressingIndexedDb';

interface Branch {
  id: number;
  nome: string;
  cod_empresa: string;
  cod_filial: string;
  cod_local?: string | null;
  cod_local_estoque?: string[] | null;
  active: boolean;
}

interface ProductAddressItem {
  id: number;
  company_id: number;
  branch_id: number;
  cod_local_estoque?: string | null;
  isbn: string;
  horus_cod_item?: string | null;
  title?: string | null;
  address: string;
  quantity: number;
  is_default: boolean;
  horus_synced_at?: string | null;
  notes?: string | null;
  created_at: string;
  updated_at: string;
  branch_name?: string | null;
  creator_name?: string | null;
  total_isbn_quantity?: number;
  isbn_address_count?: number;
}

interface HorusSyncSummary {
  attempted: boolean;
  mode?: string;
  updated: number;
  inserted: number;
  not_found: number;
  cronuz_synced_from_horus?: number;
  not_found_sample: string[];
  errors: string[];
}

interface UploadSummary {
  total_rows: number;
  inserted: number;
  updated: number;
  skipped: number;
  errors: string[];
  horus_sync?: HorusSyncSummary | null;
}

function getBranchLocals(branch?: Branch): string[] {
  if (!branch) return [];
  const list: string[] = [];
  if (Array.isArray(branch.cod_local_estoque)) {
    for (const l of branch.cod_local_estoque) {
      const s = String(l || '').trim();
      if (s && !list.includes(s)) list.push(s);
    }
  }
  if (branch.cod_local) {
    const s = String(branch.cod_local).trim();
    if (s && !list.includes(s)) list.unshift(s);
  }
  return list;
}

export default function AddressingPage() {
  const [activeTab, setActiveTab] = useState<'gestao' | 'planilha' | 'coletor'>('gestao');
  const [branches, setBranches] = useState<Branch[]>([]);
  const [horusDirectEnabled, setHorusDirectEnabled] = useState(false);

  // Status de conexão
  const [isOnline, setIsOnline] = useState<boolean>(true);

  // ─── ABA 1: GESTÃO & LISTA ──────────────────────────────────────────────
  const [addresses, setAddresses] = useState<ProductAddressItem[]>([]);
  const [loadingAddresses, setLoadingAddresses] = useState(false);
  const [search, setSearch] = useState('');
  const [selectedBranchFilter, setSelectedBranchFilter] = useState<string>('');
  const [selectedLocalFilter, setSelectedLocalFilter] = useState<string>('');
  const [onlyDefaultFilter, setOnlyDefaultFilter] = useState<boolean>(false);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [totalCount, setTotalCount] = useState(0);

  // Seleção múltipla para exclusão em lote
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [batchDeleting, setBatchDeleting] = useState(false);

  // Modal Novo/Editar Endereço
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<ProductAddressItem | null>(null);
  const [modalBranchId, setModalBranchId] = useState<string>('');
  const [modalLocalEstoque, setModalLocalEstoque] = useState<string>('');
  const [modalIsbn, setModalIsbn] = useState<string>('');
  const [modalTitle, setModalTitle] = useState<string>('');
  const [modalCodItem, setModalCodItem] = useState<string>('');
  const [modalAddress, setModalAddress] = useState<string>('');
  const [modalQuantity, setModalQuantity] = useState<number>(0);
  const [modalIsDefault, setModalIsDefault] = useState<boolean>(true);
  const [modalSyncHorus, setModalSyncHorus] = useState<boolean>(true);
  const [modalHorusMode, setModalHorusMode] = useState<'replace' | 'append'>('replace');
  const [modalNotes, setModalNotes] = useState<string>('');
  const [savingAddress, setSavingAddress] = useState(false);

  // Modal Horus Direct (Importar Gavetas / Subir Gavetas -> Horus)
  const [horusActionModal, setHorusActionModal] = useState<'push' | 'import' | null>(null);
  const [horusActionBranchId, setHorusActionBranchId] = useState<string>('');
  const [horusActionLocal, setHorusActionLocal] = useState<string>('');
  const [horusActionMode, setHorusActionMode] = useState<'replace' | 'append'>('replace');
  const [horusImportOverwrite, setHorusImportOverwrite] = useState<boolean>(false);
  const [runningHorusAction, setRunningHorusAction] = useState<boolean>(false);

  // ─── ABA 2: IMPORTAÇÃO PLANILHA ─────────────────────────────────────────
  const [uploadBranchId, setUploadBranchId] = useState<string>('');
  const [uploadLocalEstoque, setUploadLocalEstoque] = useState<string>('');
  const [uploadMode, setUploadMode] = useState<'append' | 'replace'>('append');
  const [uploadSyncHorus, setUploadSyncHorus] = useState<boolean>(true);
  const [uploadHorusMode, setUploadHorusMode] = useState<'replace' | 'append'>('replace');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadSummary, setUploadSummary] = useState<UploadSummary | null>(null);

  // ─── ABA 3: COLETOR MOBILE ──────────────────────────────────────────────
  const [collectorBranchId, setCollectorBranchId] = useState<string>('');
  const [collectorLocalEstoque, setCollectorLocalEstoque] = useState<string>('');
  const [collectorBaseAddress, setCollectorBaseAddress] = useState<string>('');
  const [collectorIsbnInput, setCollectorIsbnInput] = useState<string>('');
  const [collectorQtyInput, setCollectorQtyInput] = useState<number>(1);
  const [collectorIsDefault, setCollectorIsDefault] = useState<boolean>(false);
  const [collectorSyncHorus, setCollectorSyncHorus] = useState<boolean>(true);
  const [collectorHorusMode, setCollectorHorusMode] = useState<'replace' | 'append'>('replace');
  const [collectorInstantOnline, setCollectorInstantOnline] = useState<boolean>(false);
  const [collectorTitleInput, setCollectorTitleInput] = useState<string>('');
  const [collectorNotesInput, setCollectorNotesInput] = useState<string>('');
  const [soundEnabled, setSoundEnabled] = useState<boolean>(true);
  const [pendingScans, setPendingScans] = useState<PendingAddressScanRecord[]>([]);
  const [pendingCount, setPendingCount] = useState<number>(0);
  const [syncingBatch, setSyncingBatch] = useState<boolean>(false);
  const [lastMobileHorusSync, setLastMobileHorusSync] = useState<HorusSyncSummary | null>(null);

  const isbnScanInputRef = useRef<HTMLInputElement>(null);
  const apiUrl = process.env.NEXT_PUBLIC_API_URL || '';

  // Monitora status online/offline nativo
  useEffect(() => {
    setIsOnline(typeof navigator !== 'undefined' ? navigator.onLine : true);

    const handleOnline = () => {
      setIsOnline(true);
      toast.success('Conexão restabelecida.');
    };
    const handleOffline = () => {
      setIsOnline(false);
      toast.warning('Você está offline. Os bips serão salvos localmente.');
    };

    window.addEventListener('online', handleOnline);
    window.addEventListener('offline', handleOffline);

    return () => {
      window.removeEventListener('online', handleOnline);
      window.removeEventListener('offline', handleOffline);
    };
  }, []);

  // Carrega filiais e status Horus Direct
  useEffect(() => {
    fetchBranchesAndHorusStatus();
  }, []);

  async function fetchBranchesAndHorusStatus() {
    try {
      const token = getToken();
      const [brRes, horusRes] = await Promise.all([
        fetch(`${apiUrl}/logistics/branches`, {
          headers: { Authorization: `Bearer ${token}` },
        }),
        fetch(`${apiUrl}/addressing/horus-status`, {
          headers: { Authorization: `Bearer ${token}` },
        }),
      ]);

      let activeOnly: Branch[] = [];
      if (horusRes.ok) {
        const hData = await horusRes.json();
        const enabled = Boolean(hData.horus_sql_enabled);
        setHorusDirectEnabled(enabled);
        setUploadSyncHorus(enabled);
        setCollectorSyncHorus(enabled);
        setModalSyncHorus(enabled);
        if (Array.isArray(hData.branches) && hData.branches.length > 0) {
          activeOnly = hData.branches;
        }
      }
      if (activeOnly.length === 0 && brRes.ok) {
        const data: Branch[] = await brRes.json();
        activeOnly = data.filter((b) => b.active);
      }

      setBranches(activeOnly);
      if (activeOnly.length > 0) {
        const firstId = String(activeOnly[0].id);
        const firstLoc = getBranchLocals(activeOnly[0])[0] || '';
        if (!uploadBranchId) {
          setUploadBranchId(firstId);
          setUploadLocalEstoque(firstLoc);
        }
        if (!collectorBranchId) {
          setCollectorBranchId(firstId);
          setCollectorLocalEstoque(firstLoc);
        }
        if (!horusActionBranchId) {
          setHorusActionBranchId(firstId);
          setHorusActionLocal(firstLoc);
        }
      }
    } catch {
      toast.error('Não foi possível carregar as filiais.');
    }
  }

  // Carrega lista de endereços quando estiver na aba de Gestão
  useEffect(() => {
    if (activeTab === 'gestao') {
      fetchAddresses();
    }
  }, [activeTab, page, selectedBranchFilter, selectedLocalFilter, onlyDefaultFilter]);

  async function fetchAddresses() {
    setLoadingAddresses(true);
    try {
      const token = getToken();
      const params = new URLSearchParams({
        page: String(page),
        per_page: '50',
      });
      if (selectedBranchFilter) params.append('branch_id', selectedBranchFilter);
      if (selectedLocalFilter) params.append('cod_local_estoque', selectedLocalFilter);
      if (onlyDefaultFilter) params.append('only_default', 'true');
      if (search.trim()) params.append('search', search.trim());

      const res = await fetch(`${apiUrl}/addressing?${params.toString()}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setAddresses(data.items || []);
        setTotalPages(data.pages || 1);
        setTotalCount(data.total || 0);
      } else {
        toast.error('Erro ao carregar endereços.');
      }
    } catch {
      toast.error('Falha de conexão ao buscar endereçamentos.');
    } finally {
      setLoadingAddresses(false);
    }
  }

  // Atualiza fila do IndexedDB quando entrar no coletor
  useEffect(() => {
    if (activeTab === 'coletor') {
      refreshPendingQueue();
      setTimeout(() => isbnScanInputRef.current?.focus(), 150);
    }
  }, [activeTab, collectorBranchId]);

  async function refreshPendingQueue() {
    try {
      const bId = collectorBranchId ? Number(collectorBranchId) : undefined;
      const scans = await getPendingScans(bId);
      setPendingScans(scans);
      const total = await getPendingScansCount();
      setPendingCount(total);
    } catch (err) {
      console.error('Erro ao acessar fila IndexedDB:', err);
    }
  }

  // ─── Ações da Aba Gestão ────────────────────────────────────────────────
  function handleSearchSubmit(e: React.FormEvent) {
    e.preventDefault();
    setPage(1);
    fetchAddresses();
  }

  function handleOpenCreateModal() {
    setEditingItem(null);
    const defaultBr = branches[0];
    setModalBranchId(defaultBr ? String(defaultBr.id) : '');
    setModalLocalEstoque(getBranchLocals(defaultBr)[0] || '');
    setModalIsbn('');
    setModalTitle('');
    setModalCodItem('');
    setModalAddress('');
    setModalQuantity(1);
    setModalIsDefault(true);
    setModalSyncHorus(horusDirectEnabled);
    setModalNotes('');
    setIsModalOpen(true);
  }

  function handleOpenEditModal(item: ProductAddressItem) {
    setEditingItem(item);
    setModalBranchId(String(item.branch_id));
    setModalLocalEstoque(item.cod_local_estoque || '');
    setModalIsbn(item.isbn);
    setModalTitle(item.title || '');
    setModalCodItem(item.horus_cod_item || '');
    setModalAddress(item.address);
    setModalQuantity(item.quantity ?? 0);
    setModalIsDefault(Boolean(item.is_default));
    setModalSyncHorus(horusDirectEnabled && Boolean(item.is_default));
    setModalNotes(item.notes || '');
    setIsModalOpen(true);
  }

  async function handleSaveModal(e: React.FormEvent) {
    e.preventDefault();
    if (!modalBranchId || !modalIsbn.trim() || !modalAddress.trim()) {
      toast.error('Preencha os campos obrigatórios (Filial, ISBN e Endereço).');
      return;
    }

    setSavingAddress(true);
    try {
      const token = getToken();
      const payload = {
        branch_id: Number(modalBranchId),
        cod_local_estoque: modalLocalEstoque.trim() || null,
        isbn: modalIsbn.trim(),
        title: modalTitle.trim() || null,
        horus_cod_item: modalCodItem.trim() || null,
        address: modalAddress.trim().toUpperCase(),
        quantity: Math.max(0, Number(modalQuantity) || 0),
        is_default: modalIsDefault,
        notes: modalNotes.trim() || null,
        sync_horus: horusDirectEnabled && modalSyncHorus,
        horus_mode: modalHorusMode,
      };

      const url = editingItem ? `${apiUrl}/addressing/${editingItem.id}` : `${apiUrl}/addressing`;
      const method = editingItem ? 'PUT' : 'POST';

      const res = await fetch(url, {
        method,
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(payload),
      });

      if (res.ok) {
        const result = await res.json();
        const hs: HorusSyncSummary | null = result.horus_sync;
        if (hs?.attempted) {
          if (hs.updated > 0 || hs.inserted > 0) {
            toast.success('Endereço salvo no Cronuz e gaveta atualizada direto no Horus!');
          } else if (hs.not_found > 0) {
            toast.warning('Salvo no Cronuz, porém o ISBN não foi localizado no Horus para atualizar a gaveta.');
          } else {
            toast.success(result.message || 'Endereço salvo.');
          }
        } else {
          toast.success(result.message || 'Endereço salvo com sucesso.');
        }
        setIsModalOpen(false);
        fetchAddresses();
      } else {
        const err = await res.json();
        toast.error(err.detail || 'Erro ao salvar endereço.');
      }
    } catch {
      toast.error('Falha de conexão.');
    } finally {
      setSavingAddress(false);
    }
  }

  async function handleSetDefault(item: ProductAddressItem) {
    try {
      const token = getToken();
      const res = await fetch(`${apiUrl}/addressing/${item.id}/set-default`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ sync_horus: horusDirectEnabled }),
      });
      if (res.ok) {
        const result = await res.json();
        const hs: HorusSyncSummary | null = result.horus_sync;
        if (hs?.attempted && (hs.updated > 0 || hs.inserted > 0)) {
          toast.success(`"${item.address}" definido como Padrão e atualizado na gaveta do Horus!`);
        } else {
          toast.success(result.message || 'Endereço padrão atualizado.');
        }
        fetchAddresses();
      } else {
        const err = await res.json();
        toast.error(err.detail || 'Erro ao definir endereço padrão.');
      }
    } catch {
      toast.error('Falha de conexão ao definir endereço padrão.');
    }
  }

  async function handleHorusBatchAction(e: React.FormEvent) {
    e.preventDefault();
    if (!horusActionModal || !horusActionBranchId || !horusActionLocal.trim()) {
      toast.error('Selecione a Filial e o Local de Estoque.');
      return;
    }

    setRunningHorusAction(true);
    try {
      const token = getToken();
      const endpoint =
        horusActionModal === 'push'
          ? `${apiUrl}/addressing/sync-horus`
          : `${apiUrl}/addressing/import-from-horus`;

      const body =
        horusActionModal === 'push'
          ? {
              branch_id: Number(horusActionBranchId),
              cod_local_estoque: horusActionLocal.trim(),
              only_unsynced: false,
              horus_mode: horusActionMode,
            }
          : {
              branch_id: Number(horusActionBranchId),
              cod_local_estoque: horusActionLocal.trim(),
              overwrite_existing: horusImportOverwrite,
            };

      const res = await fetch(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(body),
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || 'Erro na operação Horus Direct.');
      }

      toast.success(data.message || 'Operação concluída com sucesso!');
      setHorusActionModal(null);
      fetchAddresses();
    } catch (err: any) {
      toast.error(err.message || 'Falha na comunicação com o Horus Direct.');
    } finally {
      setRunningHorusAction(false);
    }
  }

  async function handleDeleteSingle(id: number) {
    if (!confirm('Deseja realmente excluir este endereço?')) return;
    try {
      const token = getToken();
      const res = await fetch(`${apiUrl}/addressing/${id}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        toast.success('Endereço removido.');
        fetchAddresses();
      } else {
        toast.error('Erro ao excluir endereço.');
      }
    } catch {
      toast.error('Falha de conexão.');
    }
  }

  async function handleBatchDelete() {
    if (selectedIds.length === 0) return;
    if (!confirm(`Deseja realmente excluir os ${selectedIds.length} endereços selecionados?`)) return;

    setBatchDeleting(true);
    try {
      const token = getToken();
      const res = await fetch(`${apiUrl}/addressing/batch/delete`, {
        method: 'DELETE',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(selectedIds),
      });
      if (res.ok) {
        toast.success(`${selectedIds.length} endereços removidos.`);
        setSelectedIds([]);
        fetchAddresses();
      } else {
        toast.error('Erro ao excluir em lote.');
      }
    } catch {
      toast.error('Falha de conexão ao excluir.');
    } finally {
      setBatchDeleting(false);
    }
  }

  function handleToggleSelectAll() {
    if (selectedIds.length === addresses.length) {
      setSelectedIds([]);
    } else {
      setSelectedIds(addresses.map((a) => a.id));
    }
  }

  function handleToggleSelectOne(id: number) {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((i) => i !== id) : [...prev, id]));
  }

  // ─── Ações da Aba Importação de Planilha ─────────────────────────────────
  function handleFileSelect(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;

    const MAX_SIZE = 10 * 1024 * 1024;
    if (file.size > MAX_SIZE) {
      toast.error(
        `O arquivo excede o limite máximo permitido de 10 MB (${(file.size / (1024 * 1024)).toFixed(1)} MB).`
      );
      e.target.value = '';
      setSelectedFile(null);
      return;
    }

    const nameLower = file.name.toLowerCase();
    if (!nameLower.endsWith('.xlsx') && !nameLower.endsWith('.csv')) {
      toast.error('Formato inválido. Selecione um arquivo Excel (.xlsx) ou CSV.');
      e.target.value = '';
      setSelectedFile(null);
      return;
    }

    setSelectedFile(file);
    setUploadSummary(null);
  }

  async function handleDownloadTemplate() {
    try {
      const token = getToken();
      const res = await fetch(`${apiUrl}/addressing/template`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error('Falha ao baixar modelo.');
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'modelo_enderecamento_produtos.xlsx';
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
      toast.success('Planilha modelo baixada com sucesso.');
    } catch {
      toast.error('Erro ao baixar modelo de planilha.');
    }
  }

  async function handleUploadSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedFile) {
      toast.error('Selecione uma planilha para envio.');
      return;
    }
    if (!uploadBranchId) {
      toast.error('Selecione a filial de destino do endereçamento.');
      return;
    }

    setUploading(true);
    setUploadSummary(null);

    try {
      const token = getToken();
      const formData = new FormData();
      formData.append('file', selectedFile);
      formData.append('branch_id', uploadBranchId);
      if (uploadLocalEstoque) formData.append('cod_local_estoque', uploadLocalEstoque);
      formData.append('mode', uploadMode);
      formData.append('sync_horus', String(horusDirectEnabled && uploadSyncHorus));
      formData.append('horus_mode', uploadHorusMode);

      const res = await fetch(`${apiUrl}/addressing/upload`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        body: formData,
      });

      if (res.ok) {
        const summary: UploadSummary = await res.json();
        setUploadSummary(summary);
        const hsMsg = summary.horus_sync?.attempted
          ? ` | Horus: ${summary.horus_sync.updated} atualizados, ${summary.horus_sync.inserted} criados`
          : '';
        toast.success(
          `Importação finalizada! ${summary.inserted} inseridos, ${summary.updated} atualizados.${hsMsg}`
        );
        setSelectedFile(null);
        fetchAddresses();
      } else {
        const err = await res.json();
        toast.error(err.detail || 'Falha ao processar planilha.');
      }
    } catch {
      toast.error('Erro de conexão durante o upload.');
    } finally {
      setUploading(false);
    }
  }

  // ─── Ações da Aba Coletor Mobile (Bipagem Offline + Envio Direto Horus) ──
  async function handleCollectorScanSubmit(e: React.FormEvent) {
    e.preventDefault();
    const cleanIsbn = collectorIsbnInput.trim();
    const cleanAddr = collectorBaseAddress.trim().toUpperCase();
    const qty = Math.max(1, Number(collectorQtyInput) || 1);

    if (!collectorBranchId) {
      toast.error('Selecione uma filial antes de bipar.');
      if (soundEnabled) playWarningBeep();
      return;
    }

    if (!cleanAddr) {
      toast.error('Defina o Endereço / Prateleira atual antes de bipar.');
      if (soundEnabled) playWarningBeep();
      return;
    }

    if (!cleanIsbn) {
      if (soundEnabled) playWarningBeep();
      return;
    }

    const currentBranch = branches.find((b) => b.id === Number(collectorBranchId));

    // Modo Envio Imediato Online (grava direto no Cronuz + Horus Direct se marcado)
    if (collectorInstantOnline && isOnline) {
      setSyncingBatch(true);
      try {
        const token = getToken();
        const res = await fetch(`${apiUrl}/addressing/sync-batch`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            items: [
              {
                branch_id: Number(collectorBranchId),
                cod_local_estoque: collectorLocalEstoque.trim() || null,
                isbn: cleanIsbn,
                title: collectorTitleInput.trim() || null,
                address: cleanAddr,
                quantity: qty,
                is_default: collectorIsDefault,
                notes: collectorNotesInput.trim() || null,
                scanned_at: new Date().toISOString(),
              },
            ],
            mode: 'append',
            sync_horus: horusDirectEnabled && collectorSyncHorus,
            horus_mode: collectorHorusMode,
          }),
        });
        if (!res.ok) {
          const err = await res.json();
          throw new Error(err.detail || 'Falha ao gravar online.');
        }
        const result = await res.json();
        if (result.horus_sync) setLastMobileHorusSync(result.horus_sync);
        if (soundEnabled) playSuccessBeep();
        const horusTag =
          result.horus_sync?.attempted && (result.horus_sync.updated > 0 || result.horus_sync.inserted > 0)
            ? ' · Gaveta atualizada no Horus!'
            : '';
        toast.success(`Gravado: ${cleanIsbn} (${qty} un.) → ${cleanAddr}${horusTag}`);
        setCollectorIsbnInput('');
        setCollectorTitleInput('');
        setCollectorQtyInput(1);
        isbnScanInputRef.current?.focus();
        return;
      } catch (err: any) {
        if (soundEnabled) playWarningBeep();
        toast.error(err.message || 'Erro no envio imediato. Salvando na fila local...');
      } finally {
        setSyncingBatch(false);
      }
    }

    // Modo Padrão (Offline-First / Fila IndexedDB)
    try {
      await addPendingScan({
        branch_id: Number(collectorBranchId),
        branch_name: currentBranch?.nome,
        cod_local_estoque: collectorLocalEstoque.trim() || undefined,
        address: cleanAddr,
        isbn: cleanIsbn,
        quantity: qty,
        is_default: collectorIsDefault,
        title: collectorTitleInput.trim() || undefined,
        notes: collectorNotesInput.trim() || undefined,
      });

      if (soundEnabled) playSuccessBeep();
      toast.success(`Bipado: ${cleanIsbn} (${qty} un.) → ${cleanAddr}`);

      setCollectorIsbnInput('');
      setCollectorTitleInput('');
      setCollectorQtyInput(1);
      isbnScanInputRef.current?.focus();

      refreshPendingQueue();
    } catch (err) {
      console.error(err);
      if (soundEnabled) playWarningBeep();
      toast.error('Erro ao gravar bip na fila offline.');
    }
  }

  async function handleSyncBatch() {
    if (pendingScans.length === 0) {
      toast.info('Nenhum item pendente para sincronizar.');
      return;
    }

    if (!isOnline) {
      toast.error('Você está sem conexão com a internet. Conecte-se para sincronizar.');
      return;
    }

    setSyncingBatch(true);
    setLastMobileHorusSync(null);
    try {
      const token = getToken();
      const itemsToSync = pendingScans.map((s) => ({
        branch_id: s.branch_id,
        cod_local_estoque: s.cod_local_estoque,
        isbn: s.isbn,
        horus_cod_item: s.horus_cod_item,
        title: s.title,
        address: s.address,
        quantity: s.quantity ?? 1,
        is_default: Boolean(s.is_default),
        notes: s.notes,
        scanned_at: s.scanned_at,
      }));

      const res = await fetch(`${apiUrl}/addressing/sync-batch`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          items: itemsToSync,
          mode: 'append',
          sync_horus: horusDirectEnabled && collectorSyncHorus,
          horus_mode: collectorHorusMode,
        }),
      });

      if (res.ok) {
        const result = await res.json();
        if (result.horus_sync) setLastMobileHorusSync(result.horus_sync);
        const hsMsg = result.horus_sync?.attempted
          ? ` | Horus: ${result.horus_sync.updated} atualizados, ${result.horus_sync.inserted} criados`
          : '';
        toast.success(
          `Sincronizado! ${result.inserted_count} novos, ${result.updated_count} atualizados.${hsMsg}`
        );
        await clearPendingScans();
        await refreshPendingQueue();
        fetchAddresses();
      } else {
        const err = await res.json();
        toast.error(err.detail || 'Erro ao sincronizar fila com o servidor.');
      }
    } catch {
      toast.error('Falha na comunicação com o servidor.');
    } finally {
      setSyncingBatch(false);
    }
  }

  async function handleRemoveLocalItem(clientUuid: string) {
    try {
      await removePendingScan(clientUuid);
      await refreshPendingQueue();
      toast.info('Item removido da fila local.');
    } catch {
      toast.error('Erro ao remover item local.');
    }
  }

  async function handleClearAllLocal() {
    if (!confirm('Deseja descartar todos os itens da fila local não sincronizados?')) return;
    try {
      await clearPendingScans();
      await refreshPendingQueue();
      toast.info('Fila local limpa.');
    } catch {
      toast.error('Erro ao limpar fila.');
    }
  }

  const selectedUploadBranch = branches.find((b) => b.id === Number(uploadBranchId));
  const selectedCollectorBranch = branches.find((b) => b.id === Number(collectorBranchId));
  const selectedFilterBranch = branches.find((b) => b.id === Number(selectedBranchFilter));
  const selectedModalBranch = branches.find((b) => b.id === Number(modalBranchId));
  const selectedHorusActionBranch = branches.find((b) => b.id === Number(horusActionBranchId));

  const uploadLocals = getBranchLocals(selectedUploadBranch);
  const collectorLocals = getBranchLocals(selectedCollectorBranch);
  const filterLocals = getBranchLocals(selectedFilterBranch);
  const modalLocals = getBranchLocals(selectedModalBranch);
  const horusActionLocals = getBranchLocals(selectedHorusActionBranch);

  return (
    <div className="space-y-6 pb-20">
      {/* ─── HEADER PRINCIPAL COM STATUS ONLINE/OFFLINE & HORUS DIRECT ─── */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-white dark:bg-slate-900 p-5 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-xs">
        <div className="flex items-center gap-3">
          <div className="w-12 h-12 rounded-xl bg-indigo-50 dark:bg-indigo-950/60 text-indigo-600 dark:text-indigo-400 flex items-center justify-center shrink-0 shadow-xs">
            <MapPin className="w-6 h-6" />
          </div>
          <div>
            <h1 className="text-xl font-bold text-slate-800 dark:text-slate-100 flex items-center gap-2 flex-wrap">
              Endereçamento de Produtos
              {horusDirectEnabled && (
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-bold bg-indigo-50 dark:bg-indigo-950 text-indigo-700 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800">
                  <Database className="w-3.5 h-3.5" />
                  Horus Direct Conectado
                </span>
              )}
            </h1>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              Multi-endereço com saldo distribuído no Cronuz e sincronização do endereço padrão para gavetas no Horus.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2.5 self-start sm:self-center">
          <div
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold ${
              isOnline
                ? 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-800'
                : 'bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-400 border border-amber-200 dark:border-amber-800 animate-pulse'
            }`}
          >
            {isOnline ? <Wifi className="w-3.5 h-3.5" /> : <WifiOff className="w-3.5 h-3.5" />}
            <span>{isOnline ? 'Online' : 'Offline'}</span>
          </div>

          {pendingCount > 0 && (
            <div className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full text-xs font-bold bg-indigo-100 dark:bg-indigo-950 text-indigo-700 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800">
              <Database className="w-3.5 h-3.5" />
              <span>{pendingCount} pendente(s)</span>
            </div>
          )}
        </div>
      </div>

      {/* ─── NAVEGAÇÃO POR ABAS (MOBILE FIRST) ─── */}
      <div className="flex overflow-x-auto gap-2 p-1.5 bg-slate-100 dark:bg-slate-800/60 rounded-2xl border border-slate-200 dark:border-slate-800">
        <button
          onClick={() => setActiveTab('gestao')}
          className={`flex items-center gap-2 px-4 py-2.5 rounded-xl font-medium text-[13px] sm:text-sm whitespace-nowrap transition-all flex-1 justify-center ${
            activeTab === 'gestao'
              ? 'bg-white dark:bg-slate-900 text-indigo-600 dark:text-indigo-400 shadow-xs font-bold'
              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
          }`}
        >
          <Layers className="w-4 h-4" />
          <span>Gestão de Endereços</span>
        </button>

        <button
          onClick={() => setActiveTab('planilha')}
          className={`flex items-center gap-2 px-4 py-2.5 rounded-xl font-medium text-[13px] sm:text-sm whitespace-nowrap transition-all flex-1 justify-center ${
            activeTab === 'planilha'
              ? 'bg-white dark:bg-slate-900 text-indigo-600 dark:text-indigo-400 shadow-xs font-bold'
              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
          }`}
        >
          <FileSpreadsheet className="w-4 h-4" />
          <span>Importar Planilha</span>
        </button>

        <button
          onClick={() => setActiveTab('coletor')}
          className={`flex items-center gap-2 px-4 py-2.5 rounded-xl font-medium text-[13px] sm:text-sm whitespace-nowrap transition-all flex-1 justify-center relative ${
            activeTab === 'coletor'
              ? 'bg-white dark:bg-slate-900 text-indigo-600 dark:text-indigo-400 shadow-xs font-bold'
              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
          }`}
        >
          <Smartphone className="w-4 h-4" />
          <span>Coletor Mobile</span>
          {pendingCount > 0 && (
            <span className="w-2 h-2 rounded-full bg-indigo-500 absolute top-2 right-2" />
          )}
        </button>
      </div>

      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* ─── ABA 1: GESTÃO & LISTAGEM ──────────────────────────────────── */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      {activeTab === 'gestao' && (
        <div className="space-y-4">
          <div className="bg-white dark:bg-slate-900 p-4 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-xs space-y-4">
            <form onSubmit={handleSearchSubmit} className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              <div>
                <label className="block text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider mb-1">
                  Filial
                </label>
                <select
                  value={selectedBranchFilter}
                  onChange={(e) => {
                    setSelectedBranchFilter(e.target.value);
                    setSelectedLocalFilter('');
                    setPage(1);
                  }}
                  className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2.5 focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
                >
                  <option value="">Todas as Filiais</option>
                  {branches.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.nome} (Emp {b.cod_empresa} / Fil {b.cod_filial})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider mb-1">
                  Local de Estoque
                </label>
                <select
                  value={selectedLocalFilter}
                  onChange={(e) => {
                    setSelectedLocalFilter(e.target.value);
                    setPage(1);
                  }}
                  disabled={!selectedBranchFilter || filterLocals.length === 0}
                  className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2.5 focus:outline-hidden focus:ring-2 focus:ring-indigo-500 disabled:opacity-50"
                >
                  <option value="">Todos os Locais</option>
                  {filterLocals.map((loc) => (
                    <option key={loc} value={loc}>
                      Local {loc}
                    </option>
                  ))}
                </select>
              </div>

              <div className="sm:col-span-2">
                <label className="block text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider mb-1">
                  Buscar ISBN, Título ou Endereço
                </label>
                <div className="flex gap-2">
                  <div className="relative flex-1">
                    <Search className="w-4 h-4 absolute left-3 top-3 text-slate-400" />
                    <input
                      type="text"
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      placeholder="Ex: 97885..., RUA-A, O Alquimista..."
                      className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 pl-9 pr-3 py-2.5 focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
                    />
                  </div>
                  <button
                    type="submit"
                    className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-[13px] font-bold transition-colors shrink-0"
                  >
                    Filtrar
                  </button>
                </div>
              </div>
            </form>

            {/* Linha de Botões de Ação */}
            <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100 dark:border-slate-800">
              <div className="flex flex-wrap items-center gap-3">
                {selectedIds.length > 0 && (
                  <button
                    onClick={handleBatchDelete}
                    disabled={batchDeleting}
                    className="inline-flex items-center gap-1.5 px-3 py-2 bg-red-50 dark:bg-red-950/40 text-red-600 dark:text-red-400 hover:bg-red-100 dark:hover:bg-red-900/60 rounded-xl text-xs font-bold transition-colors"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    <span>Excluir Selecionados ({selectedIds.length})</span>
                  </button>
                )}

                <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600 dark:text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={onlyDefaultFilter}
                    onChange={(e) => {
                      setOnlyDefaultFilter(e.target.checked);
                      setPage(1);
                    }}
                    className="rounded border-slate-300 text-amber-500 focus:ring-amber-500"
                  />
                  <span>Apenas Endereço Padrão (Horus)</span>
                </label>

                <span className="text-xs text-slate-500 dark:text-slate-400">
                  Total: <strong>{totalCount}</strong> registro(s)
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {horusDirectEnabled && (
                  <>
                    <button
                      type="button"
                      onClick={() => {
                        if (selectedBranchFilter) {
                          setHorusActionBranchId(selectedBranchFilter);
                          const br = branches.find((b) => String(b.id) === selectedBranchFilter);
                          setHorusActionLocal(selectedLocalFilter || getBranchLocals(br)[0] || '');
                        }
                        setHorusActionModal('import');
                      }}
                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 text-xs font-bold transition-colors"
                      title="Puxar gavetas preenchidas do Horus para o Cronuz"
                    >
                      <CloudDownload className="w-4 h-4 text-teal-600" />
                      <span>Importar Gavetas Horus</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        if (selectedBranchFilter) {
                          setHorusActionBranchId(selectedBranchFilter);
                          const br = branches.find((b) => String(b.id) === selectedBranchFilter);
                          setHorusActionLocal(selectedLocalFilter || getBranchLocals(br)[0] || '');
                        }
                        setHorusActionModal('push');
                      }}
                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-indigo-200 dark:border-indigo-800 bg-indigo-50 dark:bg-indigo-950/40 hover:bg-indigo-100 dark:hover:bg-indigo-900/60 text-indigo-700 dark:text-indigo-300 text-xs font-bold transition-colors"
                      title="Enviar gavetas concatenadas (GAV1 | GAV2) para o Horus Direct"
                    >
                      <CloudUpload className="w-4 h-4" />
                      <span>Subir Gavetas → Horus</span>
                    </button>
                  </>
                )}

                <button
                  onClick={fetchAddresses}
                  disabled={loadingAddresses}
                  className="p-2 text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 rounded-xl border border-slate-200 dark:border-slate-700 transition-colors"
                  title="Atualizar lista"
                >
                  <RefreshCw className={`w-4 h-4 ${loadingAddresses ? 'animate-spin' : ''}`} />
                </button>
                <button
                  onClick={handleOpenCreateModal}
                  className="inline-flex items-center gap-1.5 px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-[13px] font-bold shadow-xs transition-colors"
                >
                  <Plus className="w-4 h-4" />
                  <span>Novo Endereço</span>
                </button>
              </div>
            </div>
          </div>

          {/* Tabela de Dados */}
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-xs overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-slate-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-800/30 text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
                    <th className="py-3 px-4 w-10 text-center">
                      <input
                        type="checkbox"
                        checked={addresses.length > 0 && selectedIds.length === addresses.length}
                        onChange={handleToggleSelectAll}
                        className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                      />
                    </th>
                    <th className="py-3 px-4">Produto (ISBN / Título)</th>
                    <th className="py-3 px-4">Filial / Local</th>
                    <th className="py-3 px-4 text-center">Endereço / Gaveta</th>
                    <th className="py-3 px-4 text-center">Qtd / Saldo Dividido</th>
                    <th className="py-3 px-4">Observações</th>
                    <th className="py-3 px-4 text-right">Ações</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-[13px]">
                  {loadingAddresses && (
                    <tr>
                      <td colSpan={7} className="py-12 text-center text-slate-400 text-xs">
                        <RefreshCw className="w-6 h-6 animate-spin mx-auto mb-2 text-indigo-500" />
                        Carregando endereçamentos...
                      </td>
                    </tr>
                  )}

                  {!loadingAddresses && addresses.length === 0 && (
                    <tr>
                      <td colSpan={7} className="py-12 text-center text-slate-400 text-xs">
                        <MapPin className="w-8 h-8 opacity-30 mx-auto mb-2" />
                        Nenhum produto endereçado encontrado para os filtros selecionados.
                      </td>
                    </tr>
                  )}

                  {!loadingAddresses &&
                    addresses.map((item) => {
                      const isSelected = selectedIds.includes(item.id);
                      const multiCount = item.isbn_address_count || 1;
                      return (
                        <tr
                          key={item.id}
                          className={`hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors ${
                            isSelected ? 'bg-indigo-50/40 dark:bg-indigo-950/20' : ''
                          }`}
                        >
                          <td className="py-3 px-4 text-center">
                            <input
                              type="checkbox"
                              checked={isSelected}
                              onChange={() => handleToggleSelectOne(item.id)}
                              className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                            />
                          </td>
                          <td className="py-3 px-4">
                            <div className="font-semibold text-slate-800 dark:text-slate-100">
                              {item.title || 'Produto sem título'}
                            </div>
                            <div className="flex flex-wrap items-center gap-2 mt-0.5">
                              <span className="font-mono text-xs text-slate-500 dark:text-slate-400">
                                {item.isbn}
                              </span>
                              {item.horus_cod_item && (
                                <span className="text-xs px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-500 font-mono">
                                  Cód: {item.horus_cod_item}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="py-3 px-4">
                            <div className="text-[13px] font-medium text-slate-700 dark:text-slate-300">
                              {item.branch_name || `Filial #${item.branch_id}`}
                            </div>
                            {item.cod_local_estoque && (
                              <span className="text-xs text-slate-400 font-mono">
                                Local {item.cod_local_estoque}
                              </span>
                            )}
                          </td>
                          <td className="py-3 px-4 text-center">
                            <div className="inline-flex flex-col items-center gap-1">
                              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md font-mono text-xs font-bold bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800">
                                <MapPin className="w-3.5 h-3.5 shrink-0 opacity-70" />
                                {item.address}
                              </span>
                              <div className="flex items-center gap-1 flex-wrap justify-center">
                                {item.is_default && (
                                  <span
                                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800"
                                    title="Endereço padrão adotado como Gaveta no Horus"
                                  >
                                    <Star className="w-3 h-3 fill-amber-500 text-amber-500" />
                                    Padrão Horus
                                  </span>
                                )}
                                {item.horus_synced_at && (
                                  <span
                                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800"
                                    title={`Sincronizado no Horus em ${new Date(item.horus_synced_at).toLocaleString('pt-BR')}`}
                                  >
                                    <CheckCircle2 className="w-3 h-3" />
                                    Horus OK
                                  </span>
                                )}
                              </div>
                            </div>
                          </td>
                          <td className="py-3 px-4 text-center">
                            <div className="font-mono font-bold text-slate-800 dark:text-slate-100">
                              {item.quantity} un.
                            </div>
                            {multiCount > 1 && (
                              <div className="text-xs text-indigo-600 dark:text-indigo-400 font-medium mt-0.5">
                                {multiCount} endereços · Total: {item.total_isbn_quantity ?? item.quantity} un.
                              </div>
                            )}
                          </td>
                          <td className="py-3 px-4 text-xs text-slate-500 dark:text-slate-400 max-w-xs truncate">
                            {item.notes || '—'}
                          </td>
                          <td className="py-3 px-4 text-right">
                            <div className="flex items-center justify-end gap-1">
                              {!item.is_default && (
                                <button
                                  type="button"
                                  onClick={() => handleSetDefault(item)}
                                  className="p-1.5 text-slate-400 hover:text-amber-500 rounded-lg hover:bg-amber-50 dark:hover:bg-amber-950/30 transition-colors"
                                  title={
                                    horusDirectEnabled
                                      ? 'Definir como Endereço Padrão e atualizar Gaveta no Horus'
                                      : 'Definir como Endereço Padrão'
                                  }
                                >
                                  <Star className="w-4 h-4" />
                                </button>
                              )}
                              <button
                                type="button"
                                onClick={() => handleOpenEditModal(item)}
                                className="p-1.5 text-slate-500 hover:text-indigo-600 dark:hover:text-indigo-400 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                                title="Editar"
                              >
                                <Edit className="w-4 h-4" />
                              </button>
                              <button
                                type="button"
                                onClick={() => handleDeleteSingle(item.id)}
                                className="p-1.5 text-slate-500 hover:text-red-600 dark:hover:text-red-400 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                                title="Excluir"
                              >
                                <Trash2 className="w-4 h-4" />
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
            </div>

            {totalPages > 1 && (
              <div className="p-4 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between">
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  Página {page} de {totalPages}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    disabled={page === 1}
                    className="px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-xs font-bold disabled:opacity-40"
                  >
                    Anterior
                  </button>
                  <button
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    disabled={page === totalPages}
                    className="px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-xs font-bold disabled:opacity-40"
                  >
                    Próxima
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* ─── ABA 2: IMPORTAÇÃO VIA PLANILHA ─────────────────────────────── */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      {activeTab === 'planilha' && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 bg-white dark:bg-slate-900 p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-xs space-y-6">
            <div>
              <h2 className="text-base font-bold text-slate-800 dark:text-slate-100 flex items-center gap-2">
                <Upload className="w-5 h-5 text-indigo-600" />
                Upload de Planilha de Endereçamento
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                Importe planilhas Excel (.xlsx) ou CSV para atualizar endereços multi-posição e gavetas em lote.
              </p>
            </div>

            <form onSubmit={handleUploadSubmit} className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                    Filial de Destino <span className="text-red-500">*</span>
                  </label>
                  <select
                    value={uploadBranchId}
                    onChange={(e) => {
                      setUploadBranchId(e.target.value);
                      const br = branches.find((b) => String(b.id) === e.target.value);
                      setUploadLocalEstoque(getBranchLocals(br)[0] || '');
                    }}
                    required
                    className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2.5 focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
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
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                    Local de Estoque Padrão {horusDirectEnabled && uploadSyncHorus ? <span className="text-red-500">*</span> : '(Opcional)'}
                  </label>
                  {uploadLocals.length > 0 ? (
                    <select
                      value={uploadLocalEstoque}
                      onChange={(e) => setUploadLocalEstoque(e.target.value)}
                      className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2.5 focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
                    >
                      <option value="">Usar coluna da planilha</option>
                      {uploadLocals.map((loc) => (
                        <option key={loc} value={loc}>
                          Local {loc}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type="text"
                      value={uploadLocalEstoque}
                      onChange={(e) => setUploadLocalEstoque(e.target.value)}
                      placeholder="Ex: 1"
                      className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2.5 focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
                    />
                  )}
                </div>
              </div>

              {/* Modo de Importação */}
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  Modo de Importação no Cronuz
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <label
                    className={`flex items-start gap-3 p-3.5 rounded-xl border cursor-pointer transition-all ${
                      uploadMode === 'append'
                        ? 'border-indigo-500 bg-indigo-50/50 dark:bg-indigo-950/20 text-indigo-900 dark:text-indigo-200'
                        : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-400'
                    }`}
                  >
                    <input
                      type="radio"
                      name="uploadMode"
                      value="append"
                      checked={uploadMode === 'append'}
                      onChange={() => setUploadMode('append')}
                      className="mt-0.5 text-indigo-600 focus:ring-indigo-500"
                    />
                    <div>
                      <div className="text-[13px] font-bold">Acrescentar / Atualizar (Append)</div>
                      <div className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                        Mantém endereços existentes e adiciona/atualiza os da planilha.
                      </div>
                    </div>
                  </label>

                  <label
                    className={`flex items-start gap-3 p-3.5 rounded-xl border cursor-pointer transition-all ${
                      uploadMode === 'replace'
                        ? 'border-amber-500 bg-amber-50/50 dark:bg-amber-950/20 text-amber-900 dark:text-amber-200'
                        : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-400'
                    }`}
                  >
                    <input
                      type="radio"
                      name="uploadMode"
                      value="replace"
                      checked={uploadMode === 'replace'}
                      onChange={() => setUploadMode('replace')}
                      className="mt-0.5 text-amber-600 focus:ring-amber-500"
                    />
                    <div>
                      <div className="text-[13px] font-bold text-amber-600 dark:text-amber-400">
                        Substituir Todos (Overwrite)
                      </div>
                      <div className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                        Apaga os endereços desta filial/local antes de gravar a planilha.
                      </div>
                    </div>
                  </label>
                </div>
              </div>

              {/* Opção Horus Direct */}
              {horusDirectEnabled && (
                <div className="p-4 rounded-xl border border-indigo-200 dark:border-indigo-800 bg-indigo-50/50 dark:bg-indigo-950/25 space-y-3">
                  <label className="flex items-start gap-3 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={uploadSyncHorus}
                      onChange={(e) => setUploadSyncHorus(e.target.checked)}
                      className="mt-0.5 rounded border-indigo-300 text-indigo-600 focus:ring-indigo-500 h-4 w-4"
                    />
                    <div className="text-xs">
                      <div className="font-bold text-indigo-900 dark:text-indigo-200 flex items-center gap-1.5 text-[13px]">
                        <Database className="w-4 h-4" />
                        Atualizar Gavetas direto no Horus
                      </div>
                      <p className="text-indigo-800/80 dark:text-indigo-300/80 mt-0.5">
                        Após importar no Cronuz, envia todas as gavetas de cada ISBN concatenadas (<strong>GAVETA1 | GAVETA2</strong>) direto para o Horus.
                      </p>
                    </div>
                  </label>

                  {uploadSyncHorus && (
                    <div className="pl-7 grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <label
                        className={`flex items-start gap-2 p-2.5 rounded-lg border cursor-pointer text-xs ${
                          uploadHorusMode === 'replace'
                            ? 'border-indigo-500 bg-white dark:bg-slate-900'
                            : 'border-indigo-200/70 dark:border-indigo-800/70 bg-white/50 dark:bg-slate-900/40'
                        }`}
                      >
                        <input
                          type="radio"
                          name="uploadHorusMode"
                          checked={uploadHorusMode === 'replace'}
                          onChange={() => setUploadHorusMode('replace')}
                          className="mt-0.5 text-indigo-600"
                        />
                        <div>
                          <div className="font-bold text-slate-800 dark:text-slate-100">Substituir no Horus</div>
                          <div className="text-slate-500 dark:text-slate-400">Grava os endereços do Cronuz substituindo o Horus.</div>
                        </div>
                      </label>
                      <label
                        className={`flex items-start gap-2 p-2.5 rounded-lg border cursor-pointer text-xs ${
                          uploadHorusMode === 'append'
                            ? 'border-indigo-500 bg-white dark:bg-slate-900'
                            : 'border-indigo-200/70 dark:border-indigo-800/70 bg-white/50 dark:bg-slate-900/40'
                        }`}
                      >
                        <input
                          type="radio"
                          name="uploadHorusMode"
                          checked={uploadHorusMode === 'append'}
                          onChange={() => setUploadHorusMode('append')}
                          className="mt-0.5 text-indigo-600"
                        />
                        <div>
                          <div className="font-bold text-slate-800 dark:text-slate-100">Concatenar com o Horus</div>
                          <div className="text-slate-500 dark:text-slate-400">Mantém o que já está no Horus e atualiza o Cronuz.</div>
                        </div>
                      </label>
                    </div>
                  )}
                </div>
              )}

              {/* Upload Dropzone */}
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  Arquivo da Planilha (.xlsx ou .csv) <span className="text-red-500">*</span>
                </label>
                <div className="border-2 border-dashed border-slate-300 dark:border-slate-700 hover:border-indigo-500 dark:hover:border-indigo-400 rounded-2xl p-6 text-center transition-colors">
                  <input
                    type="file"
                    id="sheetFileInput"
                    accept=".xlsx,.csv"
                    onChange={handleFileSelect}
                    className="hidden"
                  />
                  <label htmlFor="sheetFileInput" className="cursor-pointer block space-y-2">
                    <FileSpreadsheet className="w-10 h-10 mx-auto text-indigo-500 opacity-80" />
                    <div className="text-[13px] font-bold text-slate-700 dark:text-slate-200">
                      {selectedFile ? selectedFile.name : 'Clique para selecionar a planilha'}
                    </div>
                    <div className="text-xs text-slate-400">
                      {selectedFile
                        ? `${(selectedFile.size / 1024).toFixed(1)} KB selecionado`
                        : 'Formatos aceitos: .xlsx, .csv · Limite máximo: 10 MB'}
                    </div>
                  </label>
                </div>
              </div>

              <div className="flex items-center justify-end gap-3 pt-4 border-t border-slate-100 dark:border-slate-800">
                <button
                  type="submit"
                  disabled={uploading || !selectedFile || !uploadBranchId}
                  className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-6 py-2.5 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white rounded-xl text-[13px] font-bold shadow-xs transition-colors"
                >
                  {uploading ? (
                    <>
                      <RefreshCw className="w-4 h-4 animate-spin" />
                      <span>Processando Arquivo...</span>
                    </>
                  ) : (
                    <>
                      <Upload className="w-4 h-4" />
                      <span>{horusDirectEnabled && uploadSyncHorus ? 'Importar e Atualizar Horus' : 'Iniciar Importação'}</span>
                    </>
                  )}
                </button>
              </div>
            </form>

            {uploadSummary && (
              <div className="p-4 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700 space-y-3">
                <div className="flex items-center gap-2 text-xs font-bold text-slate-800 dark:text-slate-100">
                  <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                  Resultado do Processamento
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                  <div className="p-2.5 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
                    <div className="text-slate-400 text-xs font-bold">Total Linhas</div>
                    <div className="text-base font-bold text-slate-800 dark:text-slate-100">{uploadSummary.total_rows}</div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800">
                    <div className="text-emerald-700 dark:text-emerald-400 text-xs font-bold">Inseridos</div>
                    <div className="text-base font-bold text-emerald-800 dark:text-emerald-300">{uploadSummary.inserted}</div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-blue-50 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-800">
                    <div className="text-blue-700 dark:text-blue-400 text-xs font-bold">Atualizados</div>
                    <div className="text-base font-bold text-blue-800 dark:text-blue-300">{uploadSummary.updated}</div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800">
                    <div className="text-amber-700 dark:text-amber-400 text-xs font-bold">Ignorados</div>
                    <div className="text-base font-bold text-amber-800 dark:text-amber-300">{uploadSummary.skipped}</div>
                  </div>
                </div>

                {uploadSummary.horus_sync?.attempted && (
                  <div className="p-3 rounded-xl bg-indigo-50 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-800 text-xs text-indigo-900 dark:text-indigo-200 space-y-1">
                    <div className="font-bold flex items-center gap-1.5">
                      <Database className="w-3.5 h-3.5" />
                      Atualização Direta de Gavetas no Horus
                    </div>
                    <p>
                      • Atualizadas: <strong>{uploadSummary.horus_sync.updated}</strong> · Criadas:{' '}
                      <strong>{uploadSummary.horus_sync.inserted}</strong> · Não encontradas no Horus:{' '}
                      <strong>{uploadSummary.horus_sync.not_found}</strong>
                    </p>
                  </div>
                )}

                {uploadSummary.errors && uploadSummary.errors.length > 0 && (
                  <div className="mt-3 space-y-1">
                    <div className="text-xs font-bold text-amber-700 dark:text-amber-400 flex items-center gap-1">
                      <AlertCircle className="w-3.5 h-3.5" />
                      <span>Avisos / Inconsistências na leitura:</span>
                    </div>
                    <ul className="text-xs text-slate-600 dark:text-slate-400 max-h-32 overflow-y-auto space-y-0.5 pl-4 list-disc font-mono">
                      {uploadSummary.errors.map((err, i) => (
                        <li key={i}>{err}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Card Lateral: Modelo e Instruções */}
          <div className="bg-white dark:bg-slate-900 p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-xs space-y-5">
            <div>
              <h3 className="text-sm font-bold text-slate-800 dark:text-slate-100 flex items-center gap-2">
                <FileSpreadsheet className="w-4 h-4 text-indigo-500" />
                Modelo da Planilha
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                Baixe o modelo com cabeçalhos atualizados (incluindo Quantidade dividida e Padrão Horus).
              </p>
            </div>

            <button
              onClick={handleDownloadTemplate}
              className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 rounded-xl text-[13px] font-bold transition-colors border border-slate-200 dark:border-slate-700"
            >
              <Download className="w-4 h-4" />
              <span>Baixar Planilha Modelo (.xlsx)</span>
            </button>

            <div className="border-t border-slate-100 dark:border-slate-800 pt-4 space-y-3">
              <h4 className="text-xs font-bold text-slate-700 dark:text-slate-300">Colunas Reconhecidas:</h4>
              <ul className="text-xs text-slate-600 dark:text-slate-400 space-y-1.5 list-disc pl-4">
                <li>
                  <strong className="text-slate-800 dark:text-slate-200 font-mono">ISBN</strong> ou{' '}
                  <span className="font-mono">CODIGO DE BARRAS</span> (Obrigatório)
                </li>
                <li>
                  <strong className="text-slate-800 dark:text-slate-200 font-mono">ENDERECO</strong> /{' '}
                  <span className="font-mono">GAVETA</span> (Obrigatório, ex: ESTANTE-B-05)
                </li>
                <li>
                  <strong className="text-slate-800 dark:text-slate-200 font-mono">QUANTIDADE</strong> (Opcional, ex: 1 na Vitrine, 5 na Estante)
                </li>
                <li>
                  <strong className="text-slate-800 dark:text-slate-200 font-mono">PADRAO</strong> (Opcional: <code>SIM</code>/<code>NAO</code> — define qual gaveta vai para o Horus)
                </li>
                <li>
                  <span className="font-mono">TITULO</span>, <span className="font-mono">COD_ITEM</span>,{' '}
                  <span className="font-mono">COD_LOCAL_ESTOQUE</span>, <span className="font-mono">OBSERVACOES</span>
                </li>
              </ul>
            </div>

            <div className="p-3.5 rounded-xl bg-indigo-50/60 dark:bg-indigo-950/30 border border-indigo-100 dark:border-indigo-900/40 text-xs text-indigo-900 dark:text-indigo-300 space-y-1">
              <p className="font-bold">Multi-endereço Cronuz ↔ Horus:</p>
              <p>
                Um mesmo ISBN pode ter várias linhas com quantidades divididas (ex: 1 na Vitrine + 5 na Estante). O Cronuz guarda todos os endereços e adota 1 como <strong>Padrão</strong> para atualizar a gaveta no Horus.
              </p>
            </div>
          </div>
        </div>
      )}

      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* ─── ABA 3: COLETOR MOBILE (BIPAGEM OFFLINE + DIRETO HORUS) ────── */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      {activeTab === 'coletor' && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 space-y-4">
            {/* Bloco 1: Ponto Físico */}
            <div className="bg-white dark:bg-slate-900 p-5 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-xs space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
                  1. Configuração do Ponto Físico
                </span>
                <button
                  type="button"
                  onClick={() => setSoundEnabled((v) => !v)}
                  className="flex items-center gap-1.5 text-xs text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
                >
                  {soundEnabled ? (
                    <>
                      <Volume2 className="w-4 h-4 text-emerald-500" />
                      <span className="font-medium">Som Ativo</span>
                    </>
                  ) : (
                    <>
                      <VolumeX className="w-4 h-4 text-slate-400" />
                      <span className="font-medium">Mudo</span>
                    </>
                  )}
                </button>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-600 dark:text-slate-400 mb-1">Filial</label>
                  <select
                    value={collectorBranchId}
                    onChange={(e) => {
                      setCollectorBranchId(e.target.value);
                      const br = branches.find((b) => String(b.id) === e.target.value);
                      setCollectorLocalEstoque(getBranchLocals(br)[0] || '');
                    }}
                    className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2.5 font-semibold focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
                  >
                    {branches.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.nome}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-bold text-slate-600 dark:text-slate-400 mb-1">
                    Local de Estoque
                  </label>
                  {collectorLocals.length > 0 ? (
                    <select
                      value={collectorLocalEstoque}
                      onChange={(e) => setCollectorLocalEstoque(e.target.value)}
                      className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2.5 font-semibold focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
                    >
                      <option value="">Geral / Sem Local</option>
                      {collectorLocals.map((loc) => (
                        <option key={loc} value={loc}>
                          Local {loc}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type="text"
                      value={collectorLocalEstoque}
                      onChange={(e) => setCollectorLocalEstoque(e.target.value)}
                      placeholder="Ex: 1"
                      className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2.5 font-semibold"
                    />
                  )}
                </div>

                <div>
                  <label className="block text-xs font-bold text-indigo-600 dark:text-indigo-400 mb-1">
                    Endereço / Gaveta Atual <span className="text-red-500">*</span>
                  </label>
                  <input
                    type="text"
                    value={collectorBaseAddress}
                    onChange={(e) => setCollectorBaseAddress(e.target.value.toUpperCase())}
                    placeholder="Ex: RUA-A-01, EST-02"
                    className="w-full text-[13px] font-mono font-bold uppercase rounded-xl border-2 border-indigo-400 dark:border-indigo-600 bg-indigo-50/40 dark:bg-indigo-950/40 text-indigo-900 dark:text-indigo-200 px-3 py-2.5 focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
              </div>

              {/* Opções Mobile: Quantidade + Padrão + Direto no Horus */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2 border-t border-slate-100 dark:border-slate-800">
                <div className="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700">
                  <span className="text-xs font-bold text-slate-600 dark:text-slate-300">Qtd neste Endereço:</span>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => setCollectorQtyInput((q) => Math.max(1, q - 1))}
                      className="w-8 h-8 rounded-lg border border-slate-300 dark:border-slate-600 flex items-center justify-center bg-white dark:bg-slate-900 hover:bg-slate-100"
                    >
                      <Minus className="w-3.5 h-3.5" />
                    </button>
                    <input
                      type="number"
                      min={1}
                      value={collectorQtyInput}
                      onChange={(e) => setCollectorQtyInput(Math.max(1, parseInt(e.target.value) || 1))}
                      className="w-16 text-center text-sm font-mono font-bold rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 py-1"
                    />
                    <button
                      type="button"
                      onClick={() => setCollectorQtyInput((q) => q + 1)}
                      className="w-8 h-8 rounded-lg border border-slate-300 dark:border-slate-600 flex items-center justify-center bg-white dark:bg-slate-900 hover:bg-slate-100"
                    >
                      <Plus className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>

                <label className="flex items-center gap-2.5 p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={collectorIsDefault}
                    onChange={(e) => setCollectorIsDefault(e.target.checked)}
                    className="rounded border-slate-300 text-amber-500 focus:ring-amber-500 h-4 w-4"
                  />
                  <span className="text-xs font-bold text-slate-700 dark:text-slate-200 flex items-center gap-1">
                    <Star className="w-3.5 h-3.5 text-amber-500" />
                    Definir como Padrão (Gaveta Horus)
                  </span>
                </label>
              </div>

              {/* Toggles Horus Direct & Online Instantâneo */}
              <div className="space-y-2.5">
                <div className="flex flex-wrap gap-3">
                  {horusDirectEnabled && (
                    <label className="flex-1 min-w-[220px] flex items-center gap-2.5 p-3 rounded-xl bg-indigo-50/60 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-800 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={collectorSyncHorus}
                        onChange={(e) => setCollectorSyncHorus(e.target.checked)}
                        className="rounded border-indigo-300 text-indigo-600 focus:ring-indigo-500 h-4 w-4"
                      />
                      <span className="text-xs font-bold text-indigo-900 dark:text-indigo-200 flex items-center gap-1.5">
                        <Database className="w-3.5 h-3.5 shrink-0" />
                        Atualizar Gaveta direto no Horus Direct
                      </span>
                    </label>
                  )}

                  <label className="flex-1 min-w-[220px] flex items-center gap-2.5 p-3 rounded-xl bg-emerald-50/60 dark:bg-emerald-950/25 border border-emerald-200 dark:border-emerald-800 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={collectorInstantOnline}
                      onChange={(e) => setCollectorInstantOnline(e.target.checked)}
                      disabled={!isOnline}
                      className="rounded border-emerald-300 text-emerald-600 focus:ring-emerald-500 h-4 w-4"
                    />
                    <span className="text-xs font-bold text-emerald-900 dark:text-emerald-200 flex items-center gap-1.5">
                      <Zap className="w-3.5 h-3.5 shrink-0" />
                      Envio imediato ao bipar (Online)
                    </span>
                  </label>
                </div>

                {horusDirectEnabled && collectorSyncHorus && (
                  <div className="flex flex-wrap items-center gap-3 px-3 py-2 rounded-xl bg-indigo-50/40 dark:bg-indigo-950/20 border border-indigo-200/70 dark:border-indigo-800/60 text-xs">
                    <span className="font-bold text-indigo-900 dark:text-indigo-200">Modo no Horus:</span>
                    <label className="inline-flex items-center gap-1.5 cursor-pointer text-slate-700 dark:text-slate-200">
                      <input
                        type="radio"
                        name="collectorHorusMode"
                        checked={collectorHorusMode === 'replace'}
                        onChange={() => setCollectorHorusMode('replace')}
                        className="text-indigo-600"
                      />
                      <span>Substituir (GAV1 | GAV2 do Cronuz)</span>
                    </label>
                    <label className="inline-flex items-center gap-1.5 cursor-pointer text-slate-700 dark:text-slate-200">
                      <input
                        type="radio"
                        name="collectorHorusMode"
                        checked={collectorHorusMode === 'append'}
                        onChange={() => setCollectorHorusMode('append')}
                        className="text-indigo-600"
                      />
                      <span>Concatenar com o Horus (+ atualizar Cronuz)</span>
                    </label>
                  </div>
                )}
              </div>
            </div>

            {/* Bloco 2: Bipagem Rápida */}
            <div className="bg-white dark:bg-slate-900 p-6 rounded-2xl border-2 border-indigo-500/40 dark:border-indigo-500/30 shadow-md space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400 flex items-center gap-1.5">
                  <Barcode className="w-4 h-4" />
                  2. Bipagem Consecutiva (Leitor / Teclado)
                </span>
                <span className="text-xs text-slate-400">
                  {collectorInstantOnline && isOnline
                    ? horusDirectEnabled && collectorSyncHorus
                      ? 'Online · Grava Cronuz + Horus na hora'
                      : 'Online · Gravação Imediata'
                    : isOnline
                    ? 'Fila Local + Sincronização em Lote'
                    : 'Modo Offline Ativo'}
                </span>
              </div>

              <form onSubmit={handleCollectorScanSubmit} className="space-y-3">
                <div className="relative">
                  <input
                    ref={isbnScanInputRef}
                    type="text"
                    value={collectorIsbnInput}
                    onChange={(e) => setCollectorIsbnInput(e.target.value)}
                    placeholder="Bipe o código de barras ou digite o ISBN..."
                    autoFocus
                    className="w-full text-base sm:text-lg font-mono font-bold rounded-2xl border-2 border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white px-4 py-3.5 pr-28 focus:outline-hidden focus:ring-4 focus:ring-indigo-500/30 focus:border-indigo-600"
                  />
                  <button
                    type="submit"
                    disabled={syncingBatch}
                    className="absolute right-2 top-2 bottom-2 px-5 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white rounded-xl text-xs font-bold transition-all shadow-xs flex items-center gap-1"
                  >
                    <span>Gravar</span>
                    <ArrowRight className="w-4 h-4" />
                  </button>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <input
                    type="text"
                    value={collectorTitleInput}
                    onChange={(e) => setCollectorTitleInput(e.target.value)}
                    placeholder="Título do produto (opcional)"
                    className="text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2"
                  />
                  <input
                    type="text"
                    value={collectorNotesInput}
                    onChange={(e) => setCollectorNotesInput(e.target.value)}
                    placeholder="Observação rápida (opcional)"
                    className="text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2"
                  />
                </div>
              </form>

              <p className="text-xs text-slate-400">
                Pressione <strong>Enter</strong> ou acione o gatilho da pistola de código de barras. Bips repetidos do mesmo ISBN no mesmo endereço somam automaticamente a quantidade.
              </p>
            </div>
          </div>

          {/* Painel da Fila Local e Sincronização */}
          <div className="bg-white dark:bg-slate-900 p-5 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-xs space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100 dark:border-slate-800">
              <div>
                <h3 className="text-sm font-bold text-slate-800 dark:text-slate-100 flex items-center gap-2">
                  <Database className="w-4 h-4 text-indigo-500" />
                  Fila Local (IndexedDB)
                </h3>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {pendingScans.length} item(ns) aguardando sincronização
                </p>
              </div>

              {pendingScans.length > 0 && (
                <button onClick={handleClearAllLocal} className="text-xs text-red-500 hover:text-red-700 font-semibold">
                  Limpar
                </button>
              )}
            </div>

            <button
              onClick={handleSyncBatch}
              disabled={syncingBatch || pendingScans.length === 0 || !isOnline}
              className="w-full inline-flex items-center justify-center gap-2 py-3 px-4 rounded-xl font-bold text-[13px] text-white bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 transition-all shadow-md"
            >
              {syncingBatch ? (
                <>
                  <RefreshCw className="w-4 h-4 animate-spin" />
                  <span>Sincronizando...</span>
                </>
              ) : (
                <>
                  <Upload className="w-4 h-4" />
                  <span>
                    {horusDirectEnabled && collectorSyncHorus
                      ? `Sincronizar Cronuz + Horus (${pendingScans.length})`
                      : `Sincronizar com o Servidor (${pendingScans.length})`}
                  </span>
                </>
              )}
            </button>

            {lastMobileHorusSync?.attempted && (
              <div className="p-3 rounded-xl bg-indigo-50 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-800 text-xs text-indigo-900 dark:text-indigo-200">
                <strong>Último Sync Horus:</strong> {lastMobileHorusSync.updated} atualizados,{' '}
                {lastMobileHorusSync.inserted} criados, {lastMobileHorusSync.not_found} não encontrados.
              </div>
            )}

            {!isOnline && (
              <div className="p-2.5 rounded-xl bg-amber-50 dark:bg-amber-950/40 text-xs text-amber-700 dark:text-amber-400 border border-amber-200 dark:border-amber-800 flex items-center gap-2">
                <WifiOff className="w-4 h-4 shrink-0" />
                <span>Sem internet. Continue bipando normalmente; sincronize quando reconectar.</span>
              </div>
            )}

            <div className="space-y-2 max-h-96 overflow-y-auto pr-1">
              {pendingScans.length === 0 ? (
                <div className="py-8 text-center text-slate-400 text-xs">
                  <CheckCircle2 className="w-8 h-8 opacity-30 mx-auto mb-1 text-emerald-500" />
                  Nenhum bip pendente na fila local.
                </div>
              ) : (
                pendingScans.map((s) => (
                  <div
                    key={s.client_uuid}
                    className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-slate-200 dark:border-slate-700/60 flex items-center justify-between gap-2"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="font-mono text-xs font-bold text-slate-800 dark:text-slate-100">
                          {s.isbn}
                        </span>
                        <span className="px-1.5 py-0.5 rounded text-xs font-mono font-bold bg-indigo-100 dark:bg-indigo-950 text-indigo-700 dark:text-indigo-300">
                          {s.address}
                        </span>
                        <span className="px-1.5 py-0.5 rounded text-xs font-mono font-bold bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-200">
                          {s.quantity ?? 1} un.
                        </span>
                        {s.is_default && <Star className="w-3.5 h-3.5 fill-amber-500 text-amber-500" />}
                      </div>
                      <div className="text-xs text-slate-500 dark:text-slate-400 truncate mt-0.5">
                        {s.title || s.branch_name || 'Sem título'} · {new Date(s.scanned_at).toLocaleTimeString('pt-BR')}
                      </div>
                    </div>

                    <button
                      onClick={() => handleRemoveLocalItem(s.client_uuid)}
                      className="p-1.5 text-slate-400 hover:text-red-500 rounded-lg transition-colors"
                      title="Remover este item"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* ─── MODAL DE NOVO / EDITAR ENDEREÇO ───────────────────────────── */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      {isModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs">
          <div className="bg-white dark:bg-slate-900 w-full max-w-md rounded-2xl border border-slate-200 dark:border-slate-800 shadow-2xl overflow-hidden max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between p-4 border-b border-slate-100 dark:border-slate-800">
              <h3 className="text-sm font-bold text-slate-800 dark:text-slate-100 flex items-center gap-2">
                <MapPin className="w-4 h-4 text-indigo-500" />
                {editingItem ? 'Editar Endereço' : 'Novo Endereço de Produto'}
              </h3>
              <button
                onClick={() => setIsModalOpen(false)}
                className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 rounded-lg"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleSaveModal} className="p-4 space-y-3.5">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                    Filial <span className="text-red-500">*</span>
                  </label>
                  <select
                    value={modalBranchId}
                    onChange={(e) => {
                      setModalBranchId(e.target.value);
                      const br = branches.find((b) => String(b.id) === e.target.value);
                      setModalLocalEstoque(getBranchLocals(br)[0] || '');
                    }}
                    required
                    className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2 focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
                  >
                    <option value="">Selecione...</option>
                    {branches.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.nome} (Emp {b.cod_empresa} / Fil {b.cod_filial})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                    Local de Estoque
                  </label>
                  {modalLocals.length > 0 ? (
                    <select
                      value={modalLocalEstoque}
                      onChange={(e) => setModalLocalEstoque(e.target.value)}
                      className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2 focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
                    >
                      <option value="">Sem local</option>
                      {modalLocals.map((loc) => (
                        <option key={loc} value={loc}>
                          Local {loc}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type="text"
                      value={modalLocalEstoque}
                      onChange={(e) => setModalLocalEstoque(e.target.value)}
                      placeholder="Ex: 1"
                      className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2"
                    />
                  )}
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div className="sm:col-span-2">
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                    ISBN / Cód. Barras <span className="text-red-500">*</span>
                  </label>
                  <input
                    type="text"
                    value={modalIsbn}
                    onChange={(e) => setModalIsbn(e.target.value)}
                    placeholder="Ex: 9786555640123"
                    required
                    className="w-full text-[13px] font-mono rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2 focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
                  />
                </div>

                <div>
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                    Quantidade
                  </label>
                  <input
                    type="number"
                    min={0}
                    value={modalQuantity}
                    onChange={(e) => setModalQuantity(Math.max(0, parseInt(e.target.value) || 0))}
                    className="w-full text-[13px] font-mono font-bold rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2 focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  Endereço / Gaveta <span className="text-red-500">*</span>
                </label>
                <input
                  type="text"
                  value={modalAddress}
                  onChange={(e) => setModalAddress(e.target.value.toUpperCase())}
                  placeholder="Ex: RUA-A-01, EST-02, VITRINE"
                  required
                  maxLength={50}
                  className="w-full text-[13px] font-mono uppercase font-bold rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2 focus:outline-hidden focus:ring-2 focus:ring-indigo-500"
                />
              </div>

              <div className="space-y-2 pt-1">
                <label className="flex items-center gap-2 text-xs font-bold text-slate-700 dark:text-slate-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={modalIsDefault}
                    onChange={(e) => setModalIsDefault(e.target.checked)}
                    className="rounded border-slate-300 text-amber-500 focus:ring-amber-500 h-4 w-4"
                  />
                  <Star className="w-3.5 h-3.5 text-amber-500" />
                  <span>Definir como Endereço Padrão (Gaveta adotada no Horus)</span>
                </label>

                {horusDirectEnabled && (
                  <div className="space-y-2">
                    <label className="flex items-center gap-2 text-xs font-bold text-indigo-700 dark:text-indigo-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={modalSyncHorus}
                        onChange={(e) => setModalSyncHorus(e.target.checked)}
                        className="rounded border-indigo-300 text-indigo-600 focus:ring-indigo-500 h-4 w-4"
                      />
                      <Database className="w-3.5 h-3.5" />
                      <span>Atualizar Gaveta direto no Horus (concatena múltiplas gavetas)</span>
                    </label>
                    {modalSyncHorus && (
                      <div className="pl-6 flex flex-wrap gap-3 text-xs text-slate-600 dark:text-slate-300">
                        <label className="inline-flex items-center gap-1.5 cursor-pointer">
                          <input
                            type="radio"
                            name="modalHorusMode"
                            checked={modalHorusMode === 'replace'}
                            onChange={() => setModalHorusMode('replace')}
                            className="text-indigo-600"
                          />
                          <span>Substituir no Horus</span>
                        </label>
                        <label className="inline-flex items-center gap-1.5 cursor-pointer">
                          <input
                            type="radio"
                            name="modalHorusMode"
                            checked={modalHorusMode === 'append'}
                            onChange={() => setModalHorusMode('append')}
                            className="text-indigo-600"
                          />
                          <span>Concatenar com o Horus</span>
                        </label>
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  Título do Produto (Opcional)
                </label>
                <input
                  type="text"
                  value={modalTitle}
                  onChange={(e) => setModalTitle(e.target.value)}
                  placeholder="Ex: O Senhor dos Anéis"
                  className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                    Cód. Item Horus (Opcional)
                  </label>
                  <input
                    type="text"
                    value={modalCodItem}
                    onChange={(e) => setModalCodItem(e.target.value)}
                    placeholder="Ex: 55001"
                    className="w-full text-[13px] font-mono rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                    Observações (Opcional)
                  </label>
                  <input
                    type="text"
                    value={modalNotes}
                    onChange={(e) => setModalNotes(e.target.value)}
                    placeholder="Ex: Prateleira superior..."
                    className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2"
                  />
                </div>
              </div>

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-800">
                <button
                  type="button"
                  onClick={() => setIsModalOpen(false)}
                  className="px-4 py-2 rounded-xl text-xs font-medium text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={savingAddress}
                  className="px-5 py-2 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white rounded-xl text-xs font-bold shadow-xs transition-colors"
                >
                  {savingAddress ? 'Salvando...' : 'Salvar Endereço'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* ─── MODAL HORUS DIRECT: SUBIR PADRÕES OU IMPORTAR GAVETAS ─────── */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      {horusActionModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs">
          <div className="bg-white dark:bg-slate-900 w-full max-w-md rounded-2xl border border-slate-200 dark:border-slate-800 shadow-2xl overflow-hidden">
            <div className="flex items-center justify-between p-4 border-b border-slate-100 dark:border-slate-800">
              <h3 className="text-sm font-bold text-slate-800 dark:text-slate-100 flex items-center gap-2">
                {horusActionModal === 'push' ? (
                  <CloudUpload className="w-4 h-4 text-indigo-600" />
                ) : (
                  <CloudDownload className="w-4 h-4 text-teal-600" />
                )}
                {horusActionModal === 'push'
                  ? 'Subir Gavetas → Horus Direct'
                  : 'Importar Gavetas do Horus Direct'}
              </h3>
              <button
                onClick={() => setHorusActionModal(null)}
                className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 rounded-lg"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleHorusBatchAction} className="p-4 space-y-4">
              <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                {horusActionModal === 'push'
                  ? 'Envia as prateleiras cadastradas da filial e local selecionados para o Horus. Itens com mais de um endereço são concatenados automaticamente como GAVETA1 | GAVETA2 (até 50 caracteres).'
                  : 'Consulta todas as gavetas já preenchidas no Horus (junto ao saldo do local) e importa para o Endereçamento do Cronuz, separando automaticamente gavetas concatenadas com "|".'}
              </p>

              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  Filial <span className="text-red-500">*</span>
                </label>
                <select
                  value={horusActionBranchId}
                  onChange={(e) => {
                    setHorusActionBranchId(e.target.value);
                    const br = branches.find((b) => String(b.id) === e.target.value);
                    setHorusActionLocal(getBranchLocals(br)[0] || '');
                  }}
                  required
                  className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2.5"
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
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  Local de Estoque (Horus) <span className="text-red-500">*</span>
                </label>
                {horusActionLocals.length > 0 ? (
                  <select
                    value={horusActionLocal}
                    onChange={(e) => setHorusActionLocal(e.target.value)}
                    required
                    className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2.5"
                  >
                    <option value="">Selecione o Local...</option>
                    {horusActionLocals.map((loc) => (
                      <option key={loc} value={loc}>
                        Local {loc}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type="text"
                    required
                    value={horusActionLocal}
                    onChange={(e) => setHorusActionLocal(e.target.value)}
                    placeholder="Ex: 1"
                    className="w-full text-[13px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-200 px-3 py-2.5"
                  />
                )}
              </div>

              {horusActionModal === 'push' && (
                <div className="space-y-2">
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300">
                    Como atualizar o que já está no Horus?
                  </label>
                  <div className="grid grid-cols-1 gap-2">
                    <label
                      className={`flex items-start gap-2.5 p-3 rounded-xl border cursor-pointer text-xs transition-colors ${
                        horusActionMode === 'replace'
                          ? 'border-indigo-500 bg-indigo-50/50 dark:bg-indigo-950/30'
                          : 'border-slate-200 dark:border-slate-700'
                      }`}
                    >
                      <input
                        type="radio"
                        name="horusActionMode"
                        checked={horusActionMode === 'replace'}
                        onChange={() => setHorusActionMode('replace')}
                        className="mt-0.5 text-indigo-600"
                      />
                      <div>
                        <div className="font-bold text-slate-800 dark:text-slate-100">
                          Substituir no Horus
                        </div>
                        <div className="text-slate-500 dark:text-slate-400 mt-0.5">
                          Grava no Horus exatamente as prateleiras cadastradas no Cronuz (ex.: <strong>GAV1 | GAV2</strong>).
                        </div>
                      </div>
                    </label>

                    <label
                      className={`flex items-start gap-2.5 p-3 rounded-xl border cursor-pointer text-xs transition-colors ${
                        horusActionMode === 'append'
                          ? 'border-indigo-500 bg-indigo-50/50 dark:bg-indigo-950/30'
                          : 'border-slate-200 dark:border-slate-700'
                      }`}
                    >
                      <input
                        type="radio"
                        name="horusActionMode"
                        checked={horusActionMode === 'append'}
                        onChange={() => setHorusActionMode('append')}
                        className="mt-0.5 text-indigo-600"
                      />
                      <div>
                        <div className="font-bold text-slate-800 dark:text-slate-100">
                          Concatenar com o que já está no Horus
                        </div>
                        <div className="text-slate-500 dark:text-slate-400 mt-0.5">
                          Mantém as gavetas atuais do Horus e acrescenta as novas (<strong>GAV_HORUS | NOVA</strong>), incorporando as anteriores automaticamente no Cronuz.
                        </div>
                      </div>
                    </label>
                  </div>
                </div>
              )}

              {horusActionModal === 'import' && (
                <label className="flex items-center gap-2 text-xs text-slate-700 dark:text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={horusImportOverwrite}
                    onChange={(e) => setHorusImportOverwrite(e.target.checked)}
                    className="rounded border-slate-300 text-amber-600"
                  />
                  <span>Substituir endereços atuais desta filial/local no Cronuz antes de importar</span>
                </label>
              )}

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-800">
                <button
                  type="button"
                  onClick={() => setHorusActionModal(null)}
                  className="px-4 py-2 rounded-xl text-xs font-medium text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={runningHorusAction || !horusActionBranchId || !horusActionLocal.trim()}
                  className={`px-5 py-2 rounded-xl text-xs font-bold text-white shadow-xs disabled:opacity-50 ${
                    horusActionModal === 'push'
                      ? 'bg-indigo-600 hover:bg-indigo-700'
                      : 'bg-teal-600 hover:bg-teal-700'
                  }`}
                >
                  {runningHorusAction
                    ? 'Processando...'
                    : horusActionModal === 'push'
                    ? 'Enviar Gavetas ao Horus'
                    : 'Importar do Horus'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
