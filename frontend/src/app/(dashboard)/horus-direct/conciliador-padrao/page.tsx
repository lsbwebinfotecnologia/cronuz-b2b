'use client';

import React, { useState, useEffect, useRef, useMemo } from 'react';
import {
  FileSpreadsheet,
  Upload,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  Loader2,
  Building2,
  ArrowRight,
  Search,
  RefreshCw,
  Check,
  Download,
  Layers,
  Link2,
  ShieldCheck,
  Settings,
  Info,
  Eye,
  ChevronsLeft,
  ChevronLeft,
  ChevronRight,
  ChevronsRight,
  Keyboard,
  Clock,
  Database,
  History,
  FileText,
  Plus,
  Trash2,
  Sparkles,
  Sliders,
  Pin,
  ArrowRightLeft,
  DollarSign,
  CheckSquare,
  Square,
  Save,
} from 'lucide-react';
import Link from 'next/link';
import { getToken, getUser } from '@/lib/auth';
import { toast } from 'sonner';
import { motion, AnimatePresence } from 'framer-motion';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
const MAX_SHEET_BYTES = 10 * 1024 * 1024; // 10 MB (Regra 1 AGENTS.md)

interface ColumnMappingConfig {
  engine_preset?: 'DYNAMIC' | 'SHOPEE' | 'VINDI' | 'TIKTOK' | string;
  key_col?: string;
  key_extract_rule?: 'AUTO' | 'EXACT' | 'DIGITS_ONLY' | 'AFTER_HASH' | 'REGEX' | string;
  key_regex?: string;
  valor_liquido_col?: string;
  valor_bruto_col?: string;
  taxa_col?: string;
  data_pagamento_col?: string;
  tipo_transacao_col?: string;
  cliente_col?: string;
  documento_col?: string;
  deduct_debit_rows?: boolean;
  use_horus_value?: boolean;
  launch_fee_as_expense?: boolean;
  cp_fee_posting_mode?: 'UNIFIED' | 'INDIVIDUAL' | string;
  cp_cod_grp_fornecedor?: string;
  cp_cod_fornecedor?: string;
  cp_nom_fornecedor?: string;
  cp_cod_departamento?: string;
  cp_cod_centro_custo?: string;
  cp_cod_grup_desp?: string;
  cp_cod_despesa?: string;
  cp_cod_forma?: string;
  bridge_channel_key_col?: string;
  bridge_channel_extract_rule?: string;
  bridge_horus_key_col?: string;
  bridge_horus_extract_rule?: string;
  bridge_valor_pedido_col?: string;
}

interface DynamicTemplate {
  id: number;
  company_id: number;
  code: string;
  name: string;
  short_name: string;
  channel_label: string;
  hub_label: string;
  badge: string;
  description: string;
  mode: 'SINGLE_FILE' | 'DUAL_FILE';
  file_1_label: string;
  file_2_label: string | null;
  horus_match_field:
    | 'NRO_NOTA_FISCAL'
    | 'COD_PED_VENDA'
    | 'NRO_LANCTO_CRECEBER'
    | 'COD_PEDIDO_ORIGEM'
    | 'AUTO'
    | string;
  column_mapping: ColumnMappingConfig;
  forma_pagto: string;
  forma_pagto_credito_maior: string;
  banco: string;
  agencia: string;
  conta: string;
  carteira: string;
  payment_date_mode: 'CHANNEL_DATE' | 'SPECIFIC_DATE' | 'BORDERO_OPEN' | string;
  unify_installments: boolean;
  split_excess_launch: boolean;
  use_horus_value?: boolean;
  launch_fee_as_expense?: boolean;
  cp_fee_posting_mode?: 'UNIFIED' | 'INDIVIDUAL' | string;
  cp_cod_grp_fornecedor?: string;
  cp_cod_fornecedor?: string;
  cp_nom_fornecedor?: string;
  cp_cod_departamento?: string;
  cp_cod_centro_custo?: string;
  cp_cod_grup_desp?: string;
  cp_cod_despesa?: string;
  cp_cod_forma?: string;
  cpagar_configured?: boolean;
  is_active: boolean;
  is_system_preset: boolean;
  bank_configured: boolean;
  effective_bank: BankConfig;
}

interface SecurityAuditInfo {
  verified: boolean;
  elapsed_seconds: number;
  total_batches: number;
  total_orders_checked: number;
  horus_titles_fetched: number;
  completed_at: string;
}

interface JobProgressState {
  status: 'RUNNING' | 'COMPLETED' | 'ERROR';
  phase: string;
  percent: number;
  message: string;
  current_batch: number;
  total_batches: number;
  processed_orders: number;
  total_orders: number;
  horus_found_count: number;
  elapsed_seconds: number;
  bordero_number?: number;
}

interface SummaryData {
  profile_code?: string;
  template_id?: number;
  horus_match_field?: string;
  is_dual_file?: boolean;
  unify_installments?: boolean;
  split_excess_launch?: boolean;
  use_horus_value?: boolean;
  forma_pagto_credito_maior?: string;
  credito_maior_count?: number;
  credito_maior_total?: number;
  unificadas_orders_count?: number;
  unificadas_parcelas_count?: number;
  total_planilha_qtd: number;
  total_planilha_linhas?: number;
  total_planilha_valor: number;
  total_planilha_liq?: number;
  total_planilha_entradas_liq?: number;
  total_planilha_saidas_qtd?: number;
  total_planilha_saidas_valor?: number;
  tray_total_rows?: number;
  tray_linked_qtd?: number;
  tray_unlinked_qtd?: number;
  ready_qtd: number;
  ready_valor: number;
  divergence_qtd: number;
  divergence_valor: number;
  divergence_diff_total?: number;
  total_taxa_vindi?: number;
  already_paid_qtd: number;
  already_paid_valor?: number;
  abertos_qtd?: number;
  abertos_valor?: number;
  abertos_valor_liquido?: number;
  pagos_qtd?: number;
  pagos_valor?: number;
  not_found_qtd: number;
  not_found_valor: number;
  filial_consultada: string;
  security_audit?: SecurityAuditInfo;
}

interface BankConfig {
  profile_code?: string;
  forma_pagto: string;
  forma_pagto_credito_maior?: string;
  banco: string;
  agencia: string;
  conta: string;
  carteira: string;
  payment_date_mode?: string;
  unify_installments?: boolean;
  split_excess_launch?: boolean;
  use_horus_value?: boolean;
  launch_fee_as_expense?: boolean;
  cp_fee_posting_mode?: 'UNIFIED' | 'INDIVIDUAL' | string;
  cp_cod_grp_fornecedor?: string;
  cp_cod_fornecedor?: string;
  cp_nom_fornecedor?: string;
  cp_cod_departamento?: string;
  cp_cod_centro_custo?: string;
  cp_cod_grup_desp?: string;
  cp_cod_despesa?: string;
  cp_cod_forma?: string;
  cpagar_configured?: boolean;
  cod_empresa: string;
  cod_filial: string;
  is_configured: boolean;
}

interface HorusOptionsPayload {
  bank_accounts: {
    cod_banco: number;
    nom_banco: string;
    cod_agencia: number;
    nom_agencia: string;
    cod_contac: number;
    nro_contac: string;
    dig_contac: string;
  }[];
  payment_forms: {
    cod_forma: number;
    desc_forma: string;
    tipo_operacao?: string;
  }[];
  departamentos: {
    cod_departamento: number;
    desc_departamento: string;
  }[];
  centros_custo: {
    cod_departamento: number;
    cod_centro_custo: number;
    desc_centro_custo: string;
  }[];
  grupos_despesa: {
    cod_grup_desp: number;
    desc_grup_desp: string;
  }[];
  despesas: {
    cod_grup_desp: number;
    cod_despesa: number;
    desc_despesa: string;
  }[];
  grupos_fornecedor: {
    cod_grp_fornecedor: number;
    desc_grp_fornecedor: string;
  }[];
  fornecedores: {
    cod_grp_fornecedor: number;
    cod_fornecedor: number;
    nom_fornecedor: string;
    nom_fantasia?: string;
  }[];
  recent_tariff_presets?: {
    cod_grp_fornecedor: number;
    cod_fornecedor: number;
    nom_fornecedor: string;
    cod_departamento: number;
    cod_centro_custo: number;
    cod_grup_desp: number;
    cod_despesa: number;
    desc_despesa?: string;
    cod_forma: number;
    cod_banco?: number;
    cod_agencia?: number;
    cod_contac?: number;
    obs_cpagar?: string;
  }[];
}

interface ReleaseItem {
  linha: number;
  pedido_canal?: string;
  pedido_tray?: string;
  vinculo_tray_ok?: boolean;
  valor_tray?: number;
  pedido_web: string;
  nro_lancamento?: number;
  cod_ped_venda?: number;
  cod_filial?: string;
  nro_nota_fiscal?: string;
  cliente_nome: string;
  documento: string;
  valor_vindi: number;
  valor_horus?: number;
  valor_horus_original?: number;
  valor_credito_maior?: number;
  has_credito_maior_split?: boolean;
  forma_pagto_credito_maior?: string;
  acrescimo_tray?: number;
  desconto_tray?: number;
  valor_liquido?: number;
  valor_bruto?: number;
  taxa?: number;
  diff_taxa?: number;
  diff_taxa_abs?: number;
  diferenca_valor_abs?: number;
  diferenca_valor?: number;
  data_pagamento: string;
  status_horus?: string;
  situacao_horus?: string;
  status_vindi?: string;
  cod_bordero?: number | null;
  forma_pagamento?: string;
  motivo?: string;
  is_mais_recente?: boolean;
  has_multiplos?: boolean;
  total_pedidos_horus?: number;
  total_parcelas?: number;
  parcela_num?: number;
  grouped_lancto_ids?: number[];
  unificadas_qtd?: number;
  selected?: boolean;
  _category?: 'ready' | 'divergence' | 'already_paid' | 'not_found';
}

const HORUS_MATCH_LABELS: Record<string, { label: string; badge: string; desc: string }> = {
  NRO_NOTA_FISCAL: {
    label: 'Nº da Nota Fiscal (NRO_NOTA_FISCAL)',
    badge: 'Nota Fiscal (NF)',
    desc: 'Busca o título em aberto no Horus pelo número da Nota Fiscal (NF_MESTRE.NRO_NOTA_FISCAL).',
  },
  COD_PED_VENDA: {
    label: 'Código do Pedido Horus (COD_PED_VENDA)',
    badge: 'Pedido Horus',
    desc: 'Busca pelo código numérico do Pedido de Venda no Horus (PEDIDOS_VENDA.COD_PED_VENDA).',
  },
  NRO_LANCTO_CRECEBER: {
    label: 'Nº Direto do Lançamento (NRO_LANCTO_CRECEBER)',
    badge: 'Nº Lançamento Direto',
    desc: 'Busca diretamente pelo número do título/lançamento no Contas a Receber (LANCTOS_CRECEBER).',
  },
  COD_PEDIDO_ORIGEM: {
    label: 'Pedido Web / E-commerce (COD_PEDIDO_ORIGEM)',
    badge: 'Pedido Origem / Web',
    desc: 'Busca pelo código do pedido de origem da loja virtual/hub gravado em PEDIDOS_VENDA.COD_PEDIDO_ORIGEM.',
  },
  AUTO: {
    label: 'Automático Multi-Chave (NF / Pedido / Lançamento)',
    badge: 'Automático Multi-Chave',
    desc: 'Tenta localizar automaticamente por Pedido Origem, Pedido Horus, Nota Fiscal ou Nº Lançamento.',
  },
};

function formatBRL(v: number | undefined | null): string {
  return Number(v || 0).toLocaleString('pt-BR', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export default function ConciliadorPadraoPage() {
  const currentUser = getUser();
  const companyId = currentUser?.company_id || 1;

  // Modelos Dinâmicos da Empresa
  const [templates, setTemplates] = useState<DynamicTemplate[]>([]);
  const [activeTemplateId, setActiveTemplateId] = useState<number | null>(null);
  const [loadingTemplates, setLoadingTemplates] = useState(true);
  const [migratingPresets, setMigratingPresets] = useState(false);

  // Upload de planilhas para conciliação
  const [channelFile, setChannelFile] = useState<File | null>(null);
  const [trayFile, setTrayFile] = useState<File | null>(null);
  const [selectedFilial, setSelectedFilial] = useState('1');
  const [reading, setReading] = useState(false);
  const [jobProgress, setJobProgress] = useState<JobProgressState | null>(null);

  const [summary, setSummary] = useState<SummaryData | null>(null);
  const [bankConfig, setBankConfig] = useState<BankConfig | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);

  // Listas de conciliação
  const [itemsReady, setItemsReady] = useState<ReleaseItem[]>([]);
  const [itemsDivergence, setItemsDivergence] = useState<ReleaseItem[]>([]);
  const [itemsAlreadyPaid, setItemsAlreadyPaid] = useState<ReleaseItem[]>([]);
  const [itemsNotFound, setItemsNotFound] = useState<ReleaseItem[]>([]);

  // Filtros e busca na grade Excel
  const [activeFilterTab, setActiveFilterTab] = useState<
    'all' | 'abertos' | 'credito_maior' | 'pagos' | 'divergence' | 'not_found'
  >('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [activeRowIndex, setActiveRowIndex] = useState<number>(0);
  const [inspectedItem, setInspectedItem] = useState<ReleaseItem | null>(null);

  // Modal de Borderô e Acompanhamento em Tempo Real
  const [showBorderoModal, setShowBorderoModal] = useState(false);
  const [creatingBordero, setCreatingBordero] = useState(false);
  const [borderoProgress, setBorderoProgress] = useState<JobProgressState | null>(null);
  const [paymentDateMode, setPaymentDateMode] = useState<
    'CHANNEL_DATE' | 'SPECIFIC_DATE' | 'BORDERO_OPEN'
  >('CHANNEL_DATE');
  const [unifyInstallments, setUnifyInstallments] = useState<boolean>(true);
  const [splitExcessLaunch, setSplitExcessLaunch] = useState<boolean>(true);
  const [useHorusValue, setUseHorusValue] = useState<boolean>(false);
  const [formaPagtoCreditoMaior, setFormaPagtoCreditoMaior] = useState<string>('');
  const [launchFeeAsExpense, setLaunchFeeAsExpense] = useState<boolean>(false);
  const [cpFeePostingMode, setCpFeePostingMode] = useState<'UNIFIED' | 'INDIVIDUAL'>('UNIFIED');
  const [specificPaymentDate, setSpecificPaymentDate] = useState<string>(() =>
    new Date().toISOString().slice(0, 10)
  );
  const [borderoSuccess, setBorderoSuccess] = useState<{
    number: number;
    total: number;
    qtd: number;
    verified_count?: number;
    completed_at?: string;
    payment_date_mode?: string;
    launch_fee_as_expense?: boolean;
    cp_fee_posting_mode?: string;
    total_taxa_bordero?: number;
    cpagar_expenses_count?: number;
  } | null>(null);

  // Modal Construtor / Editor de Modelo Dinâmico ("De -> Para" + Banco)
  const [showBuilderModal, setShowBuilderModal] = useState(false);
  const [editingTemplateId, setEditingTemplateId] = useState<number | null>(null);
  const [savingTemplate, setSavingTemplate] = useState(false);
  const [inspectingSample, setInspectingSample] = useState(false);
  const [detectedHeaders, setDetectedHeaders] = useState<string[]>([]);
  const [sampleRows, setSampleRows] = useState<Record<string, string>[]>([]);
  const [horusOptions, setHorusOptions] = useState<HorusOptionsPayload | null>(null);
  const [loadingHorusOptions, setLoadingHorusOptions] = useState(false);
  const [fornecedorSearchQuery, setFornecedorSearchQuery] = useState('');
  const [builderForm, setBuilderForm] = useState({
    name: '',
    short_name: '',
    channel_label: '',
    description: '',
    mode: 'SINGLE_FILE' as 'SINGLE_FILE' | 'DUAL_FILE',
    file_1_label: '',
    file_2_label: '',
    horus_match_field: 'NRO_NOTA_FISCAL',
    engine_preset: 'DYNAMIC',
    key_col: '',
    key_extract_rule: 'AUTO',
    key_regex: '',
    valor_liquido_col: '',
    valor_bruto_col: '',
    taxa_col: '',
    data_pagamento_col: '',
    tipo_transacao_col: '',
    cliente_col: '',
    documento_col: '',
    deduct_debit_rows: true,
    bridge_channel_key_col: '',
    bridge_horus_key_col: '',
    bridge_valor_pedido_col: '',
    forma_pagto: '',
    forma_pagto_credito_maior: '',
    banco: '',
    agencia: '',
    conta: '',
    carteira: '',
    payment_date_mode: 'CHANNEL_DATE',
    unify_installments: true,
    split_excess_launch: true,
    use_horus_value: false,
    launch_fee_as_expense: false,
    cp_fee_posting_mode: 'UNIFIED' as 'UNIFIED' | 'INDIVIDUAL',
    cp_cod_grp_fornecedor: '',
    cp_cod_fornecedor: '',
    cp_nom_fornecedor: '',
    cp_cod_departamento: '',
    cp_cod_centro_custo: '',
    cp_cod_grup_desp: '',
    cp_cod_despesa: '',
    cp_cod_forma: '',
  });

  // Aba Principal Estilo Access Moderno (/horus-direct/compras): DESK (Mesa), HISTORY (Histórico de Borderôs), BUILDER (Construtor/Configurar Modelo)
  const [activeMainTab, setActiveMainTab] = useState<'DESK' | 'HISTORY' | 'BUILDER'>('DESK');
  const [revertingClosingId, setRevertingClosingId] = useState<number | null>(null);

  // Histórico de Fechamentos
  const [showHistoryModal, setShowHistoryModal] = useState(false);
  const [closingsList, setClosingsList] = useState<any[]>([]);
  const [loadingClosings, setLoadingClosings] = useState(false);
  const [selectedClosingDetail, setSelectedClosingDetail] = useState<any | null>(null);
  const [loadingClosingDetail, setLoadingClosingDetail] = useState(false);

  const channelFileInputRef = useRef<HTMLInputElement>(null);
  const trayFileInputRef = useRef<HTMLInputElement>(null);
  const sampleFileInputRef = useRef<HTMLInputElement>(null);
  const rowRefs = useRef<Record<number, HTMLTableRowElement | null>>({});

  // Carrega os modelos dinâmicos da empresa
  const loadTemplates = async () => {
    setLoadingTemplates(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${API}/companies/${companyId}/horus-sql/dynamic-reconciliation/templates`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (res.ok) {
        const data = await res.json();
        if (data.default_filial) {
          setSelectedFilial(String(data.default_filial).trim());
        }
        const list: DynamicTemplate[] = Array.isArray(data.templates) ? data.templates : [];
        setTemplates(list);
        if (list.length > 0 && (!activeTemplateId || !list.some((t) => t.id === activeTemplateId))) {
          setActiveTemplateId(list[0].id);
        }
      }
    } catch {
      toast.error('Erro ao carregar modelos de conciliação.');
    } finally {
      setLoadingTemplates(false);
    }
  };

  useEffect(() => {
    loadTemplates();
  }, [companyId]);

  const activeTemplate = useMemo(
    () => templates.find((t) => t.id === activeTemplateId) || templates[0] || null,
    [templates, activeTemplateId]
  );

  // Sincroniza configurações quando o modelo ativo muda
  useEffect(() => {
    if (!activeTemplate) return;
    setBankConfig(activeTemplate.effective_bank);
    setPaymentDateMode(
      (activeTemplate.payment_date_mode || 'CHANNEL_DATE') as
        | 'CHANNEL_DATE'
        | 'SPECIFIC_DATE'
        | 'BORDERO_OPEN'
    );
    setUnifyInstallments(Boolean(activeTemplate.unify_installments));
    setSplitExcessLaunch(Boolean(activeTemplate.split_excess_launch));
    setUseHorusValue(
      Boolean(activeTemplate.use_horus_value ?? activeTemplate.column_mapping?.use_horus_value)
    );
    setFormaPagtoCreditoMaior(activeTemplate.forma_pagto_credito_maior || '');
    setLaunchFeeAsExpense(
      Boolean(
        activeTemplate.launch_fee_as_expense ??
          activeTemplate.column_mapping?.launch_fee_as_expense ??
          activeTemplate.effective_bank?.launch_fee_as_expense
      )
    );
    const cpMode = (activeTemplate.cp_fee_posting_mode ||
      activeTemplate.column_mapping?.cp_fee_posting_mode ||
      activeTemplate.effective_bank?.cp_fee_posting_mode ||
      'UNIFIED') as 'UNIFIED' | 'INDIVIDUAL';
    setCpFeePostingMode(cpMode === 'INDIVIDUAL' ? 'INDIVIDUAL' : 'UNIFIED');
  }, [activeTemplate]);

  const isDualFileMode = activeTemplate?.mode === 'DUAL_FILE';

  const fetchHorusOptions = async (qFornecedor?: string) => {
    setLoadingHorusOptions(true);
    try {
      const token = getToken();
      const qs = new URLSearchParams();
      if (qFornecedor && qFornecedor.trim()) {
        qs.set('q_fornecedor', qFornecedor.trim());
      }
      const res = await fetch(
        `${API}/companies/${companyId}/horus-sql/reconciliation/horus-options${
          qs.toString() ? `?${qs.toString()}` : ''
        }`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (res.ok) {
        const data = await res.json();
        const cp = data?.cpagar_options || {};
        setHorusOptions({
          bank_accounts: Array.isArray(data?.bank_accounts) ? data.bank_accounts : [],
          payment_forms: Array.isArray(data?.payment_forms) ? data.payment_forms : [],
          departamentos: Array.isArray(data?.departamentos)
            ? data.departamentos
            : Array.isArray(cp?.departamentos)
            ? cp.departamentos
            : [],
          centros_custo: Array.isArray(data?.centros_custo)
            ? data.centros_custo
            : Array.isArray(cp?.centros_custo)
            ? cp.centros_custo
            : [],
          grupos_despesa: Array.isArray(data?.grupos_despesa)
            ? data.grupos_despesa
            : Array.isArray(cp?.grupos_despesa)
            ? cp.grupos_despesa
            : [],
          despesas: Array.isArray(data?.despesas)
            ? data.despesas
            : Array.isArray(cp?.despesas)
            ? cp.despesas
            : [],
          grupos_fornecedor: Array.isArray(data?.grupos_fornecedor)
            ? data.grupos_fornecedor
            : Array.isArray(cp?.grupos_fornecedor)
            ? cp.grupos_fornecedor
            : [],
          fornecedores: Array.isArray(data?.fornecedores)
            ? data.fornecedores
            : Array.isArray(cp?.fornecedores)
            ? cp.fornecedores
            : [],
          recent_tariff_presets: Array.isArray(data?.recent_tariff_presets)
            ? data.recent_tariff_presets
            : Array.isArray(cp?.recent_tariff_presets)
            ? cp.recent_tariff_presets
            : [],
        });
      }
    } catch {
      // silencioso
    } finally {
      setLoadingHorusOptions(false);
    }
  };

  const handleSelectTemplate = (tplId: number) => {
    setActiveTemplateId(tplId);
    setChannelFile(null);
    setTrayFile(null);
    setSummary(null);
    setItemsReady([]);
    setItemsDivergence([]);
    setItemsAlreadyPaid([]);
    setItemsNotFound([]);
    setWarnings([]);
    setBorderoSuccess(null);
    setActiveRowIndex(0);
    if (channelFileInputRef.current) channelFileInputRef.current.value = '';
    if (trayFileInputRef.current) trayFileInputRef.current.value = '';
  };

  const handleMigratePresets = async () => {
    setMigratingPresets(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${API}/companies/${companyId}/horus-sql/dynamic-reconciliation/migrate-presets`,
        {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
        }
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erro ao sincronizar modelos padrão.');
      setTemplates(data.templates || []);
      toast.success(data.message || 'Modelos padrão migrados e sincronizados com sucesso!');
    } catch (e: any) {
      toast.error(e.message || 'Erro ao sincronizar modelos.');
    } finally {
      setMigratingPresets(false);
    }
  };

  // Abre modal para criar Novo Modelo ou Editar Modelo Existente
  const openBuilderModal = (tpl?: DynamicTemplate) => {
    setDetectedHeaders([]);
    setSampleRows([]);
    if (tpl) {
      setEditingTemplateId(tpl.id);
      const cm = tpl.column_mapping || {};
      setBuilderForm({
        name: tpl.name || '',
        short_name: tpl.short_name || '',
        channel_label: tpl.channel_label || '',
        description: tpl.description || '',
        mode: tpl.mode || 'SINGLE_FILE',
        file_1_label: tpl.file_1_label || '',
        file_2_label: tpl.file_2_label || '',
        horus_match_field: tpl.horus_match_field || 'NRO_NOTA_FISCAL',
        engine_preset: cm.engine_preset || 'DYNAMIC',
        key_col: cm.key_col || '',
        key_extract_rule: cm.key_extract_rule || 'AUTO',
        key_regex: cm.key_regex || '',
        valor_liquido_col: cm.valor_liquido_col || '',
        valor_bruto_col: cm.valor_bruto_col || '',
        taxa_col: cm.taxa_col || '',
        data_pagamento_col: cm.data_pagamento_col || '',
        tipo_transacao_col: cm.tipo_transacao_col || '',
        cliente_col: cm.cliente_col || '',
        documento_col: cm.documento_col || '',
        deduct_debit_rows: cm.deduct_debit_rows !== undefined ? Boolean(cm.deduct_debit_rows) : true,
        bridge_channel_key_col: cm.bridge_channel_key_col || '',
        bridge_horus_key_col: cm.bridge_horus_key_col || '',
        bridge_valor_pedido_col: cm.bridge_valor_pedido_col || '',
        forma_pagto: tpl.forma_pagto || tpl.effective_bank?.forma_pagto || '',
        forma_pagto_credito_maior: tpl.forma_pagto_credito_maior || '',
        banco: tpl.banco || tpl.effective_bank?.banco || '',
        agencia: tpl.agencia || tpl.effective_bank?.agencia || '',
        conta: tpl.conta || tpl.effective_bank?.conta || '',
        carteira: tpl.carteira || tpl.effective_bank?.carteira || '',
        payment_date_mode: tpl.payment_date_mode || 'CHANNEL_DATE',
        unify_installments: Boolean(tpl.unify_installments),
        split_excess_launch: Boolean(tpl.split_excess_launch),
        use_horus_value: Boolean(tpl.use_horus_value ?? cm.use_horus_value),
        launch_fee_as_expense: Boolean(
          tpl.launch_fee_as_expense ??
            cm.launch_fee_as_expense ??
            tpl.effective_bank?.launch_fee_as_expense
        ),
        cp_fee_posting_mode:
          ((tpl.cp_fee_posting_mode ||
            cm.cp_fee_posting_mode ||
            tpl.effective_bank?.cp_fee_posting_mode ||
            'UNIFIED') as 'UNIFIED' | 'INDIVIDUAL') === 'INDIVIDUAL'
            ? 'INDIVIDUAL'
            : 'UNIFIED',
        cp_cod_grp_fornecedor:
          tpl.cp_cod_grp_fornecedor ||
          cm.cp_cod_grp_fornecedor ||
          tpl.effective_bank?.cp_cod_grp_fornecedor ||
          '',
        cp_cod_fornecedor:
          tpl.cp_cod_fornecedor ||
          cm.cp_cod_fornecedor ||
          tpl.effective_bank?.cp_cod_fornecedor ||
          '',
        cp_nom_fornecedor:
          tpl.cp_nom_fornecedor ||
          cm.cp_nom_fornecedor ||
          tpl.effective_bank?.cp_nom_fornecedor ||
          '',
        cp_cod_departamento:
          tpl.cp_cod_departamento ||
          cm.cp_cod_departamento ||
          tpl.effective_bank?.cp_cod_departamento ||
          '',
        cp_cod_centro_custo:
          tpl.cp_cod_centro_custo ||
          cm.cp_cod_centro_custo ||
          tpl.effective_bank?.cp_cod_centro_custo ||
          '',
        cp_cod_grup_desp:
          tpl.cp_cod_grup_desp ||
          cm.cp_cod_grup_desp ||
          tpl.effective_bank?.cp_cod_grup_desp ||
          '',
        cp_cod_despesa:
          tpl.cp_cod_despesa ||
          cm.cp_cod_despesa ||
          tpl.effective_bank?.cp_cod_despesa ||
          '',
        cp_cod_forma:
          tpl.cp_cod_forma ||
          cm.cp_cod_forma ||
          tpl.effective_bank?.cp_cod_forma ||
          tpl.forma_pagto ||
          '',
      });
      const initialFornName =
        tpl.cp_nom_fornecedor ||
        cm.cp_nom_fornecedor ||
        tpl.effective_bank?.cp_nom_fornecedor ||
        '';
      setFornecedorSearchQuery(initialFornName);
      fetchHorusOptions(initialFornName || undefined);
    } else {
      setEditingTemplateId(null);
      const baseBank = activeTemplate?.effective_bank;
      setBuilderForm({
        name: '',
        short_name: '',
        channel_label: '',
        description: '',
        mode: 'SINGLE_FILE',
        file_1_label: '',
        file_2_label: '',
        horus_match_field: 'NRO_NOTA_FISCAL',
        engine_preset: 'DYNAMIC',
        key_col: '',
        key_extract_rule: 'AUTO',
        key_regex: '',
        valor_liquido_col: '',
        valor_bruto_col: '',
        taxa_col: '',
        data_pagamento_col: '',
        tipo_transacao_col: '',
        cliente_col: '',
        documento_col: '',
        deduct_debit_rows: true,
        bridge_channel_key_col: '',
        bridge_horus_key_col: '',
        bridge_valor_pedido_col: '',
        forma_pagto: baseBank?.forma_pagto || '',
        forma_pagto_credito_maior: baseBank?.forma_pagto_credito_maior || '',
        banco: baseBank?.banco || '',
        agencia: baseBank?.agencia || '',
        conta: baseBank?.conta || '',
        carteira: baseBank?.carteira || '',
        payment_date_mode: 'CHANNEL_DATE',
        unify_installments: true,
        split_excess_launch: true,
        use_horus_value: false,
        launch_fee_as_expense: false,
        cp_fee_posting_mode: 'UNIFIED',
        cp_cod_grp_fornecedor: baseBank?.cp_cod_grp_fornecedor || '',
        cp_cod_fornecedor: baseBank?.cp_cod_fornecedor || '',
        cp_nom_fornecedor: baseBank?.cp_nom_fornecedor || '',
        cp_cod_departamento: baseBank?.cp_cod_departamento || '',
        cp_cod_centro_custo: baseBank?.cp_cod_centro_custo || '',
        cp_cod_grup_desp: baseBank?.cp_cod_grup_desp || '',
        cp_cod_despesa: baseBank?.cp_cod_despesa || '',
        cp_cod_forma: baseBank?.cp_cod_forma || baseBank?.forma_pagto || '',
      });
      setFornecedorSearchQuery(baseBank?.cp_nom_fornecedor || '');
      fetchHorusOptions(baseBank?.cp_nom_fornecedor || undefined);
    }
    setActiveMainTab('BUILDER');
    setShowBuilderModal(false);
  };

  // Inspeciona planilha de exemplo para preencher automaticamente os cabeçalhos do De -> Para
  const handleInspectSampleSpreadsheet = async (file: File | undefined) => {
    if (!file) return;
    if (file.size > MAX_SHEET_BYTES) {
      toast.error('O arquivo excede o limite máximo de 10 MB.');
      return;
    }
    setInspectingSample(true);
    try {
      const token = getToken();
      const fd = new FormData();
      fd.append('file', file);
      const res = await fetch(
        `${API}/companies/${companyId}/horus-sql/dynamic-reconciliation/inspect-columns`,
        {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
          body: fd,
        }
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erro ao ler colunas da planilha.');

      setDetectedHeaders(data.headers || []);
      setSampleRows(data.sample_rows || []);
      const sug = data.suggested_mapping || {};
      setBuilderForm((prev) => ({
        ...prev,
        key_col: sug.key_col || prev.key_col,
        valor_liquido_col: sug.valor_liquido_col || prev.valor_liquido_col,
        valor_bruto_col: sug.valor_bruto_col || prev.valor_bruto_col,
        taxa_col: sug.taxa_col || prev.taxa_col,
        data_pagamento_col: sug.data_pagamento_col || prev.data_pagamento_col,
        tipo_transacao_col: sug.tipo_transacao_col || prev.tipo_transacao_col,
        cliente_col: sug.cliente_col || prev.cliente_col,
        documento_col: sug.documento_col || prev.documento_col,
      }));
      toast.success(
        `${(data.headers || []).length} colunas detectadas (cabeçalho na linha ${data.header_row_number})!`
      );
    } catch (e: any) {
      toast.error(e.message || 'Erro ao inspecionar planilha.');
    } finally {
      setInspectingSample(false);
    }
  };

  // Salva Novo Modelo ou Atualiza Modelo Existente
  const handleSaveTemplate = async () => {
    if (!builderForm.name.trim()) {
      toast.error('Informe o nome do Modelo de Conciliação.');
      return;
    }
    if (
      !builderForm.forma_pagto.trim() ||
      !builderForm.banco.trim() ||
      !builderForm.agencia.trim() ||
      !builderForm.conta.trim()
    ) {
      toast.error(
        'Preencha os códigos bancários do Horus (COD_FORMA, COD_BANCO, COD_AGENCIA e COD_CONTAC).'
      );
      return;
    }

    if (builderForm.launch_fee_as_expense) {
      if (
        !builderForm.cp_cod_grp_fornecedor.trim() ||
        !builderForm.cp_cod_fornecedor.trim() ||
        !builderForm.cp_cod_departamento.trim() ||
        !builderForm.cp_cod_centro_custo.trim() ||
        !builderForm.cp_cod_grup_desp.trim() ||
        !builderForm.cp_cod_despesa.trim()
      ) {
        toast.error(
          'Para ativar a 4ª Opção (Lançar Taxa como Despesa no Contas a Pagar), selecione Fornecedor, Departamento, Centro de Custo, Grupo de Despesa e Despesa.'
        );
        return;
      }
    }

    setSavingTemplate(true);
    try {
      const token = getToken();
      const payload = {
        name: builderForm.name.trim(),
        short_name: (builderForm.short_name || builderForm.name).trim(),
        channel_label: (
          builderForm.channel_label ||
          builderForm.short_name ||
          builderForm.name
        ).trim(),
        description: builderForm.description.trim(),
        mode: builderForm.mode,
        file_1_label: builderForm.file_1_label.trim(),
        file_2_label: builderForm.mode === 'DUAL_FILE' ? builderForm.file_2_label.trim() : null,
        horus_match_field: builderForm.horus_match_field,
        column_mapping: {
          engine_preset: builderForm.engine_preset || 'DYNAMIC',
          key_col: builderForm.key_col.trim(),
          key_extract_rule: builderForm.key_extract_rule,
          key_regex: builderForm.key_regex.trim(),
          valor_liquido_col: builderForm.valor_liquido_col.trim(),
          valor_bruto_col: builderForm.valor_bruto_col.trim(),
          taxa_col: builderForm.taxa_col.trim(),
          data_pagamento_col: builderForm.data_pagamento_col.trim(),
          tipo_transacao_col: builderForm.tipo_transacao_col.trim(),
          cliente_col: builderForm.cliente_col.trim(),
          documento_col: builderForm.documento_col.trim(),
          deduct_debit_rows: Boolean(builderForm.deduct_debit_rows),
          use_horus_value: Boolean(builderForm.use_horus_value),
          launch_fee_as_expense: Boolean(builderForm.launch_fee_as_expense),
          cp_fee_posting_mode: builderForm.cp_fee_posting_mode || 'UNIFIED',
          cp_cod_grp_fornecedor: builderForm.cp_cod_grp_fornecedor.trim(),
          cp_cod_fornecedor: builderForm.cp_cod_fornecedor.trim(),
          cp_nom_fornecedor: builderForm.cp_nom_fornecedor.trim(),
          cp_cod_departamento: builderForm.cp_cod_departamento.trim(),
          cp_cod_centro_custo: builderForm.cp_cod_centro_custo.trim(),
          cp_cod_grup_desp: builderForm.cp_cod_grup_desp.trim(),
          cp_cod_despesa: builderForm.cp_cod_despesa.trim(),
          cp_cod_forma:
            builderForm.cp_cod_forma.trim() || builderForm.forma_pagto.trim(),
          bridge_channel_key_col: builderForm.bridge_channel_key_col.trim(),
          bridge_horus_key_col: builderForm.bridge_horus_key_col.trim(),
          bridge_valor_pedido_col: builderForm.bridge_valor_pedido_col.trim(),
        },
        forma_pagto: builderForm.forma_pagto.trim(),
        forma_pagto_credito_maior: builderForm.forma_pagto_credito_maior.trim(),
        banco: builderForm.banco.trim(),
        agencia: builderForm.agencia.trim(),
        conta: builderForm.conta.trim(),
        carteira: builderForm.carteira.trim(),
        payment_date_mode: builderForm.payment_date_mode,
        unify_installments: Boolean(builderForm.unify_installments),
        split_excess_launch: Boolean(builderForm.split_excess_launch),
        use_horus_value: Boolean(builderForm.use_horus_value),
        launch_fee_as_expense: Boolean(builderForm.launch_fee_as_expense),
        cp_fee_posting_mode: builderForm.cp_fee_posting_mode || 'UNIFIED',
        cp_cod_grp_fornecedor: builderForm.cp_cod_grp_fornecedor.trim(),
        cp_cod_fornecedor: builderForm.cp_cod_fornecedor.trim(),
        cp_nom_fornecedor: builderForm.cp_nom_fornecedor.trim(),
        cp_cod_departamento: builderForm.cp_cod_departamento.trim(),
        cp_cod_centro_custo: builderForm.cp_cod_centro_custo.trim(),
        cp_cod_grup_desp: builderForm.cp_cod_grup_desp.trim(),
        cp_cod_despesa: builderForm.cp_cod_despesa.trim(),
        cp_cod_forma:
          builderForm.cp_cod_forma.trim() || builderForm.forma_pagto.trim(),
      };

      const url = editingTemplateId
        ? `${API}/companies/${companyId}/horus-sql/dynamic-reconciliation/templates/${editingTemplateId}`
        : `${API}/companies/${companyId}/horus-sql/dynamic-reconciliation/templates`;

      const res = await fetch(url, {
        method: editingTemplateId ? 'PUT' : 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erro ao salvar modelo.');

      setTemplates(data.templates || []);
      if (data.template?.id) {
        setActiveTemplateId(data.template.id);
      }
      setShowBuilderModal(false);
      setActiveMainTab('DESK');
      toast.success(
        editingTemplateId
          ? `Modelo "${builderForm.name}" atualizado com sucesso!`
          : `Novo modelo "${builderForm.name}" criado com sucesso!`
      );
    } catch (e: any) {
      toast.error(e.message || 'Erro ao salvar modelo.');
    } finally {
      setSavingTemplate(false);
    }
  };

  const handleDeleteTemplate = async (tpl: DynamicTemplate) => {
    if (!window.confirm(`Deseja realmente excluir o modelo "${tpl.name}"?`)) return;
    try {
      const token = getToken();
      const res = await fetch(
        `${API}/companies/${companyId}/horus-sql/dynamic-reconciliation/templates/${tpl.id}`,
        {
          method: 'DELETE',
          headers: { Authorization: `Bearer ${token}` },
        }
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erro ao excluir modelo.');
      setTemplates(data.templates || []);
      setShowBuilderModal(false);
      setActiveMainTab('DESK');
      toast.success(`Modelo "${tpl.name}" removido.`);
    } catch (e: any) {
      toast.error(e.message || 'Erro ao remover modelo.');
    }
  };

  // Validação de tamanho de arquivo (10 MB máx - Regra 1 AGENTS.md)
  const validateAndSetFile = (file: File | undefined, slot: 'CHANNEL' | 'TRAY') => {
    if (!file) return;
    if (file.size > MAX_SHEET_BYTES) {
      toast.error(
        `O arquivo "${file.name}" excede o limite máximo permitido de 10 MB para planilhas.`
      );
      return;
    }
    if (slot === 'CHANNEL') setChannelFile(file);
    else setTrayFile(file);
  };

  // Executa a conciliação usando o Modelo Dinâmico selecionado
  const handleRunReconciliation = async () => {
    if (!activeTemplate) return;
    if (!channelFile) {
      toast.error(`Selecione a planilha de ${activeTemplate.channel_label} para conciliar.`);
      return;
    }
    if (isDualFileMode && !trayFile) {
      toast.error(
        `O modelo "${activeTemplate.short_name}" utiliza 2 planilhas. Envie também o 2º arquivo.`
      );
      return;
    }

    setReading(true);
    setBorderoSuccess(null);
    setJobProgress({
      status: 'RUNNING',
      phase: 'LENDO_PLANILHAS',
      percent: 5,
      message: 'Enviando planilhas e aplicando mapeamento De/Para do modelo...',
      current_batch: 0,
      total_batches: 0,
      processed_orders: 0,
      total_orders: 0,
      horus_found_count: 0,
      elapsed_seconds: 0,
    });

    try {
      const token = getToken();
      const formData = new FormData();
      formData.append('file', channelFile);
      if (isDualFileMode && trayFile) {
        formData.append('tray_file', trayFile);
      }

      const qs = new URLSearchParams({
        template_id: String(activeTemplate.id),
        filial: selectedFilial.trim() || '1',
        async_job: 'true',
        unify_installments: unifyInstallments ? 'true' : 'false',
        split_excess_launch: splitExcessLaunch ? 'true' : 'false',
        use_horus_value: useHorusValue ? 'true' : 'false',
      });

      const res = await fetch(
        `${API}/companies/${companyId}/horus-sql/dynamic-reconciliation/preview?${qs.toString()}`,
        {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
          body: formData,
        }
      );

      const initialData = await res.json();
      if (!res.ok) {
        throw new Error(initialData.detail || 'Erro ao iniciar conciliação com o Horus SQL.');
      }

      let finalResult = initialData;
      if (initialData.job_id) {
        const jobId = initialData.job_id;
        let completed = false;
        while (!completed) {
          await new Promise((resolve) => setTimeout(resolve, 500));
          const pollRes = await fetch(
            `${API}/companies/${companyId}/horus-sql/reconciliation/jobs/${jobId}`,
            { headers: { Authorization: `Bearer ${token}` } }
          );
          if (!pollRes.ok) {
            const errData = await pollRes.json().catch(() => ({}));
            throw new Error(errData.detail || 'Falha ao consultar progresso da conciliação.');
          }
          const jobState = await pollRes.json();
          setJobProgress({
            status: jobState.status,
            phase: jobState.phase || 'CONSULTANDO_HORUS',
            percent: jobState.percent ?? 20,
            message: jobState.message || 'Consultando títulos no Horus ERP...',
            current_batch: jobState.current_batch || 0,
            total_batches: jobState.total_batches || 0,
            processed_orders: jobState.processed_orders || 0,
            total_orders: jobState.total_orders || 0,
            horus_found_count: jobState.horus_found_count || 0,
            elapsed_seconds: jobState.elapsed_seconds || 0,
          });

          if (jobState.status === 'ERROR' || jobState.status === 'FAILED') {
            throw new Error(
              jobState.error || jobState.message || 'Erro durante o processamento dos lotes SQL.'
            );
          }
          if (jobState.status === 'COMPLETED' && jobState.result) {
            finalResult = jobState.result;
            completed = true;
          }
        }
      }

      setSummary(finalResult.summary);
      if (finalResult.bank_config) setBankConfig(finalResult.bank_config);
      setWarnings(Array.isArray(finalResult.warnings) ? finalResult.warnings : []);
      setItemsReady(
        (finalResult.items_ready || []).map((i: ReleaseItem) => ({ ...i, selected: true }))
      );
      setItemsDivergence(
        (finalResult.items_divergence || []).map((i: ReleaseItem) => ({ ...i, selected: true }))
      );
      setItemsAlreadyPaid(finalResult.items_already_paid || []);
      setItemsNotFound(finalResult.items_not_found || []);
      setActiveFilterTab('all');
      setActiveRowIndex(0);
      toast.success('Conciliação finalizada com 100% de integridade!');
    } catch (e: any) {
      toast.error(e.message || 'Falha ao processar planilhas.');
    } finally {
      setReading(false);
      setJobProgress(null);
    }
  };

  // Lista consolidada para a grade Excel
  const unifiedRows = useMemo(() => {
    const r = itemsReady.map((i) => ({ ...i, _category: 'ready' as const }));
    const d = itemsDivergence.map((i) => ({ ...i, _category: 'divergence' as const }));
    const p = itemsAlreadyPaid.map((i) => ({ ...i, _category: 'already_paid' as const }));
    const n = itemsNotFound.map((i) => ({ ...i, _category: 'not_found' as const }));
    return [...r, ...d, ...p, ...n];
  }, [itemsReady, itemsDivergence, itemsAlreadyPaid, itemsNotFound]);

  const filteredRows = useMemo(() => {
    return unifiedRows.filter((row) => {
      if (activeFilterTab === 'abertos' && row.situacao_horus !== 'ABERTO') return false;
      if (activeFilterTab === 'credito_maior' && !(Number(row.valor_credito_maior || 0) > 0.009))
        return false;
      if (activeFilterTab === 'pagos' && row.situacao_horus !== 'PAGO') return false;
      if (activeFilterTab === 'divergence' && row._category !== 'divergence') return false;
      if (activeFilterTab === 'not_found' && row._category !== 'not_found') return false;

      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase();
        const matchCanal = (row.pedido_canal || '').toLowerCase().includes(q);
        const matchTray = (row.pedido_tray || '').toLowerCase().includes(q);
        const matchWeb = (row.pedido_web || '').toLowerCase().includes(q);
        const matchCli = (row.cliente_nome || '').toLowerCase().includes(q);
        const matchDoc = (row.documento || '').toLowerCase().includes(q);
        const matchNf = String(row.nro_nota_fiscal || '').toLowerCase().includes(q);
        const matchLanc = String(row.nro_lancamento || '').includes(q);
        const matchPed = String(row.cod_ped_venda || '').includes(q);
        return (
          matchCanal ||
          matchTray ||
          matchWeb ||
          matchCli ||
          matchDoc ||
          matchNf ||
          matchLanc ||
          matchPed
        );
      }
      return true;
    });
  }, [unifiedRows, activeFilterTab, searchQuery]);

  useEffect(() => {
    setActiveRowIndex(0);
  }, [activeFilterTab, searchQuery]);

  // Selecionados para gerar Borderô
  const selectedReleases = useMemo(() => {
    return [
      ...itemsReady.filter((i) => i.selected && i.nro_lancamento),
      ...itemsDivergence.filter((i) => i.selected && i.nro_lancamento),
    ];
  }, [itemsReady, itemsDivergence]);

  const totalSelectedBrutoAmount = useMemo(() => {
    return selectedReleases.reduce((acc, cur) => acc + (cur.valor_horus || cur.valor_vindi || 0), 0);
  }, [selectedReleases]);

  const totalSelectedTaxaAmount = useMemo(() => {
    return selectedReleases.reduce(
      (acc, cur) =>
        acc + (cur.diff_taxa !== undefined ? Math.abs(cur.diff_taxa) : cur.taxa || 0),
      0
    );
  }, [selectedReleases]);

  const totalSelectedAmount = useMemo(() => {
    return selectedReleases.reduce((acc, cur) => {
      if (unifyInstallments && cur.valor_liquido !== undefined && cur.valor_liquido > 0) {
        return acc + cur.valor_liquido;
      }
      return acc + (cur.valor_horus || cur.valor_vindi || 0);
    }, 0);
  }, [selectedReleases, unifyInstallments]);

  const toggleItemSelection = (nro_lancamento: number | undefined, cat: string | undefined) => {
    if (!nro_lancamento) return;
    if (cat === 'ready') {
      setItemsReady((prev) =>
        prev.map((item) =>
          item.nro_lancamento === nro_lancamento ? { ...item, selected: !item.selected } : item
        )
      );
    } else if (cat === 'divergence') {
      setItemsDivergence((prev) =>
        prev.map((item) =>
          item.nro_lancamento === nro_lancamento ? { ...item, selected: !item.selected } : item
        )
      );
    }
  };

  const toggleSelectAllOpen = (selectAll: boolean) => {
    setItemsReady((prev) => prev.map((i) => ({ ...i, selected: selectAll })));
    setItemsDivergence((prev) => prev.map((i) => ({ ...i, selected: selectAll })));
  };

  // Geração do Borderô no Horus ERP com Acompanhamento em Tempo Real
  const handleConfirmBordero = async () => {
    if (!activeTemplate) return;
    if (selectedReleases.length === 0) {
      toast.error('Selecione pelo menos um lançamento em aberto para gerar o borderô.');
      return;
    }
    if (paymentDateMode === 'SPECIFIC_DATE' && !specificPaymentDate.trim()) {
      toast.error('Informe a data específica de pagamento.');
      return;
    }

    setCreatingBordero(true);
    setBorderoProgress({
      status: 'RUNNING',
      phase: 'VALIDANDO_SEGURANCA',
      percent: 5,
      message: 'Validando integridade e bloqueio concorrente dos títulos no Horus ERP...',
      current_batch: 0,
      total_batches: Math.max(1, Math.ceil(selectedReleases.length / 200)),
      processed_orders: 0,
      total_orders: selectedReleases.length,
      horus_found_count: 0,
      elapsed_seconds: 0,
    });

    try {
      const token = getToken();
      const effCfg = activeTemplate.effective_bank;
      if (launchFeeAsExpense) {
        if (
          !effCfg?.cp_cod_grp_fornecedor ||
          !effCfg?.cp_cod_fornecedor ||
          !effCfg?.cp_cod_departamento ||
          !effCfg?.cp_cod_centro_custo ||
          !effCfg?.cp_cod_grup_desp ||
          !effCfg?.cp_cod_despesa
        ) {
          toast.error(
            'A 4ª Opção (Lançar Taxa no Contas a Pagar) está ativa, mas os códigos de Fornecedor/Departamento/Centro de Custo/Despesa ainda não foram salvos no Modelo. Clique em "Editar Modelo" primeiro.'
          );
          setCreatingBordero(false);
          setBorderoProgress(null);
          return;
        }
      }

      const payload = {
        profile_code: activeTemplate.code,
        payment_date_mode: paymentDateMode,
        unify_installments: unifyInstallments,
        split_excess_launch: splitExcessLaunch,
        forma_pagto_credito_maior: formaPagtoCreditoMaior || undefined,
        launch_fee_as_expense: launchFeeAsExpense,
        cp_fee_posting_mode: cpFeePostingMode,
        cp_cod_grp_fornecedor: effCfg?.cp_cod_grp_fornecedor || undefined,
        cp_cod_fornecedor: effCfg?.cp_cod_fornecedor || undefined,
        cp_nom_fornecedor: effCfg?.cp_nom_fornecedor || undefined,
        cp_cod_departamento: effCfg?.cp_cod_departamento || undefined,
        cp_cod_centro_custo: effCfg?.cp_cod_centro_custo || undefined,
        cp_cod_grup_desp: effCfg?.cp_cod_grup_desp || undefined,
        cp_cod_despesa: effCfg?.cp_cod_despesa || undefined,
        cp_cod_forma: effCfg?.cp_cod_forma || effCfg?.forma_pagto || undefined,
        channel_filename: channelFile?.name || undefined,
        tray_filename: trayFile?.name || undefined,
        specific_payment_date:
          paymentDateMode === 'SPECIFIC_DATE' ? specificPaymentDate : undefined,
        releases: selectedReleases.map((r) => ({
          nro_lancamento: r.nro_lancamento!,
          cod_filial: String(r.cod_filial ?? (selectedFilial || '1')),
          cod_ped_venda: r.cod_ped_venda,
          pedido_web: r.pedido_web,
          pedido_canal: r.pedido_canal || r.pedido_web,
          pedido_tray: r.pedido_tray || undefined,
          nro_nota_fiscal: r.nro_nota_fiscal || undefined,
          cliente_nome: r.cliente_nome || undefined,
          valor: r.valor_horus || r.valor_vindi,
          valor_liquido: r.valor_liquido,
          taxa: r.diff_taxa !== undefined ? Math.abs(r.diff_taxa) : r.taxa || 0,
          valor_horus_original: r.valor_horus_original ?? r.valor_horus,
          valor_credito_maior: r.valor_credito_maior || 0,
          unificadas_qtd: r.unificadas_qtd || 1,
          grouped_lancto_ids: r.grouped_lancto_ids,
          status: r.status_horus || 'AB',
          data_pagamento: r.data_pagamento || '',
        })),
      };

      const res = await fetch(
        `${API}/companies/${companyId}/horus-sql/dynamic-reconciliation/bordero?template_id=${activeTemplate.id}&async_job=true`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify(payload),
        }
      );

      const initialData = await res.json();
      if (!res.ok) {
        throw new Error(initialData.detail || 'Erro ao gerar borderô no Horus.');
      }

      let data = initialData;
      if (initialData.job_id && initialData.status === 'RUNNING') {
        const jobId = initialData.job_id;
        while (true) {
          await new Promise((resolve) => setTimeout(resolve, 450));
          const pollRes = await fetch(
            `${API}/companies/${companyId}/horus-sql/reconciliation/jobs/${jobId}`,
            { headers: { Authorization: `Bearer ${token}` } }
          );
          if (!pollRes.ok) {
            const errJson = await pollRes.json().catch(() => ({}));
            throw new Error(
              errJson.detail || 'Falha ao consultar andamento da geração do Borderô.'
            );
          }
          const jobState = await pollRes.json();
          setBorderoProgress({
            status: jobState.status,
            phase: jobState.phase || 'PROCESSANDO',
            percent: jobState.percent ?? jobState.progress ?? 50,
            message: jobState.message || 'Processando lotes SQL...',
            current_batch: jobState.current_batch ?? 0,
            total_batches: jobState.total_batches ?? 1,
            processed_orders: jobState.processed_orders ?? 0,
            total_orders: jobState.total_orders ?? selectedReleases.length,
            horus_found_count: jobState.horus_found_count ?? 0,
            elapsed_seconds: jobState.elapsed_seconds ?? 0,
            bordero_number: jobState.bordero_number,
          });

          if (jobState.status === 'FAILED' || jobState.status === 'ERROR') {
            throw new Error(
              jobState.error || jobState.message || 'Erro na transação SQL do Borderô.'
            );
          }
          if (jobState.status === 'COMPLETED' && jobState.result) {
            data = jobState.result;
            await new Promise((resolve) => setTimeout(resolve, 450));
            break;
          }
        }
      }

      setBorderoSuccess({
        number: data.bordero_number,
        total: data.total_valor,
        qtd: data.itens_baixados,
        verified_count: data.security_verification?.verified_count ?? data.itens_baixados,
        completed_at: data.security_verification?.completed_at,
        payment_date_mode: data.payment_date_mode || paymentDateMode,
      });
      setShowBorderoModal(false);
      toast.success(data.message || `Borderô #${data.bordero_number} gerado com sucesso!`);

      const processedLanctos = new Set(selectedReleases.map((r) => r.nro_lancamento));
      const newlyPaid = [
        ...itemsReady.filter((i) => processedLanctos.has(i.nro_lancamento)),
        ...itemsDivergence.filter((i) => processedLanctos.has(i.nro_lancamento)),
      ].map((i) => ({
        ...i,
        selected: false,
        cod_bordero: data.bordero_number,
        situacao_horus: 'PAGO',
        motivo: `Vinculado ao Borderô #${data.bordero_number}.`,
      }));

      setItemsReady((prev) => prev.filter((i) => !processedLanctos.has(i.nro_lancamento)));
      setItemsDivergence((prev) => prev.filter((i) => !processedLanctos.has(i.nro_lancamento)));
      setItemsAlreadyPaid((prev) => [...newlyPaid, ...prev]);
    } catch (e: any) {
      toast.error(e.message || 'Erro ao gravar borderô.');
    } finally {
      setCreatingBordero(false);
      setBorderoProgress(null);
    }
  };

  // Histórico de Fechamentos salvos no banco do Cronuz
  const loadClosingsList = async () => {
    setLoadingClosings(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${API}/companies/${companyId}/horus-sql/reconciliation/closings?limit=100`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (res.ok) {
        const data = await res.json();
        setClosingsList(data.closings || []);
      }
    } catch {
      // silencioso
    } finally {
      setLoadingClosings(false);
    }
  };

  useEffect(() => {
    loadClosingsList();
  }, [companyId]);

  const openHistoryModal = async () => {
    setActiveMainTab('HISTORY');
    setShowHistoryModal(false);
    setSelectedClosingDetail(null);
    await loadClosingsList();
  };

  const handleInspectClosingDetail = async (closingId: number) => {
    setLoadingClosingDetail(true);
    try {
      const token = getToken();
      const res = await fetch(
        `${API}/companies/${companyId}/horus-sql/reconciliation/closings/${closingId}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (res.ok) {
        const data = await res.json();
        setSelectedClosingDetail(data.closing);
      } else {
        toast.error('Erro ao carregar detalhes do fechamento.');
      }
    } catch {
      toast.error('Erro ao carregar itens do fechamento.');
    } finally {
      setLoadingClosingDetail(false);
    }
  };

  const handleRevertClosingBordero = async (closing: any) => {
    const codBordero = closing?.cod_bordero || closing?.bordero_number;
    const totalTitles = closing?.total_titles || 0;
    if (
      !window.confirm(
        `Confirma DESFAZER e ESTORNAR o Borderô #${codBordero} (${totalTitles} títulos) no Horus ERP?\n\n` +
          `• Os ${totalTitles} títulos voltarão para Aberto (AB) unificados com o valor cheio da nota;\n` +
          `• Os lançamentos automáticos serão removidos do Fechamento Bancário (BLANCTOS);\n` +
          `• Eventuais lançamentos separados de Crédito Maior ou Despesas de Taxa vinculadas a este Borderô serão desfeitos.`
      )
    ) {
      return;
    }

    setRevertingClosingId(closing.id);
    try {
      const token = getToken();
      const res = await fetch(
        `${API}/companies/${companyId}/horus-sql/reconciliation/closings/${closing.id}/revert`,
        {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
        }
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `Erro ao estornar Borderô #${codBordero}.`);
      }
      toast.success(
        data.message || `Borderô #${codBordero} desfeito e restaurado para Aberto (AB) no Horus!`
      );
      setSelectedClosingDetail(null);
      await loadClosingsList();
    } catch (e: any) {
      toast.error(e.message || 'Falha ao estornar Borderô no Horus.');
    } finally {
      setRevertingClosingId(null);
    }
  };

  const exportClosingDetailToCsv = (closing: any) => {
    const items = closing?.items || [];
    if (!items.length) {
      toast.error('Nenhum item registrado neste fechamento.');
      return;
    }
    const headers = [
      'Borderô Horus',
      'Modelo',
      'Pedido Canal / Chave',
      'Pedido Tray',
      'Pedido Horus',
      'Lançamento Principal',
      'NF',
      'Cliente',
      'Valor Bruto',
      'Taxa Abatida',
      'Valor Líquido Baixado',
      'Valor Orig. Horus',
      'Crédito Maior Separado',
      'Novo Lanç. Crédito Maior',
      'Parcelas Unificadas',
      'Data Pagamento',
    ];
    const escape = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const fmtNum = (v: number | undefined) =>
      v !== undefined && v !== null ? Number(v).toFixed(2).replace('.', ',') : '0,00';

    const rows = items.map((it: any) =>
      [
        closing.cod_bordero || closing.bordero_number,
        closing.profile_name || closing.profile_code,
        it.pedido_canal || it.pedido_web || '',
        it.pedido_tray || '-',
        it.cod_ped_venda || '',
        it.nro_lancamento || '',
        it.nro_nota_fiscal || '',
        it.cliente_nome || '',
        fmtNum(it.valor_bruto),
        fmtNum(it.taxa),
        fmtNum(it.valor_liquido),
        fmtNum(it.valor_horus_original),
        fmtNum(it.valor_credito_maior),
        it.novo_lancamento_credito_maior || '-',
        it.unificadas_qtd || 1,
        it.data_pagamento || '',
      ]
        .map(escape)
        .join(';')
    );

    const bom = '\uFEFF';
    const csv = bom + [headers.map(escape).join(';'), ...rows].join('\r\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `fechamento_bordero_${closing.cod_bordero || closing.bordero_number}_${(closing.profile_code || 'modelo').toLowerCase()}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    toast.success(`Fechamento do Borderô #${closing.cod_bordero || closing.bordero_number} exportado com sucesso!`);
  };

  const matchMeta =
    HORUS_MATCH_LABELS[activeTemplate?.horus_match_field || 'AUTO'] || HORUS_MATCH_LABELS.AUTO;

  return (
    <div className="w-full space-y-2.5 pb-12 font-sans text-xs">
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* BARRA DE NAVEGAÇÃO FIXA NO TOPO (PADRÃO ACCESS MODERNO / COMPRAS)     */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      <div className="flex items-center justify-between gap-2 bg-slate-100/90 dark:bg-slate-900 border border-slate-300/90 dark:border-slate-800 rounded-xl px-2.5 py-1.5 shadow-2xs overflow-x-auto scrollbar-none">
        <div className="flex items-center gap-1 overflow-x-auto scrollbar-none">
          <span className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-[10px] font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300 shrink-0">
            <Pin className="w-3 h-3 text-indigo-600 dark:text-indigo-400" />
            Modelos De/Para
          </span>

          <div className="h-4 w-px bg-slate-300 dark:bg-slate-700 mx-0.5 shrink-0" />

          <button
            type="button"
            onClick={() => setActiveMainTab('DESK')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] transition-all shrink-0 cursor-pointer border ${
              activeMainTab === 'DESK'
                ? 'bg-indigo-600 border-indigo-700 text-white font-bold shadow-2xs'
                : 'bg-white/80 dark:bg-slate-900 border-transparent hover:border-slate-300 dark:hover:border-slate-700 text-slate-700 dark:text-slate-300 font-semibold hover:bg-white dark:hover:bg-slate-800'
            }`}
          >
            <Sliders className={`w-3.5 h-3.5 ${activeMainTab === 'DESK' ? 'text-white' : 'text-slate-500'}`} />
            <span>Mesa de Conciliação</span>
            {summary && (
              <span
                className={`px-1.5 py-0.2 rounded font-mono text-[10px] font-bold ${
                  activeMainTab === 'DESK'
                    ? 'bg-white/20 text-white'
                    : 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/70 dark:text-emerald-300'
                }`}
              >
                {summary.abertos_qtd ?? summary.ready_qtd} AB
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={openHistoryModal}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] transition-all shrink-0 cursor-pointer border ${
              activeMainTab === 'HISTORY'
                ? 'bg-indigo-600 border-indigo-700 text-white font-bold shadow-2xs'
                : 'bg-white/80 dark:bg-slate-900 border-transparent hover:border-slate-300 dark:hover:border-slate-700 text-slate-700 dark:text-slate-300 font-semibold hover:bg-white dark:hover:bg-slate-800'
            }`}
          >
            <History className={`w-3.5 h-3.5 ${activeMainTab === 'HISTORY' ? 'text-white' : 'text-slate-500'}`} />
            <span>Histórico de Borderôs</span>
            {closingsList.length > 0 && (
              <span
                className={`px-1.5 py-0.2 rounded font-mono text-[10px] font-bold ${
                  activeMainTab === 'HISTORY'
                    ? 'bg-white/20 text-white'
                    : 'bg-slate-200/80 dark:bg-slate-800 text-slate-700 dark:text-slate-300'
                }`}
              >
                {closingsList.length}
              </span>
            )}
          </button>

          {activeTemplate && (
            <button
              type="button"
              onClick={() => openBuilderModal(activeTemplate)}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] transition-all shrink-0 cursor-pointer border ${
                activeMainTab === 'BUILDER' && editingTemplateId
                  ? 'bg-indigo-600 border-indigo-700 text-white font-bold shadow-2xs'
                  : 'bg-white/80 dark:bg-slate-900 border-transparent hover:border-slate-300 dark:hover:border-slate-700 text-slate-700 dark:text-slate-300 font-semibold hover:bg-white dark:hover:bg-slate-800'
              }`}
            >
              <Settings
                className={`w-3.5 h-3.5 ${
                  activeMainTab === 'BUILDER' && editingTemplateId ? 'text-white' : 'text-slate-500'
                }`}
              />
              <span>Configurar Modelo ({activeTemplate.short_name})</span>
            </button>
          )}

          <button
            type="button"
            onClick={() => openBuilderModal(undefined)}
            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] transition-all shrink-0 cursor-pointer border ${
              activeMainTab === 'BUILDER' && !editingTemplateId
                ? 'bg-indigo-600 border-indigo-700 text-white font-bold shadow-2xs'
                : 'bg-white/80 dark:bg-slate-900 border-transparent hover:border-slate-300 dark:hover:border-slate-700 text-indigo-700 dark:text-indigo-300 font-bold hover:bg-white dark:hover:bg-slate-800'
            }`}
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Novo Modelo</span>
          </button>

          <div className="h-4 w-px bg-slate-300 dark:bg-slate-700 mx-0.5 shrink-0" />

          <Link
            href="/horus-direct/financeiro-vindi"
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-semibold text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white hover:bg-white dark:hover:bg-slate-800 border border-transparent hover:border-slate-300 transition-all shrink-0"
          >
            <ArrowRightLeft className="w-3.5 h-3.5 text-slate-400" />
            <span>Conciliações Fixas (Shopee/Vindi)</span>
          </Link>
        </div>

        {/* Resumo Bancário Rápido no Canto Direito */}
        {activeTemplate && (
          <div
            onClick={() => openBuilderModal(activeTemplate)}
            className="hidden md:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-[11px] font-mono text-slate-700 dark:text-slate-200 cursor-pointer hover:border-indigo-400 shrink-0"
            title="Clique para editar o mapeamento De/Para, Banco e Despesas Contas a Pagar deste modelo"
          >
            <Building2 className="w-3.5 h-3.5 text-indigo-600 shrink-0" />
            <span>
              {activeTemplate.bank_configured
                ? `Filial ${selectedFilial} • Forma ${activeTemplate.effective_bank.forma_pagto} • Bco ${activeTemplate.effective_bank.banco} / Ag ${activeTemplate.effective_bank.agencia} / CC ${activeTemplate.effective_bank.conta}`
                : 'Configurar Banco do Modelo'}
            </span>
            {launchFeeAsExpense && (
              <span className="px-1.5 py-0.2 rounded bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 text-[10px] font-sans font-bold">
                4ª Opção CP Ativa
              </span>
            )}
          </div>
        )}
      </div>

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* ABA 1: MESA DE CONCILIAÇÃO DINÂMICA (ESTILO ACCESS MODERNO / COMPRAS) */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {activeMainTab === 'DESK' && (
        <div className="space-y-2.5">
          {/* Barra Superior Compacta: Filial + Pílulas de Modelos + Toggles Rápidos */}
          <div className="bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-800 rounded-xl p-2.5 flex flex-col xl:flex-row xl:items-center justify-between gap-2 shadow-2xs">
            <div className="flex flex-wrap items-center gap-1.5">
              {/* Filial Horus */}
              <div className="inline-flex items-center gap-1.5 bg-slate-100 dark:bg-slate-950 border border-slate-300 dark:border-slate-800 rounded-lg px-2.5 py-1">
                <Building2 className="w-3.5 h-3.5 text-indigo-600 shrink-0" />
                <span className="text-[10px] font-bold uppercase text-slate-500">Filial:</span>
                <input
                  type="text"
                  value={selectedFilial}
                  onChange={(e) => setSelectedFilial(e.target.value)}
                  className="w-8 bg-transparent text-center font-mono text-[11px] font-bold text-slate-900 dark:text-white focus:outline-none"
                />
              </div>

              <div className="h-4 w-px bg-slate-300 dark:bg-slate-700 mx-0.5 hidden sm:block" />

              {/* Pílulas de Modelos */}
              {loadingTemplates ? (
                <span className="text-[11px] text-slate-400 flex items-center gap-1.5 px-2">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" /> Carregando modelos...
                </span>
              ) : (
                templates.map((tpl) => {
                  const isSelected = tpl.id === activeTemplate?.id;
                  return (
                    <button
                      key={tpl.id}
                      type="button"
                      onClick={() => handleSelectTemplate(tpl.id)}
                      className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition cursor-pointer flex items-center gap-1.5 ${
                        isSelected
                          ? 'bg-slate-900 text-white border-slate-900 dark:bg-indigo-600 dark:border-indigo-500 font-bold shadow-2xs'
                          : 'bg-slate-50 dark:bg-slate-800/70 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:bg-slate-100'
                      }`}
                    >
                      <span>{tpl.short_name}</span>
                      <span
                        className={`text-[9px] px-1 py-0.2 rounded font-mono ${
                          isSelected
                            ? 'bg-white/20 text-white'
                            : 'bg-slate-200/70 dark:bg-slate-700 text-slate-500 dark:text-slate-300'
                        }`}
                      >
                        {tpl.mode === 'DUAL_FILE' ? '2 Arq' : tpl.horus_match_field}
                      </span>
                    </button>
                  );
                })
              )}
            </div>

            {/* Toggles Rápidos + Sincronizar Padrões */}
            <div className="flex flex-wrap items-center gap-1.5 shrink-0">
              <div
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950"
                title="Unifica parcelas em aberto da mesma nota em 1 único lançamento"
              >
                <span className="text-[10px] font-bold uppercase text-slate-500">Unificar Parcelas:</span>
                <button
                  type="button"
                  onClick={() => setUnifyInstallments(true)}
                  className={`px-1.5 py-0.5 rounded text-[10px] font-bold cursor-pointer ${
                    unifyInstallments ? 'bg-emerald-600 text-white' : 'text-slate-500'
                  }`}
                >
                  SIM
                </button>
                <button
                  type="button"
                  onClick={() => setUnifyInstallments(false)}
                  className={`px-1.5 py-0.5 rounded text-[10px] font-bold cursor-pointer ${
                    !unifyInstallments ? 'bg-slate-700 text-white' : 'text-slate-500'
                  }`}
                >
                  NÃO
                </button>
              </div>

              <div
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg border border-emerald-300 dark:border-emerald-800 bg-emerald-50/50 dark:bg-emerald-950/30"
                title="4ª Opção: Baixa o valor bruto da venda no Contas a Receber e lança a taxa como Despesa no Contas a Pagar"
              >
                <span className="text-[10px] font-bold uppercase text-emerald-800 dark:text-emerald-300">
                  4ª Opção (Taxa CP):
                </span>
                <button
                  type="button"
                  onClick={() => setLaunchFeeAsExpense(true)}
                  className={`px-1.5 py-0.5 rounded text-[10px] font-bold cursor-pointer ${
                    launchFeeAsExpense ? 'bg-emerald-600 text-white' : 'text-slate-500'
                  }`}
                >
                  SIM
                </button>
                <button
                  type="button"
                  onClick={() => setLaunchFeeAsExpense(false)}
                  className={`px-1.5 py-0.5 rounded text-[10px] font-bold cursor-pointer ${
                    !launchFeeAsExpense ? 'bg-slate-700 text-white' : 'text-slate-500'
                  }`}
                >
                  NÃO
                </button>
              </div>

              <button
                type="button"
                onClick={handleMigratePresets}
                disabled={migratingPresets}
                title="Sincroniza os códigos bancários da rotina atual (Vindi/Shopee) e garante os 5 modelos padrão"
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-slate-700 dark:text-slate-200 cursor-pointer"
              >
                {migratingPresets ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-600" />
                ) : (
                  <RefreshCw className="h-3.5 w-3.5 text-indigo-600" />
                )}
                Sincronizar Padrões
              </button>
            </div>
          </div>

          {/* Card Compacto de Entrada de Planilhas + Resumo De/Para do Modelo */}
          {activeTemplate && (
            <div className="bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-800 rounded-xl p-2.5 shadow-2xs space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-[11px]">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-bold text-slate-600 dark:text-slate-300">Vínculo Horus:</span>
                  <span className="rounded bg-indigo-100 dark:bg-indigo-950/70 text-indigo-800 dark:text-indigo-300 px-1.5 py-0.2 text-[10px] font-mono font-bold">
                    {matchMeta.label}
                  </span>
                  {activeTemplate.column_mapping?.key_col && (
                    <span className="text-slate-500">
                      • Coluna Chave:{' '}
                      <b className="font-mono text-slate-800 dark:text-slate-200">
                        {activeTemplate.column_mapping.key_col}
                      </b>{' '}
                      ({activeTemplate.column_mapping.key_extract_rule || 'AUTO'})
                    </span>
                  )}
                  {Boolean(
                    activeTemplate.use_horus_value ??
                      activeTemplate.column_mapping?.use_horus_value
                  ) ? (
                    <span className="rounded bg-emerald-100 dark:bg-emerald-950/70 text-emerald-800 dark:text-emerald-300 px-1.5 py-0.2 text-[10px] font-bold">
                      Valor do Título no Horus
                    </span>
                  ) : (
                    activeTemplate.column_mapping?.valor_liquido_col && (
                      <span className="text-slate-500">
                        • Coluna Valor Líq:{' '}
                        <b className="font-mono text-slate-800 dark:text-slate-200">
                          {activeTemplate.column_mapping.valor_liquido_col}
                        </b>
                      </span>
                    )
                  )}
                </div>
                <span className="text-slate-500">
                  Regra:{' '}
                  <b className="text-slate-700 dark:text-slate-200">
                    {activeTemplate.payment_date_mode === 'CHANNEL_DATE'
                      ? 'Data da Planilha (PG)'
                      : activeTemplate.payment_date_mode === 'SPECIFIC_DATE'
                      ? 'Data Específica (PG)'
                      : 'Borderô Aberto (AP)'}
                  </b>
                </span>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-12 gap-2 items-center">
                {/* Slot 1 */}
                <div className={isDualFileMode ? 'lg:col-span-5' : 'lg:col-span-9'}>
                  <div
                    onClick={() => channelFileInputRef.current?.click()}
                    className={`cursor-pointer rounded-lg border px-3 py-2 transition-all flex items-center justify-between gap-2 ${
                      channelFile
                        ? 'border-emerald-400 bg-emerald-50/50 dark:border-emerald-700 dark:bg-emerald-950/20'
                        : 'border-slate-300 hover:border-indigo-400 bg-slate-50/70 dark:border-slate-700 dark:bg-slate-950'
                    }`}
                  >
                    <input
                      ref={channelFileInputRef}
                      type="file"
                      accept=".xlsx,.xls,.csv"
                      onChange={(e) => validateAndSetFile(e.target.files?.[0], 'CHANNEL')}
                      className="hidden"
                    />
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="w-5 h-5 rounded bg-indigo-600 text-white text-[10px] font-mono font-bold flex items-center justify-center shrink-0">
                        1
                      </span>
                      <FileSpreadsheet
                        className={`h-4 w-4 shrink-0 ${
                          channelFile ? 'text-emerald-600' : 'text-slate-400'
                        }`}
                      />
                      <div className="min-w-0">
                        <p className="text-[11px] font-bold text-slate-800 dark:text-slate-200 truncate">
                          {channelFile ? channelFile.name : activeTemplate.file_1_label}
                        </p>
                        <p className="text-[10px] text-slate-400 truncate">
                          {channelFile
                            ? `${(channelFile.size / 1024).toFixed(1)} KB pronto para leitura`
                            : 'Clique para selecionar a planilha (.xlsx ou .csv)'}
                        </p>
                      </div>
                    </div>
                    <span className="rounded bg-slate-200/80 dark:bg-slate-800 px-2 py-0.5 text-[10px] font-bold text-slate-700 dark:text-slate-300 shrink-0">
                      {channelFile ? 'Trocar' : 'Abrir'}
                    </span>
                  </div>
                </div>

                {/* Slot 2 (se DUAL_FILE) */}
                {isDualFileMode && (
                  <div className="lg:col-span-5">
                    <div
                      onClick={() => trayFileInputRef.current?.click()}
                      className={`cursor-pointer rounded-lg border px-3 py-2 transition-all flex items-center justify-between gap-2 ${
                        trayFile
                          ? 'border-emerald-400 bg-emerald-50/50 dark:border-emerald-700 dark:bg-emerald-950/20'
                          : 'border-indigo-200 hover:border-violet-400 bg-indigo-50/20 dark:border-indigo-900/60 dark:bg-slate-950'
                      }`}
                    >
                      <input
                        ref={trayFileInputRef}
                        type="file"
                        accept=".xlsx,.xls,.csv"
                        onChange={(e) => validateAndSetFile(e.target.files?.[0], 'TRAY')}
                        className="hidden"
                      />
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="w-5 h-5 rounded bg-violet-600 text-white text-[10px] font-mono font-bold flex items-center justify-center shrink-0">
                          2
                        </span>
                        <Link2
                          className={`h-4 w-4 shrink-0 ${
                            trayFile ? 'text-emerald-600' : 'text-violet-500'
                          }`}
                        />
                        <div className="min-w-0">
                          <p className="text-[11px] font-bold text-slate-800 dark:text-slate-200 truncate">
                            {trayFile
                              ? trayFile.name
                              : activeTemplate.file_2_label || '2º Arquivo: Planilha Ponte (.xlsx ou .csv)'}
                          </p>
                          <p className="text-[10px] text-slate-400 truncate">
                            {trayFile
                              ? `${(trayFile.size / 1024).toFixed(1)} KB pronto para cruzamento`
                              : 'Clique para selecionar a 2ª planilha ponte'}
                          </p>
                        </div>
                      </div>
                      <span className="rounded bg-slate-200/80 dark:bg-slate-800 px-2 py-0.5 text-[10px] font-bold text-slate-700 dark:text-slate-300 shrink-0">
                        {trayFile ? 'Trocar' : 'Abrir'}
                      </span>
                    </div>
                  </div>
                )}

                {/* Botão Executar Conciliação */}
                <div className={isDualFileMode ? 'lg:col-span-2' : 'lg:col-span-3'}>
                  <button
                    type="button"
                    onClick={handleRunReconciliation}
                    disabled={reading || !channelFile || (isDualFileMode && !trayFile)}
                    className="w-full flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-3 py-2.5 text-[11px] font-bold text-white shadow-2xs transition cursor-pointer"
                  >
                    {reading ? (
                      <>
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        <span>{jobProgress ? `${jobProgress.percent}%...` : 'Lendo...'}</span>
                      </>
                    ) : (
                      <>
                        <Database className="h-3.5 w-3.5" />
                        <span>Conciliar no Horus</span>
                      </>
                    )}
                  </button>
                </div>
              </div>

              {/* TELEMETRIA EM TEMPO REAL DURANTE A LEITURA */}
              <AnimatePresence>
                {reading && jobProgress && (
                  <motion.div
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: 'auto' }}
                    exit={{ opacity: 0, height: 0 }}
                    className="rounded-xl border border-indigo-200 dark:border-indigo-900/60 bg-indigo-50/50 dark:bg-indigo-950/30 p-3 space-y-2 overflow-hidden"
                  >
                    <div className="flex items-center justify-between gap-3">
                      <div className="flex items-center gap-2">
                        <Loader2 className="h-4 w-4 text-indigo-600 animate-spin shrink-0" />
                        <div>
                          <span className="text-[10px] font-black uppercase tracking-wider text-indigo-600 block">
                            {jobProgress.phase}
                          </span>
                          <p className="text-xs font-bold text-slate-900 dark:text-white">
                            {jobProgress.message}
                          </p>
                        </div>
                      </div>
                      <span className="text-sm font-black font-mono text-indigo-600">
                        {jobProgress.percent}%
                      </span>
                    </div>
                    <div className="h-2 w-full rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                      <div
                        className="h-full bg-gradient-to-r from-indigo-600 to-emerald-500 transition-all duration-300"
                        style={{ width: `${Math.max(5, Math.min(100, jobProgress.percent))}%` }}
                      />
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          )}

          {/* BANNER DE BORDERÔ GERADO COM SUCESSO */}
          <AnimatePresence>
            {borderoSuccess && (
              <motion.div
                initial={{ opacity: 0, y: -8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -8 }}
                className="rounded-xl border border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/40 px-3.5 py-2.5 flex items-center justify-between"
              >
                <div className="flex items-center gap-2.5">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
                  <div className="text-xs">
                    <span className="font-extrabold text-emerald-950 dark:text-emerald-200">
                      Borderô #{borderoSuccess.number} gravado no Horus ERP!
                    </span>{' '}
                    <span className="text-emerald-800 dark:text-emerald-300">
                      {borderoSuccess.qtd} lançamento(s) • Total:{' '}
                      <b className="font-mono">R$ {formatBRL(borderoSuccess.total)}</b>
                    </span>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setBorderoSuccess(null)}
                  className="text-xs font-bold text-emerald-700 hover:underline cursor-pointer"
                >
                  Fechar
                </button>
              </motion.div>
            )}
          </AnimatePresence>

          {/* ESTADO INICIAL QUANDO NENHUMA PLANILHA FOI PROCESSADA */}
          {!summary && !reading && (
            <div className="bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-800 rounded-xl p-6 text-center space-y-2 shadow-2xs">
              <div className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-slate-100 dark:bg-slate-800 text-indigo-600 dark:text-indigo-400">
                <Sliders className="h-5 w-5" />
              </div>
              <h3 className="text-xs font-extrabold text-slate-900 dark:text-white uppercase tracking-wider">
                Mesa de Conciliação Dinâmica — {activeTemplate?.name || 'Selecione um Modelo'}
              </h3>
              <p className="text-[11px] text-slate-500 max-w-xl mx-auto">
                Envie acima a planilha para conciliar pelo campo{' '}
                <b>{activeTemplate?.horus_match_field || 'configurado'}</b> ou clique em{' '}
                <b>Configurar Modelo</b> na barra superior para ajustar colunas De/Para, Banco e Despesa Contas a Pagar.
              </p>
            </div>
          )}

          {/* INDICADORES E GRADE DATASHEET DE CONCILIAÇÃO */}
          {summary && (
            <div className="space-y-2.5">
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
                <div className="rounded-xl border border-slate-300 dark:border-slate-800 bg-white dark:bg-slate-900 px-3 py-2 shadow-2xs">
                  <span className="text-[10px] font-bold uppercase text-slate-500 block">
                    1. Lidos ({activeTemplate?.channel_label})
                  </span>
                  <p className="text-base font-black text-slate-900 dark:text-white font-mono mt-0.5">
                    {summary.total_planilha_qtd}
                    {summary.total_planilha_linhas &&
                      summary.total_planilha_linhas > summary.total_planilha_qtd && (
                        <span className="text-[10px] font-normal text-slate-400 ml-1">
                          ({summary.total_planilha_linhas} lin)
                        </span>
                      )}
                  </p>
                  <p className="text-[10px] font-mono text-slate-600 dark:text-slate-300">
                    Bruto: R$ {formatBRL(summary.total_planilha_valor)}
                  </p>
                  <p className="text-[10px] font-mono font-bold text-indigo-600 dark:text-indigo-400">
                    Líq: R$ {formatBRL(summary.total_planilha_liq ?? summary.total_planilha_valor)}
                  </p>
                </div>

                <div className="rounded-xl border border-violet-300 dark:border-violet-900/50 bg-violet-50/40 dark:bg-violet-950/20 px-3 py-2 shadow-2xs">
                  <span className="text-[10px] font-bold uppercase text-violet-700 dark:text-violet-300 block">
                    2. Chave ({summary.horus_match_field})
                  </span>
                  <p className="text-base font-black text-violet-700 dark:text-violet-300 font-mono mt-0.5">
                    {summary.tray_linked_qtd ?? summary.total_planilha_qtd}
                  </p>
                  <p className="text-[10px] text-violet-700 dark:text-violet-400">
                    {summary.is_dual_file
                      ? `Ponte: ${summary.tray_total_rows ?? 0} linhas`
                      : 'Vínculo Direto 1 Planilha'}
                  </p>
                </div>

                <div className="rounded-xl border border-emerald-300 dark:border-emerald-900/50 bg-emerald-50/40 dark:bg-emerald-950/20 px-3 py-2 shadow-2xs">
                  <span className="text-[10px] font-bold uppercase text-emerald-700 dark:text-emerald-300 block">
                    3. Em Aberto (AB)
                  </span>
                  <p className="text-base font-black text-emerald-700 dark:text-emerald-300 font-mono mt-0.5">
                    {summary.abertos_qtd ?? summary.ready_qtd}
                  </p>
                  <p className="text-[10px] font-mono font-bold text-emerald-700 dark:text-emerald-400">
                    Baixar: R${' '}
                    {formatBRL(
                      launchFeeAsExpense
                        ? summary.abertos_valor ?? summary.ready_valor
                        : summary.abertos_valor_liquido ??
                          summary.total_planilha_liq ??
                          summary.abertos_valor
                    )}
                  </p>
                  <p className="text-[10px] font-mono text-slate-500">
                    Bruto: R$ {formatBRL(summary.abertos_valor ?? summary.ready_valor)}
                  </p>
                </div>

                <div className="rounded-xl border border-amber-300 dark:border-amber-900/50 bg-amber-50/40 dark:bg-amber-950/20 px-3 py-2 shadow-2xs">
                  <span className="text-[10px] font-bold uppercase text-amber-700 dark:text-amber-300 block">
                    4. Divergência Bruto
                  </span>
                  <p className="text-base font-black text-amber-700 dark:text-amber-300 font-mono mt-0.5">
                    {summary.divergence_qtd}
                  </p>
                  <p className="text-[10px] font-mono text-amber-700 dark:text-amber-400">
                    Dif: R$ {formatBRL(summary.divergence_diff_total)}
                  </p>
                </div>

                <div className="rounded-xl border border-purple-300 dark:border-purple-900/50 bg-purple-50/40 dark:bg-purple-950/20 px-3 py-2 shadow-2xs">
                  <span className="text-[10px] font-bold uppercase text-purple-700 dark:text-purple-300 block">
                    5. Taxas / Tarifas
                  </span>
                  <p className="text-base font-black text-purple-700 dark:text-purple-300 font-mono mt-0.5">
                    -R$ {formatBRL(summary.total_taxa_vindi)}
                  </p>
                  <p className="text-[10px] text-purple-600 dark:text-purple-400">
                    {launchFeeAsExpense ? 'Lançar em Despesa CP' : 'Abatimento no Título'}
                  </p>
                </div>

                <div className="rounded-xl border border-rose-300 dark:border-rose-900/50 bg-rose-50/40 dark:bg-rose-950/20 px-3 py-2 shadow-2xs">
                  <span className="text-[10px] font-bold uppercase text-rose-700 dark:text-rose-300 block">
                    6. Não Localizados
                  </span>
                  <p className="text-base font-black text-rose-700 dark:text-rose-300 font-mono mt-0.5">
                    {summary.not_found_qtd}
                  </p>
                  <p className="text-[10px] font-mono text-rose-700 dark:text-rose-400">
                    R$ {formatBRL(summary.not_found_valor)}
                  </p>
                </div>
              </div>

              {/* Grade Datasheet de Conciliação */}
              <div className="rounded-xl border border-slate-300 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xs overflow-hidden flex flex-col">
                <div className="px-3 py-2 border-b border-slate-300 dark:border-slate-800 flex flex-col xl:flex-row xl:items-center justify-between gap-2 bg-slate-100/90 dark:bg-slate-950">
                  <div className="flex items-center gap-1 overflow-x-auto scrollbar-none">
                    {[
                      { id: 'all', label: `Todos (${unifiedRows.length})` },
                      {
                        id: 'abertos',
                        label: `Em Aberto AB (${summary.abertos_qtd ?? summary.ready_qtd})`,
                      },
                      ...(Number(summary.credito_maior_count || 0) > 0
                        ? [
                            {
                              id: 'credito_maior',
                              label: `Créd. Maior (${summary.credito_maior_count})`,
                            },
                          ]
                        : []),
                      { id: 'divergence', label: `Divergências (${itemsDivergence.length})` },
                      {
                        id: 'pagos',
                        label: `Já Baixados (${summary.pagos_qtd ?? itemsAlreadyPaid.length})`,
                      },
                      { id: 'not_found', label: `Não Localizados (${itemsNotFound.length})` },
                    ].map((t) => (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() => setActiveFilterTab(t.id as any)}
                        className={`rounded-lg px-2.5 py-1 text-[11px] font-bold transition-all whitespace-nowrap cursor-pointer border ${
                          activeFilterTab === t.id
                            ? 'bg-slate-900 border-slate-900 text-white dark:bg-indigo-600 dark:border-indigo-500 shadow-2xs'
                            : 'bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-800 hover:bg-slate-50'
                        }`}
                      >
                        {t.label}
                      </button>
                    ))}
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    <div className="relative flex-1 sm:w-56">
                      <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                      <input
                        type="text"
                        placeholder="Filtrar chave, NF, pedido, cliente..."
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 pl-8 pr-2.5 py-1 text-[11px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      />
                    </div>

                    <button
                      type="button"
                      onClick={() => toggleSelectAllOpen(true)}
                      className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-bold text-slate-700 dark:text-slate-300 hover:bg-slate-50 cursor-pointer"
                    >
                      Marcar AB
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleSelectAllOpen(false)}
                      className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-bold text-slate-600 dark:text-slate-400 hover:bg-slate-50 cursor-pointer"
                    >
                      Desmarcar
                    </button>

                    <button
                      type="button"
                      disabled={selectedReleases.length === 0}
                      onClick={() => setShowBorderoModal(true)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-40 px-3 py-1 text-[11px] font-extrabold text-white shadow-2xs transition-all cursor-pointer"
                    >
                      <DollarSign className="h-3.5 w-3.5" />
                      Gerar Borderô ({selectedReleases.length}) • R${' '}
                      {formatBRL(launchFeeAsExpense ? totalSelectedBrutoAmount : totalSelectedAmount)}
                    </button>
                  </div>
                </div>

                {/* Tabela Datasheet */}
                <div className="overflow-x-auto max-h-[540px] overflow-y-auto">
                  <table className="w-full text-left border-collapse select-none text-[11px]">
                    <thead className="sticky top-0 z-10 bg-slate-100 dark:bg-slate-800/95 border-b border-slate-300 dark:border-slate-700 text-[10px] font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
                      <tr className="divide-x divide-slate-200 dark:divide-slate-700">
                        <th className="py-2 px-2 text-center w-8">✓</th>
                        <th className="py-2 px-2 w-10 text-center">#</th>
                        <th className="py-2 px-2.5">Chave Planilha</th>
                        {isDualFileMode && <th className="py-2 px-2.5">Ponte</th>}
                        <th className="py-2 px-2.5">Ped. Horus</th>
                        <th className="py-2 px-2">Lanç.</th>
                        <th className="py-2 px-2">NF</th>
                        <th className="py-2 px-2.5">Cliente</th>
                        <th className="py-2 px-2.5 text-right">Bruto</th>
                        <th className="py-2 px-2.5 text-right">Taxa</th>
                        <th className="py-2 px-2.5 text-right">Líq. Repasse</th>
                        <th className="py-2 px-2.5 text-right">Valor Horus</th>
                        <th className="py-2 px-2 text-center">Situação</th>
                        <th className="py-2 px-2 text-center">Borderô</th>
                        <th className="py-2 px-2.5">Diagnóstico</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                      {filteredRows.map((row, idx) => {
                        const isSelectable =
                          row._category === 'ready' || row._category === 'divergence';
                        const isPaid = row.situacao_horus === 'PAGO';
                        return (
                          <tr
                            key={`${row._category}-${row.linha}-${row.nro_lancamento || idx}`}
                            onClick={() => setActiveRowIndex(idx)}
                            className={`divide-x divide-slate-200/60 dark:divide-slate-800/60 transition-colors cursor-pointer ${
                              idx === activeRowIndex
                                ? 'bg-indigo-100/80 dark:bg-indigo-950/60 ring-1 ring-inset ring-indigo-500'
                                : row.selected
                                ? 'bg-emerald-50/40 dark:bg-emerald-950/20 hover:bg-indigo-50/50 dark:hover:bg-slate-800/50'
                                : idx % 2 === 1
                                ? 'bg-slate-50/60 dark:bg-slate-900/40 hover:bg-indigo-50/40 dark:hover:bg-slate-800/40'
                                : 'hover:bg-indigo-50/40 dark:hover:bg-slate-800/40'
                            }`}
                          >
                            <td
                              className="py-1.5 px-2 text-center"
                              onClick={(e) => {
                                e.stopPropagation();
                                if (isSelectable) {
                                  toggleItemSelection(row.nro_lancamento, row._category);
                                }
                              }}
                            >
                              {isSelectable ? (
                                <button
                                  type="button"
                                  className="text-indigo-600 dark:text-indigo-400 cursor-pointer"
                                >
                                  {row.selected ? (
                                    <CheckSquare className="h-3.5 w-3.5" />
                                  ) : (
                                    <Square className="h-3.5 w-3.5 text-slate-400" />
                                  )}
                                </button>
                              ) : (
                                <span className="text-slate-300 dark:text-slate-700">—</span>
                              )}
                            </td>
                            <td className="py-1.5 px-2 text-center font-mono text-[10px] text-slate-400">
                              {row.linha}
                            </td>
                            <td className="py-1.5 px-2.5 font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">
                              {row.pedido_canal || row.pedido_web}
                            </td>
                            {isDualFileMode && (
                              <td className="py-1.5 px-2.5 font-mono text-violet-700 dark:text-violet-300 whitespace-nowrap">
                                {row.pedido_tray && row.pedido_tray !== '-'
                                  ? `#${row.pedido_tray}`
                                  : '—'}
                              </td>
                            )}
                            <td className="py-1.5 px-2.5 font-mono font-bold text-indigo-600 dark:text-indigo-400 whitespace-nowrap">
                              {row.cod_ped_venda ? `#${row.cod_ped_venda}` : '—'}
                            </td>
                            <td className="py-1.5 px-2 font-mono text-slate-600 dark:text-slate-300 whitespace-nowrap">
                              {row.nro_lancamento ? `#${row.nro_lancamento}` : '—'}
                              {(row.unificadas_qtd || 1) > 1 && (
                                <span className="ml-1 rounded bg-violet-100 text-violet-800 px-1 py-0.2 text-[9px] font-extrabold">
                                  {row.unificadas_qtd}x UNIF.
                                </span>
                              )}
                            </td>
                            <td className="py-1.5 px-2 font-mono text-slate-600 dark:text-slate-300 whitespace-nowrap">
                              {row.nro_nota_fiscal || '—'}
                            </td>
                            <td className="py-1.5 px-2.5 truncate max-w-[180px] text-slate-800 dark:text-slate-200">
                              {row.cliente_nome}
                            </td>
                            <td className="py-1.5 px-2.5 text-right font-mono font-semibold whitespace-nowrap">
                              R$ {formatBRL(row.valor_vindi)}
                            </td>
                            <td className="py-1.5 px-2.5 text-right font-mono text-purple-600 whitespace-nowrap">
                              {(row.taxa || 0) > 0 ? `-R$ ${formatBRL(row.taxa)}` : '—'}
                            </td>
                            <td className="py-1.5 px-2.5 text-right font-mono font-bold text-indigo-700 dark:text-indigo-300 whitespace-nowrap">
                              R$ {formatBRL(row.valor_liquido ?? row.valor_vindi)}
                            </td>
                            <td className="py-1.5 px-2.5 text-right font-mono font-bold whitespace-nowrap">
                              {row.valor_horus !== undefined ? `R$ ${formatBRL(row.valor_horus)}` : '—'}
                            </td>
                            <td className="py-1.5 px-2 text-center whitespace-nowrap">
                              {row._category === 'not_found' ? (
                                <span className="rounded bg-rose-100 text-rose-800 px-1.5 py-0.5 text-[10px] font-extrabold">
                                  NÃO LOC.
                                </span>
                              ) : isPaid ? (
                                <span className="rounded bg-sky-100 text-sky-800 px-1.5 py-0.5 text-[10px] font-extrabold">
                                  PAGO
                                </span>
                              ) : (
                                <span className="rounded bg-emerald-100 text-emerald-800 px-1.5 py-0.5 text-[10px] font-extrabold">
                                  ABERTO
                                </span>
                              )}
                            </td>
                            <td className="py-1.5 px-2 text-center font-mono whitespace-nowrap">
                              {row.cod_bordero ? `#${row.cod_bordero}` : '—'}
                            </td>
                            <td className="py-1.5 px-2.5 text-[11px] text-slate-500 max-w-[260px] truncate">
                              {row.motivo}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {/* Barra Inferior de Navegação Estilo Access */}
                <div className="px-3.5 py-2 bg-slate-100 dark:bg-slate-950 border-t border-slate-300 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => setActiveRowIndex(0)}
                      disabled={filteredRows.length === 0 || activeRowIndex <= 0}
                      className="p-1 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 disabled:opacity-40 cursor-pointer"
                    >
                      <ChevronsLeft className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setActiveRowIndex((p) => Math.max(0, p - 1))}
                      disabled={filteredRows.length === 0 || activeRowIndex <= 0}
                      className="p-1 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 disabled:opacity-40 cursor-pointer"
                    >
                      <ChevronLeft className="h-3.5 w-3.5" />
                    </button>
                    <span className="px-3 py-0.5 rounded bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 font-mono font-bold text-[11px] text-slate-800 dark:text-slate-200">
                      Registro {filteredRows.length > 0 ? activeRowIndex + 1 : 0} de {filteredRows.length}
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setActiveRowIndex((p) => Math.min(filteredRows.length - 1, p + 1))
                      }
                      disabled={filteredRows.length === 0 || activeRowIndex >= filteredRows.length - 1}
                      className="p-1 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 disabled:opacity-40 cursor-pointer"
                    >
                      <ChevronRight className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setActiveRowIndex(Math.max(0, filteredRows.length - 1))}
                      disabled={filteredRows.length === 0 || activeRowIndex >= filteredRows.length - 1}
                      className="p-1 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 disabled:opacity-40 cursor-pointer"
                    >
                      <ChevronsRight className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  <div className="font-mono text-xs font-bold text-emerald-700 dark:text-emerald-400">
                    Selecionados p/ Baixa: {selectedReleases.length} título(s) • Total: R${' '}
                    {formatBRL(launchFeeAsExpense ? totalSelectedBrutoAmount : totalSelectedAmount)}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* ABA 3: CONSTRUTOR / EDITOR DE MODELO DINÂMICO ("DE -> PARA" + BANCO)  */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {(activeMainTab === 'BUILDER' || showBuilderModal) && (
        <div className="rounded-xl border border-slate-300 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xs overflow-hidden flex flex-col">
          {/* Header Compacto Estilo Datasheet Compras */}
          <div className="bg-slate-100/90 dark:bg-slate-950 border-b border-slate-300 dark:border-slate-800 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setShowBuilderModal(false);
                  setActiveMainTab('DESK');
                }}
                className="px-2.5 py-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 font-bold text-[11px] text-slate-700 dark:text-slate-300 hover:bg-slate-50 cursor-pointer"
              >
                ← Voltar à Mesa
              </button>
              <Sliders className="h-4 w-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
              <div>
                <h3 className="text-xs font-extrabold text-slate-900 dark:text-white uppercase tracking-wider">
                  {editingTemplateId
                    ? `Configurar Modelo de Conciliação: ${builderForm.name}`
                    : 'Novo Modelo Dinâmico de Conciliação Horus ERP'}
                </h3>
                <p className="text-[10px] text-slate-500">
                  Defina o campo de vínculo no Horus (NF, Pedido, Lançamento), o De/Para de colunas da planilha e os códigos bancários/despesas do Borderô
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              {templates.map((tpl) => {
                const isSelected = tpl.id === editingTemplateId;
                return (
                  <button
                    key={tpl.id}
                    type="button"
                    onClick={() => {
                      handleSelectTemplate(tpl.id);
                      openBuilderModal(tpl);
                    }}
                    className={`px-2 py-1 rounded-lg text-[10px] font-bold border transition cursor-pointer ${
                      isSelected
                        ? 'bg-slate-900 text-white border-slate-900 dark:bg-indigo-600 dark:border-indigo-500'
                        : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:bg-slate-50'
                    }`}
                  >
                    {tpl.short_name}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Body em 2 Colunas */}
          <div className="p-4 grid grid-cols-1 lg:grid-cols-12 gap-4">
                {/* COLUNA ESQUERDA (7 cols): Identificação, Relacionamento Horus e De/Para da Planilha */}
                <div className="lg:col-span-7 space-y-4">
                  {/* Bloco 1: Nome, Modo de Arquivos e Chave de Relacionamento Horus */}
                  <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-3.5 space-y-3 bg-slate-50/40 dark:bg-slate-800/30">
                    <p className="text-xs font-extrabold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
                      1. Identificação &amp; Chave de Vínculo no Horus ERP
                    </p>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div>
                        <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">
                          Nome do Modelo *
                        </label>
                        <input
                          type="text"
                          value={builderForm.name}
                          onChange={(e) =>
                            setBuilderForm((p) => ({
                              ...p,
                              name: e.target.value,
                              short_name: p.short_name || e.target.value.slice(0, 28),
                            }))
                          }
                          placeholder="Ex: Mercado Livre por Nota Fiscal"
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-1.5 text-xs font-bold"
                        />
                      </div>
                      <div>
                        <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">
                          Nome Curto (Aba)
                        </label>
                        <input
                          type="text"
                          value={builderForm.short_name}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, short_name: e.target.value }))
                          }
                          placeholder="Ex: ML por NF"
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-1.5 text-xs font-bold"
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div>
                        <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">
                          Campo de Vínculo no Horus ERP *
                        </label>
                        <select
                          value={builderForm.horus_match_field}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, horus_match_field: e.target.value }))
                          }
                          className="w-full rounded-lg border border-indigo-300 dark:border-indigo-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-bold text-indigo-900 dark:text-indigo-200"
                        >
                          <option value="NRO_NOTA_FISCAL">
                            Nº da Nota Fiscal (NRO_NOTA_FISCAL)
                          </option>
                          <option value="COD_PED_VENDA">
                            Código do Pedido Horus (COD_PED_VENDA)
                          </option>
                          <option value="NRO_LANCTO_CRECEBER">
                            Nº Direto do Lançamento (NRO_LANCTO_CRECEBER)
                          </option>
                          <option value="COD_PEDIDO_ORIGEM">
                            Código Pedido Web / Origem (COD_PEDIDO_ORIGEM)
                          </option>
                          <option value="AUTO">
                            Automático Multi-Chave (NF / Pedido / Lançamento)
                          </option>
                        </select>
                      </div>
                      <div>
                        <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">
                          Quantidade de Planilhas
                        </label>
                        <select
                          value={builderForm.mode}
                          onChange={(e) =>
                            setBuilderForm((p) => ({
                              ...p,
                              mode: e.target.value as 'SINGLE_FILE' | 'DUAL_FILE',
                            }))
                          }
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-bold"
                        >
                          <option value="SINGLE_FILE">
                            1 Planilha (Vínculo Direto com Horus)
                          </option>
                          <option value="DUAL_FILE">
                            2 Planilhas (Extrato do Canal + Planilha Ponte ex: Tray)
                          </option>
                        </select>
                      </div>
                    </div>
                  </div>

                  {/* Bloco 2: Leitor de Planilha de Amostra + Mapeamento De/Para */}
                  <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-3.5 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="text-xs font-extrabold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
                          2. Mapeamento De/Para das Colunas da Planilha
                        </p>
                        <p className="text-[11px] text-slate-500">
                          Envie uma planilha de exemplo para ler os nomes das colunas automaticamente ou digite abaixo.
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => sampleFileInputRef.current?.click()}
                        disabled={inspectingSample}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-50 dark:bg-indigo-950/60 hover:bg-indigo-100 border border-indigo-200 dark:border-indigo-800 px-3 py-1.5 text-xs font-bold text-indigo-700 dark:text-indigo-300 cursor-pointer"
                      >
                        {inspectingSample ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Upload className="h-3.5 w-3.5" />
                        )}
                        Ler Colunas de Planilha Exemplo
                      </button>
                      <input
                        ref={sampleFileInputRef}
                        type="file"
                        accept=".xlsx,.xls,.csv"
                        onChange={(e) => handleInspectSampleSpreadsheet(e.target.files?.[0])}
                        className="hidden"
                      />
                    </div>

                    {detectedHeaders.length > 0 && (
                      <div className="rounded-lg bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-800/60 p-2.5 text-[11px]">
                        <span className="font-bold text-emerald-800 dark:text-emerald-300">
                          Colunas encontradas na planilha ({detectedHeaders.length}):
                        </span>{' '}
                        <span className="font-mono text-slate-600 dark:text-slate-300">
                          {detectedHeaders.join(' | ')}
                        </span>
                      </div>
                    )}

                    <datalist id="dynamic-sheet-headers">
                      {detectedHeaders.map((h) => (
                        <option key={h} value={h} />
                      ))}
                    </datalist>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div>
                        <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">
                          Coluna da Chave (NF / Pedido / Lançamento) *
                        </label>
                        <input
                          type="text"
                          list="dynamic-sheet-headers"
                          value={builderForm.key_col}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, key_col: e.target.value }))
                          }
                          placeholder="Ex: Nota Fiscal, Pedido, Lancamento"
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-mono font-bold"
                        />
                      </div>
                      <div>
                        <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">
                          Regra de Limpeza da Chave
                        </label>
                        <select
                          value={builderForm.key_extract_rule}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, key_extract_rule: e.target.value }))
                          }
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-bold"
                        >
                          <option value="AUTO">Inteligente (Automático)</option>
                          <option value="DIGITS_ONLY">Apenas Números (Ex: NF / Lançamento)</option>
                          <option value="AFTER_HASH">Extrair Código após # (Ex: #48465)</option>
                          <option value="BEFORE_PIPE">Antes do Pipe | (Ex: TikTok concatenado na Tray)</option>
                          <option value="AFTER_PIPE">Depois do Pipe |</option>
                          <option value="EXACT">Texto Exato</option>
                        </select>
                      </div>

                      <div>
                        <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">
                          {builderForm.use_horus_value
                            ? 'Coluna de Valor Líquido / Repasse (Opcional — Usando Valor do Horus)'
                            : 'Coluna de Valor Líquido / Repasse *'}
                        </label>
                        <input
                          type="text"
                          list="dynamic-sheet-headers"
                          value={builderForm.valor_liquido_col}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, valor_liquido_col: e.target.value }))
                          }
                          placeholder={
                            builderForm.use_horus_value
                              ? 'Opcional (usando valor do lançamento no Horus)'
                              : 'Ex: Valor Liquido, Valor, Repasse'
                          }
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-mono font-bold"
                        />
                      </div>

                      <div>
                        <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">
                          Coluna de Data do Pagamento
                        </label>
                        <input
                          type="text"
                          list="dynamic-sheet-headers"
                          value={builderForm.data_pagamento_col}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, data_pagamento_col: e.target.value }))
                          }
                          placeholder="Ex: Data Pagamento, Data"
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-mono"
                        />
                      </div>

                      <div>
                        <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">
                          Coluna de Valor Bruto (Opcional)
                        </label>
                        <input
                          type="text"
                          list="dynamic-sheet-headers"
                          value={builderForm.valor_bruto_col}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, valor_bruto_col: e.target.value }))
                          }
                          placeholder="Vazio = usa Valor do Horus ou Ponte"
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-mono"
                        />
                      </div>

                      <div>
                        <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">
                          Coluna de Taxa / Comissão (Opcional)
                        </label>
                        <input
                          type="text"
                          list="dynamic-sheet-headers"
                          value={builderForm.taxa_col}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, taxa_col: e.target.value }))
                          }
                          placeholder="Vazio = calcula Bruto - Líquido"
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-mono"
                        />
                      </div>
                    </div>
                  </div>
                </div>

                {/* COLUNA DIREITA (5 cols): Parâmetros Bancários do Borderô e Regras de Baixa */}
                <div className="lg:col-span-5 space-y-4">
                  <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-3.5 space-y-3 bg-slate-50/40 dark:bg-slate-800/30">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs font-extrabold uppercase tracking-wider text-emerald-700 dark:text-emerald-400">
                        3. Conta Bancária &amp; Parâmetros do Borderô Horus
                      </p>
                      <button
                        type="button"
                        onClick={() => fetchHorusOptions(fornecedorSearchQuery || undefined)}
                        disabled={loadingHorusOptions}
                        className="inline-flex items-center gap-1 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 px-2 py-1 text-[10px] font-bold text-indigo-600 cursor-pointer"
                      >
                        <RefreshCw className={`h-3 w-3 ${loadingHorusOptions ? 'animate-spin' : ''}`} />
                        {loadingHorusOptions ? 'Consultando...' : 'Atualizar do Horus'}
                      </button>
                    </div>

                    {/* Seletores em Tempo Real do Horus */}
                    {horusOptions && (horusOptions.bank_accounts?.length ?? 0) > 0 && (
                      <div className="space-y-2 pb-1">
                        <div>
                          <label className="text-[10px] font-bold text-indigo-700 dark:text-indigo-300 block mb-0.5">
                            Selecionar Conta Bancária do Horus (Tempo Real):
                          </label>
                          <select
                            value={`${builderForm.banco}|${builderForm.agencia}|${builderForm.conta}`}
                            onChange={(e) => {
                              const val = e.target.value;
                              if (!val) return;
                              const [b, ag, cc] = val.split('|');
                              setBuilderForm((p) => ({
                                ...p,
                                banco: b || p.banco,
                                agencia: ag || p.agencia,
                                conta: cc || p.conta,
                              }));
                            }}
                            className="w-full rounded-lg border border-indigo-300 dark:border-indigo-700 bg-white dark:bg-slate-900 px-2 py-1.5 text-[11px] font-bold"
                          >
                            <option value="">-- Escolha uma Conta Corrente no Horus --</option>
                            {(horusOptions.bank_accounts || []).map((acc: any, idx: number) => (
                              <option
                                key={`${acc.cod_banco}-${acc.cod_agencia}-${acc.cod_contac}-${idx}`}
                                value={`${acc.cod_banco}|${acc.cod_agencia}|${acc.cod_contac}`}
                              >
                                Banco {acc.cod_banco} ({acc.nom_banco || acc.nome_banco}) • Ag {acc.cod_agencia} • CC{' '}
                                {acc.cod_contac} ({acc.nro_contac || acc.num_cc}{acc.dig_contac ? `-${acc.dig_contac}` : ''})
                              </option>
                            ))}
                          </select>
                        </div>

                        <div>
                          <label className="text-[10px] font-bold text-indigo-700 dark:text-indigo-300 block mb-0.5">
                            Selecionar Forma de Pagto do Horus (Tempo Real):
                          </label>
                          <select
                            value={builderForm.forma_pagto}
                            onChange={(e) => {
                              const val = e.target.value;
                              if (!val) return;
                              setBuilderForm((p) => ({
                                ...p,
                                forma_pagto: val,
                                cp_cod_forma: p.cp_cod_forma || val,
                              }));
                            }}
                            className="w-full rounded-lg border border-indigo-300 dark:border-indigo-700 bg-white dark:bg-slate-900 px-2 py-1.5 text-[11px] font-bold"
                          >
                            <option value="">-- Escolha uma Forma de Pagto (FORMA_PAGTO) --</option>
                            {(horusOptions.payment_forms || []).map((fp: any) => (
                              <option key={fp.cod_forma} value={String(fp.cod_forma)}>
                                {fp.cod_forma} - {fp.desc_forma || fp.nom_forma}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>
                    )}

                    <div className="grid grid-cols-2 gap-2.5">
                      <div>
                        <label className="text-[10px] font-bold text-slate-600 dark:text-slate-400 block mb-1">
                          Forma Pagto (COD_FORMA) *
                        </label>
                        <input
                          type="text"
                          value={builderForm.forma_pagto}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, forma_pagto: e.target.value }))
                          }
                          placeholder="Ex: 114"
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-mono font-bold"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] font-bold text-slate-600 dark:text-slate-400 block mb-1">
                          Banco (COD_BANCO) *
                        </label>
                        <input
                          type="text"
                          value={builderForm.banco}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, banco: e.target.value }))
                          }
                          placeholder="Ex: 2"
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-mono font-bold"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] font-bold text-slate-600 dark:text-slate-400 block mb-1">
                          Agência (COD_AGENCIA) *
                        </label>
                        <input
                          type="text"
                          value={builderForm.agencia}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, agencia: e.target.value }))
                          }
                          placeholder="Ex: 7"
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-mono font-bold"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] font-bold text-slate-600 dark:text-slate-400 block mb-1">
                          Conta (COD_CONTAC) *
                        </label>
                        <input
                          type="text"
                          value={builderForm.conta}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, conta: e.target.value }))
                          }
                          placeholder="Ex: 1"
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-mono font-bold"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] font-bold text-slate-600 dark:text-slate-400 block mb-1">
                          Carteira (NRO_CARTEIRA)
                        </label>
                        <input
                          type="text"
                          value={builderForm.carteira}
                          onChange={(e) =>
                            setBuilderForm((p) => ({ ...p, carteira: e.target.value }))
                          }
                          placeholder="Ex: 109"
                          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-mono font-bold"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] font-bold text-amber-800 dark:text-amber-300 block mb-1">
                          COD_FORMA Crédito Maior
                        </label>
                        <input
                          type="text"
                          value={builderForm.forma_pagto_credito_maior}
                          onChange={(e) =>
                            setBuilderForm((p) => ({
                              ...p,
                              forma_pagto_credito_maior: e.target.value,
                            }))
                          }
                          placeholder="Ex: 135"
                          className="w-full rounded-lg border border-amber-300 dark:border-amber-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-mono font-bold"
                        />
                      </div>
                    </div>

                    <div className="pt-2 border-t border-slate-200 dark:border-slate-700 space-y-2">
                      <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block">
                        Regra Padrão de Data de Baixa no Borderô
                      </label>
                      <select
                        value={builderForm.payment_date_mode}
                        onChange={(e) =>
                          setBuilderForm((p) => ({ ...p, payment_date_mode: e.target.value }))
                        }
                        className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-bold"
                      >
                        <option value="CHANNEL_DATE">
                          1. Usar Data de Pagamento da Planilha (Baixar PG)
                        </option>
                        <option value="SPECIFIC_DATE">
                          2. Usar uma Data Específica (Baixar PG)
                        </option>
                        <option value="BORDERO_OPEN">
                          3. Apenas Criar Borderô em Aberto (Sem Pagar - AP)
                        </option>
                      </select>

                      <div className="pt-1.5 space-y-2">
                        <label
                          onClick={() =>
                            setBuilderForm((p) => ({
                              ...p,
                              unify_installments: !p.unify_installments,
                            }))
                          }
                          className={`flex items-start justify-between gap-3 rounded-lg border p-2.5 transition-all cursor-pointer ${
                            builderForm.unify_installments
                              ? 'border-indigo-200 dark:border-indigo-800/70 bg-indigo-50/40 dark:bg-indigo-950/20'
                              : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900'
                          }`}
                        >
                          <div className="space-y-0.5">
                            <span className="text-xs font-bold text-slate-800 dark:text-slate-200 block">
                              Unificar Parcelas + Gravar Taxa (Abatimento)
                            </span>
                            <span className="text-[10.5px] leading-snug text-slate-500 dark:text-slate-400 block">
                              Consolida múltiplas parcelas em aberto da mesma nota/pedido no 1º lançamento e grava eventual taxa retida no campo de abatimento do Horus.
                            </span>
                          </div>
                          <input
                            type="checkbox"
                            checked={builderForm.unify_installments}
                            onChange={(e) =>
                              setBuilderForm((p) => ({ ...p, unify_installments: e.target.checked }))
                            }
                            onClick={(e) => e.stopPropagation()}
                            className="h-4 w-4 mt-0.5 rounded text-indigo-600 shrink-0 cursor-pointer"
                          />
                        </label>

                        <label
                          onClick={() =>
                            setBuilderForm((p) => ({
                              ...p,
                              split_excess_launch: !p.split_excess_launch,
                            }))
                          }
                          className={`flex items-start justify-between gap-3 rounded-lg border p-2.5 transition-all cursor-pointer ${
                            builderForm.split_excess_launch
                              ? 'border-indigo-200 dark:border-indigo-800/70 bg-indigo-50/40 dark:bg-indigo-950/20'
                              : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900'
                          }`}
                        >
                          <div className="space-y-0.5">
                            <span className="text-xs font-bold text-slate-800 dark:text-slate-200 block">
                              Separar Crédito Maior em Novo Lançamento
                            </span>
                            <span className="text-[10.5px] leading-snug text-slate-500 dark:text-slate-400 block">
                              Quando o valor pago na planilha for menor que o título no Horus, baixa o valor pago e cria automaticamente um novo lançamento em aberto (AB) com a diferença na Forma de Crédito Maior.
                            </span>
                          </div>
                          <input
                            type="checkbox"
                            checked={builderForm.split_excess_launch}
                            onChange={(e) =>
                              setBuilderForm((p) => ({
                                ...p,
                                split_excess_launch: e.target.checked,
                              }))
                            }
                            onClick={(e) => e.stopPropagation()}
                            className="h-4 w-4 mt-0.5 rounded text-indigo-600 shrink-0 cursor-pointer"
                          />
                        </label>

                        <label
                          onClick={() =>
                            setBuilderForm((p) => ({
                              ...p,
                              use_horus_value: !p.use_horus_value,
                            }))
                          }
                          className={`flex items-start justify-between gap-3 rounded-lg border p-2.5 transition-all cursor-pointer ${
                            builderForm.use_horus_value
                              ? 'border-emerald-300 dark:border-emerald-700 bg-emerald-50/60 dark:bg-emerald-950/30 ring-1 ring-emerald-400/50'
                              : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900'
                          }`}
                        >
                          <div className="space-y-0.5">
                            <span className="text-xs font-bold text-emerald-900 dark:text-emerald-300 block">
                              Considerar Valor do Lançamento Pago do Horus
                            </span>
                            <span className="text-[10.5px] leading-snug text-slate-600 dark:text-slate-400 block">
                              Mesmo que na planilha apareça outro valor — ou até mesmo não tenha coluna de valor na planilha —, o valor considerado para conciliação e baixa será exatamente o valor registrado no lançamento do Horus ERP.
                            </span>
                          </div>
                          <input
                            type="checkbox"
                            checked={builderForm.use_horus_value}
                            onChange={(e) =>
                              setBuilderForm((p) => ({
                                ...p,
                                use_horus_value: e.target.checked,
                              }))
                            }
                            onClick={(e) => e.stopPropagation()}
                            className="h-4 w-4 mt-0.5 rounded text-emerald-600 shrink-0 cursor-pointer"
                          />
                        </label>

                        {/* 4ª Opção: Baixar Valor Total (Bruto) no Recebimento + Lançar Taxa como Despesa no Contas a Pagar */}
                        <div className="rounded-lg border border-indigo-200 dark:border-indigo-800/70 bg-indigo-50/40 dark:bg-indigo-950/20 p-2.5 space-y-2">
                          <label
                            onClick={() =>
                              setBuilderForm((p) => ({
                                ...p,
                                launch_fee_as_expense: !p.launch_fee_as_expense,
                              }))
                            }
                            className="flex items-start justify-between gap-3 cursor-pointer"
                          >
                            <div className="space-y-0.5">
                              <span className="text-xs font-bold text-indigo-900 dark:text-indigo-200 block">
                                4ª Opção: Baixar Valor Total (Bruto) + Lançar Taxa no Contas a Pagar
                              </span>
                              <span className="text-[10.5px] leading-snug text-slate-600 dark:text-slate-400 block">
                                Baixa o valor bruto real da venda no Contas a Receber (fiel à planilha) e lança o valor da taxa como Despesa no Contas a Pagar (<code>LANCTOS_CPAGAR_GERAL</code>).
                              </span>
                            </div>
                            <input
                              type="checkbox"
                              checked={builderForm.launch_fee_as_expense}
                              onChange={(e) =>
                                setBuilderForm((p) => ({
                                  ...p,
                                  launch_fee_as_expense: e.target.checked,
                                }))
                              }
                              onClick={(e) => e.stopPropagation()}
                              className="h-4 w-4 mt-0.5 rounded text-indigo-600 shrink-0 cursor-pointer"
                            />
                          </label>

                          {builderForm.launch_fee_as_expense && (
                            <div className="pt-2 border-t border-indigo-200/70 dark:border-indigo-800/50 space-y-2 text-[11px]">
                              <div className="grid grid-cols-2 gap-1.5">
                                <button
                                  type="button"
                                  onClick={() =>
                                    setBuilderForm((p) => ({
                                      ...p,
                                      cp_fee_posting_mode: 'UNIFIED',
                                    }))
                                  }
                                  className={`rounded-lg border px-2 py-1.5 text-[10px] font-extrabold cursor-pointer ${
                                    builderForm.cp_fee_posting_mode === 'UNIFIED'
                                      ? 'border-indigo-600 bg-indigo-600 text-white'
                                      : 'border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600'
                                  }`}
                                >
                                  1. Despesa Única Unificada
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setBuilderForm((p) => ({
                                      ...p,
                                      cp_fee_posting_mode: 'INDIVIDUAL',
                                    }))
                                  }
                                  className={`rounded-lg border px-2 py-1.5 text-[10px] font-extrabold cursor-pointer ${
                                    builderForm.cp_fee_posting_mode === 'INDIVIDUAL'
                                      ? 'border-indigo-600 bg-indigo-600 text-white'
                                      : 'border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600'
                                  }`}
                                >
                                  2. Despesa Uma a Uma (1/Pedido)
                                </button>
                              </div>

                              {horusOptions?.recent_tariff_presets &&
                                horusOptions.recent_tariff_presets.length > 0 && (
                                  <div className="space-y-1">
                                    <span className="text-[10px] font-bold text-indigo-800 dark:text-indigo-300 block">
                                      Preenchimento Rápido (Despesas recentes no Horus):
                                    </span>
                                    <div className="flex flex-wrap gap-1">
                                      {horusOptions.recent_tariff_presets.map((pr, idx) => (
                                        <button
                                          key={idx}
                                          type="button"
                                          onClick={() => {
                                            setBuilderForm((p) => ({
                                              ...p,
                                              cp_cod_grp_fornecedor: String(pr.cod_grp_fornecedor),
                                              cp_cod_fornecedor: String(pr.cod_fornecedor),
                                              cp_nom_fornecedor: pr.nom_fornecedor || '',
                                              cp_cod_departamento: String(pr.cod_departamento),
                                              cp_cod_centro_custo: String(pr.cod_centro_custo),
                                              cp_cod_grup_desp: String(pr.cod_grup_desp),
                                              cp_cod_despesa: String(pr.cod_despesa),
                                              cp_cod_forma: String(pr.cod_forma || p.forma_pagto),
                                            }));
                                            setFornecedorSearchQuery(pr.nom_fornecedor || '');
                                          }}
                                          className="rounded-md border border-indigo-300 dark:border-indigo-700 bg-white dark:bg-slate-900 px-2 py-0.5 text-[10px] font-bold text-slate-700 dark:text-slate-200 cursor-pointer"
                                        >
                                          ⚡ {pr.nom_fornecedor} • Desp {pr.cod_despesa}
                                        </button>
                                      ))}
                                    </div>
                                  </div>
                                )}

                              {/* Busca Fornecedor */}
                              <div className="space-y-1">
                                <label className="text-[10px] font-bold text-slate-700 dark:text-slate-300 block">
                                  Fornecedor no Horus (FORNECEDORES_GERAL) *
                                </label>
                                <div className="flex gap-1">
                                  <input
                                    type="text"
                                    value={fornecedorSearchQuery}
                                    onChange={(e) => setFornecedorSearchQuery(e.target.value)}
                                    onKeyDown={(e) => {
                                      if (e.key === 'Enter') {
                                        e.preventDefault();
                                        fetchHorusOptions(fornecedorSearchQuery);
                                      }
                                    }}
                                    placeholder="Buscar fornecedor ex: SHOPEE, VINDI..."
                                    className="flex-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px]"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => fetchHorusOptions(fornecedorSearchQuery)}
                                    className="rounded-lg bg-indigo-600 text-white px-2.5 py-1 text-[10px] font-bold cursor-pointer"
                                  >
                                    Buscar
                                  </button>
                                </div>
                                {horusOptions && (horusOptions.fornecedores?.length ?? 0) > 0 && (
                                  <select
                                    value={
                                      builderForm.cp_cod_grp_fornecedor &&
                                      builderForm.cp_cod_fornecedor
                                        ? `${builderForm.cp_cod_grp_fornecedor}|${builderForm.cp_cod_fornecedor}`
                                        : ''
                                    }
                                    onChange={(e) => {
                                      const val = e.target.value;
                                      if (!val) return;
                                      const [grp, cod] = val.split('|');
                                      const found = (horusOptions.fornecedores || []).find(
                                        (f) =>
                                          String(f.cod_grp_fornecedor) === grp &&
                                          String(f.cod_fornecedor) === cod
                                      );
                                      setBuilderForm((p) => ({
                                        ...p,
                                        cp_cod_grp_fornecedor: grp,
                                        cp_cod_fornecedor: cod,
                                        cp_nom_fornecedor:
                                          found?.nom_fornecedor || p.cp_nom_fornecedor,
                                      }));
                                    }}
                                    className="w-full rounded-lg border border-indigo-300 dark:border-indigo-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-bold"
                                  >
                                    <option value="">-- Selecione o Fornecedor --</option>
                                    {(horusOptions.fornecedores || []).map((f) => (
                                      <option
                                        key={`${f.cod_grp_fornecedor}-${f.cod_fornecedor}`}
                                        value={`${f.cod_grp_fornecedor}|${f.cod_fornecedor}`}
                                      >
                                        [Grp {f.cod_grp_fornecedor} / Cód {f.cod_fornecedor}]{' '}
                                        {f.nom_fornecedor}
                                      </option>
                                    ))}
                                  </select>
                                )}
                                <div className="grid grid-cols-2 gap-1.5">
                                  <input
                                    type="text"
                                    value={builderForm.cp_cod_grp_fornecedor}
                                    onChange={(e) =>
                                      setBuilderForm((p) => ({
                                        ...p,
                                        cp_cod_grp_fornecedor: e.target.value,
                                      }))
                                    }
                                    placeholder="Grupo Forn. (Ex: 1)"
                                    className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-mono"
                                  />
                                  <input
                                    type="text"
                                    value={builderForm.cp_cod_fornecedor}
                                    onChange={(e) =>
                                      setBuilderForm((p) => ({
                                        ...p,
                                        cp_cod_fornecedor: e.target.value,
                                      }))
                                    }
                                    placeholder="Cód. Forn. (Ex: 230)"
                                    className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-mono"
                                  />
                                </div>
                              </div>

                              {/* Departamento e Centro de Custo */}
                              <div className="grid grid-cols-2 gap-1.5">
                                <div>
                                  <label className="text-[10px] font-bold text-slate-700 dark:text-slate-300 block mb-0.5">
                                    Departamento *
                                  </label>
                                  {horusOptions && (horusOptions.departamentos?.length ?? 0) > 0 ? (
                                    <select
                                      value={builderForm.cp_cod_departamento}
                                      onChange={(e) =>
                                        setBuilderForm((p) => ({
                                          ...p,
                                          cp_cod_departamento: e.target.value,
                                        }))
                                      }
                                      className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-bold"
                                    >
                                      <option value="">-- Depto --</option>
                                      {(horusOptions.departamentos || []).map((d: any) => (
                                        <option
                                          key={d.cod_departamento}
                                          value={String(d.cod_departamento)}
                                        >
                                          {d.cod_departamento} - {d.desc_departamento || d.nom_departamento}
                                        </option>
                                      ))}
                                    </select>
                                  ) : (
                                    <input
                                      type="text"
                                      value={builderForm.cp_cod_departamento}
                                      onChange={(e) =>
                                        setBuilderForm((p) => ({
                                          ...p,
                                          cp_cod_departamento: e.target.value,
                                        }))
                                      }
                                      placeholder="COD_DEPARTAMENTO"
                                      className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-mono"
                                    />
                                  )}
                                </div>

                                <div>
                                  <label className="text-[10px] font-bold text-slate-700 dark:text-slate-300 block mb-0.5">
                                    Centro de Custo *
                                  </label>
                                  {horusOptions && (horusOptions.centros_custo?.length ?? 0) > 0 ? (
                                    <select
                                      value={builderForm.cp_cod_centro_custo}
                                      onChange={(e) => {
                                        const val = e.target.value;
                                        const ccObj = (horusOptions.centros_custo || []).find(
                                          (c) =>
                                            String(c.cod_centro_custo) === val &&
                                            (!builderForm.cp_cod_departamento ||
                                              String(c.cod_departamento) ===
                                                builderForm.cp_cod_departamento)
                                        );
                                        setBuilderForm((p) => ({
                                          ...p,
                                          cp_cod_centro_custo: val,
                                          cp_cod_departamento: ccObj
                                            ? String(ccObj.cod_departamento)
                                            : p.cp_cod_departamento,
                                        }));
                                      }}
                                      className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-bold"
                                    >
                                      <option value="">-- Centro Custo --</option>
                                      {(horusOptions.centros_custo || [])
                                        .filter(
                                          (c) =>
                                            !builderForm.cp_cod_departamento ||
                                            String(c.cod_departamento) ===
                                              builderForm.cp_cod_departamento
                                        )
                                        .map((c: any) => (
                                          <option
                                            key={`${c.cod_departamento}-${c.cod_centro_custo}`}
                                            value={String(c.cod_centro_custo)}
                                          >
                                            {c.cod_centro_custo} - {c.desc_centro_custo || c.nom_centro_custo}
                                          </option>
                                        ))}
                                    </select>
                                  ) : (
                                    <input
                                      type="text"
                                      value={builderForm.cp_cod_centro_custo}
                                      onChange={(e) =>
                                        setBuilderForm((p) => ({
                                          ...p,
                                          cp_cod_centro_custo: e.target.value,
                                        }))
                                      }
                                      placeholder="COD_CENTRO_CUSTO"
                                      className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-mono"
                                    />
                                  )}
                                </div>
                              </div>

                              {/* Grupo de Despesa e Despesa */}
                              <div className="grid grid-cols-2 gap-1.5">
                                <div>
                                  <label className="text-[10px] font-bold text-slate-700 dark:text-slate-300 block mb-0.5">
                                    Grupo de Despesa *
                                  </label>
                                  {horusOptions && (horusOptions.grupos_despesa?.length ?? 0) > 0 ? (
                                    <select
                                      value={builderForm.cp_cod_grup_desp}
                                      onChange={(e) =>
                                        setBuilderForm((p) => ({
                                          ...p,
                                          cp_cod_grup_desp: e.target.value,
                                        }))
                                      }
                                      className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-bold"
                                    >
                                      <option value="">-- Grupo Desp --</option>
                                      {(horusOptions.grupos_despesa || []).map((g: any) => (
                                        <option
                                          key={g.cod_grup_desp}
                                          value={String(g.cod_grup_desp)}
                                        >
                                          {g.cod_grup_desp} - {g.desc_grup_desp || g.nom_grup_desp}
                                        </option>
                                      ))}
                                    </select>
                                  ) : (
                                    <input
                                      type="text"
                                      value={builderForm.cp_cod_grup_desp}
                                      onChange={(e) =>
                                        setBuilderForm((p) => ({
                                          ...p,
                                          cp_cod_grup_desp: e.target.value,
                                        }))
                                      }
                                      placeholder="COD_GRUP_DESP"
                                      className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-mono"
                                    />
                                  )}
                                </div>

                                <div>
                                  <label className="text-[10px] font-bold text-slate-700 dark:text-slate-300 block mb-0.5">
                                    Despesa (Taxa/Tarifa) *
                                  </label>
                                  {horusOptions && (horusOptions.despesas?.length ?? 0) > 0 ? (
                                    <select
                                      value={builderForm.cp_cod_despesa}
                                      onChange={(e) => {
                                        const val = e.target.value;
                                        const dObj = (horusOptions.despesas || []).find(
                                          (d) =>
                                            String(d.cod_despesa) === val &&
                                            (!builderForm.cp_cod_grup_desp ||
                                              String(d.cod_grup_desp) ===
                                                builderForm.cp_cod_grup_desp)
                                        );
                                        setBuilderForm((p) => ({
                                          ...p,
                                          cp_cod_despesa: val,
                                          cp_cod_grup_desp: dObj
                                            ? String(dObj.cod_grup_desp)
                                            : p.cp_cod_grup_desp,
                                        }));
                                      }}
                                      className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-bold"
                                    >
                                      <option value="">-- Despesa --</option>
                                      {(horusOptions.despesas || [])
                                        .filter(
                                          (d) =>
                                            !builderForm.cp_cod_grup_desp ||
                                            String(d.cod_grup_desp) ===
                                              builderForm.cp_cod_grup_desp
                                        )
                                        .map((d: any) => (
                                          <option
                                            key={`${d.cod_grup_desp}-${d.cod_despesa}`}
                                            value={String(d.cod_despesa)}
                                          >
                                            {d.cod_despesa} - {d.desc_despesa || d.nom_despesa}
                                          </option>
                                        ))}
                                    </select>
                                  ) : (
                                    <input
                                      type="text"
                                      value={builderForm.cp_cod_despesa}
                                      onChange={(e) =>
                                        setBuilderForm((p) => ({
                                          ...p,
                                          cp_cod_despesa: e.target.value,
                                        }))
                                      }
                                      placeholder="COD_DESPESA"
                                      className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-mono"
                                    />
                                  )}
                                </div>
                              </div>
                            </div>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>

          {/* Footer */}
          <div className="px-4 py-2.5 bg-slate-100/90 dark:bg-slate-950 border-t border-slate-300 dark:border-slate-800 flex items-center justify-between gap-3 shrink-0">
            <div>
              {editingTemplateId && activeTemplate && !activeTemplate.is_system_preset && (
                <button
                  type="button"
                  onClick={() => handleDeleteTemplate(activeTemplate)}
                  className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold text-rose-600 hover:bg-rose-50 cursor-pointer"
                >
                  <Trash2 className="h-3.5 w-3.5" /> Excluir Modelo
                </button>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setShowBuilderModal(false);
                  setActiveMainTab('DESK');
                }}
                className="rounded-lg px-3.5 py-1.5 text-xs font-bold text-slate-600 dark:text-slate-400 hover:bg-slate-200/70 cursor-pointer"
              >
                Voltar à Mesa
              </button>
              <button
                type="button"
                onClick={handleSaveTemplate}
                disabled={savingTemplate}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 px-4 py-1.5 text-xs font-bold text-white shadow-2xs cursor-pointer"
              >
                {savingTemplate ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" /> Salvando...
                  </>
                ) : (
                  <>
                    <Save className="h-3.5 w-3.5" /> Salvar Modelo de Conciliação
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ─── MODAL COMPACTA EM 2 COLUNAS DE GERAÇÃO E ACOMPANHAMENTO DO BORDERÔ ─── */}
      <AnimatePresence>
        {showBorderoModal && activeTemplate && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/65 backdrop-blur-xs p-3 sm:p-4">
            <motion.div
              initial={{ opacity: 0, scale: 0.96 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.96 }}
              className="w-full max-w-4xl max-h-[92vh] flex flex-col rounded-2xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-2xl overflow-hidden"
            >
              <div className="bg-indigo-600 px-5 py-3.5 flex items-center justify-between text-white shrink-0">
                <div className="flex items-center gap-2.5">
                  <Building2 className="h-5 w-5" />
                  <div>
                    <h3 className="text-sm sm:text-base font-bold leading-tight">
                      {creatingBordero
                        ? `Gerando e Auditando Borderô no Horus ERP (${activeTemplate.short_name})`
                        : `Confirmar Borderô no Horus (${activeTemplate.short_name})`}
                    </h3>
                    <p className="text-[11px] text-indigo-100">
                      {creatingBordero
                        ? 'Transação SQL atômica em andamento — não feche esta janela'
                        : `Vínculo por ${activeTemplate.horus_match_field} • Revise os parâmetros e confirme`}
                    </p>
                  </div>
                </div>
                {!creatingBordero && (
                  <button
                    type="button"
                    onClick={() => setShowBorderoModal(false)}
                    className="text-white/80 hover:text-white text-sm font-bold px-2 py-1 rounded-lg hover:bg-white/10 cursor-pointer"
                  >
                    ✕
                  </button>
                )}
              </div>

              {creatingBordero && borderoProgress ? (
                <div className="p-6 space-y-5 overflow-y-auto">
                  <div className="rounded-xl border border-indigo-200 dark:border-indigo-800/70 bg-indigo-50/70 dark:bg-indigo-950/30 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                    <div className="flex items-center gap-3">
                      <div className="h-11 w-11 rounded-xl bg-indigo-600 text-white flex items-center justify-center shrink-0">
                        <Loader2 className="h-6 w-6 animate-spin" />
                      </div>
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-black uppercase tracking-wider text-indigo-700 dark:text-indigo-300">
                            {borderoProgress.phase}
                          </span>
                          {borderoProgress.bordero_number && (
                            <span className="rounded-md bg-emerald-600 text-white px-2 py-0.5 text-[11px] font-mono font-black">
                              BORDERÔ #{borderoProgress.bordero_number}
                            </span>
                          )}
                        </div>
                        <p className="text-sm font-bold text-slate-900 dark:text-white mt-0.5">
                          {borderoProgress.message}
                        </p>
                      </div>
                    </div>
                    <div className="text-right font-mono shrink-0">
                      <span className="text-2xl font-black text-indigo-600 dark:text-indigo-400">
                        {borderoProgress.percent}%
                      </span>
                      <span className="block text-[11px] text-slate-500">
                        Tempo: {borderoProgress.elapsed_seconds.toFixed(1)}s
                      </span>
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <div className="h-3 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                      <div
                        className="h-full bg-gradient-to-r from-indigo-600 via-violet-600 to-emerald-500 transition-all duration-300"
                        style={{ width: `${Math.max(5, Math.min(100, borderoProgress.percent))}%` }}
                      />
                    </div>
                    <div className="flex items-center justify-between text-[11px] font-mono text-slate-500">
                      <span>
                        Títulos processados: <b>{borderoProgress.processed_orders}</b> /{' '}
                        <b>{borderoProgress.total_orders}</b>
                      </span>
                      <span>
                        Lote SQL: <b>{borderoProgress.current_batch}</b> /{' '}
                        <b>{borderoProgress.total_batches}</b>
                      </span>
                    </div>
                  </div>
                </div>
              ) : (
                <div className="p-4 sm:p-5 overflow-y-auto space-y-4">
                  <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 px-4 py-3 border border-slate-200 dark:border-slate-700 flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="text-[10px] text-slate-500 uppercase font-bold tracking-wider">
                        Títulos Selecionados para o Borderô
                      </p>
                      <div className="flex flex-wrap items-baseline gap-2 mt-0.5">
                        <span className="text-base sm:text-lg font-extrabold text-slate-900 dark:text-white">
                          {selectedReleases.length} lançamentos em aberto
                        </span>
                        <span className="text-[11px] font-mono text-slate-500">
                          (Bruto: R$ {formatBRL(totalSelectedBrutoAmount)} • Taxas/Saídas:{' '}
                          {launchFeeAsExpense ? 'Contas a Pagar ' : '-'}R${' '}
                          {formatBRL(totalSelectedTaxaAmount)})
                        </span>
                      </div>
                    </div>
                    <div className="text-right">
                      <p className="text-[10px] text-slate-500 uppercase font-bold tracking-wider">
                        {launchFeeAsExpense
                          ? 'Valor Total (Bruto) a Baixar no Recebimento'
                          : 'Valor Líquido a Baixar no Borderô'}
                      </p>
                      <p className="text-xl sm:text-2xl font-black text-emerald-600 dark:text-emerald-400 font-mono">
                        R${' '}
                        {formatBRL(
                          launchFeeAsExpense ? totalSelectedBrutoAmount : totalSelectedAmount
                        )}
                      </p>
                      {launchFeeAsExpense && totalSelectedTaxaAmount > 0 && (
                        <p className="text-[10px] font-mono font-bold text-rose-600 dark:text-rose-400">
                          + Despesa Contas a Pagar ({cpFeePostingMode === 'UNIFIED' ? 'Unificada' : '1 a 1'}): R$ {formatBRL(totalSelectedTaxaAmount)}
                        </p>
                      )}
                    </div>
                  </div>

                  <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
                    <div className="lg:col-span-5 space-y-3">
                      {bankConfig && (
                        <div className="rounded-xl border border-slate-200 dark:border-slate-700 p-3 space-y-2">
                          <div className="flex items-center justify-between">
                            <p className="text-[11px] font-bold text-slate-600 dark:text-slate-400 uppercase">
                              Parâmetros Bancários (Horus)
                            </p>
                            <button
                              type="button"
                              onClick={() => {
                                setShowBorderoModal(false);
                                openBuilderModal(activeTemplate);
                              }}
                              className="text-[11px] font-bold text-indigo-600 hover:underline flex items-center gap-1 cursor-pointer"
                            >
                              <Settings className="h-3 w-3" /> Editar Modelo
                            </button>
                          </div>
                          <div className="grid grid-cols-3 gap-1.5 text-[11px]">
                            <div className="rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1.5">
                              <span className="text-slate-400 block text-[10px]">Emp / Filial</span>
                              <b className="font-mono">
                                {bankConfig.cod_empresa} / {selectedFilial || bankConfig.cod_filial}
                              </b>
                            </div>
                            <div className="rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1.5">
                              <span className="text-slate-400 block text-[10px]">COD_FORMA</span>
                              <b className="font-mono">{bankConfig.forma_pagto || 'NÃO DEF.'}</b>
                            </div>
                            <div className="rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1.5">
                              <span className="text-slate-400 block text-[10px]">COD_BANCO</span>
                              <b className="font-mono">{bankConfig.banco || 'NÃO DEF.'}</b>
                            </div>
                            <div className="rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1.5">
                              <span className="text-slate-400 block text-[10px]">COD_AGENCIA</span>
                              <b className="font-mono">{bankConfig.agencia || 'NÃO DEF.'}</b>
                            </div>
                            <div className="rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1.5">
                              <span className="text-slate-400 block text-[10px]">COD_CONTAC</span>
                              <b className="font-mono">{bankConfig.conta || 'NÃO DEF.'}</b>
                            </div>
                            <div className="rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1.5">
                              <span className="text-slate-400 block text-[10px]">CARTEIRA</span>
                              <b className="font-mono">{bankConfig.carteira || '—'}</b>
                            </div>
                          </div>
                        </div>
                      )}

                      {/* 4ª Opção no Modal de Confirmação do Borderô */}
                      <div className="rounded-xl border border-emerald-200 dark:border-emerald-900/60 bg-emerald-50/40 dark:bg-emerald-950/20 p-3 space-y-2">
                        <div className="flex items-center justify-between gap-2.5">
                          <div className="text-xs">
                            <span className="font-extrabold text-slate-900 dark:text-white block text-[11px]">
                              4ª Opção: Baixar Valor Total (Bruto) + Lançar Taxa em Despesas (CP)
                            </span>
                            <span className="text-[10px] text-slate-500 dark:text-slate-400 block mt-0.5 leading-snug">
                              Baixa o valor bruto da venda (R$ {formatBRL(totalSelectedBrutoAmount)}) no Contas a Receber e lança a taxa (R$ {formatBRL(totalSelectedTaxaAmount)}) no Contas a Pagar.
                            </span>
                          </div>
                          <div className="flex items-center gap-1 shrink-0">
                            <button
                              type="button"
                              onClick={() => setLaunchFeeAsExpense(true)}
                              className={`px-2.5 py-1 rounded-lg text-[11px] font-extrabold transition-all cursor-pointer ${
                                launchFeeAsExpense
                                  ? 'bg-emerald-600 text-white shadow-2xs'
                                  : 'bg-white dark:bg-slate-800 text-slate-500 border border-slate-200 dark:border-slate-700'
                              }`}
                            >
                              SIM
                            </button>
                            <button
                              type="button"
                              onClick={() => setLaunchFeeAsExpense(false)}
                              className={`px-2.5 py-1 rounded-lg text-[11px] font-extrabold transition-all cursor-pointer ${
                                !launchFeeAsExpense
                                  ? 'bg-slate-800 text-white dark:bg-slate-700 shadow-2xs'
                                  : 'bg-white dark:bg-slate-800 text-slate-500 border border-slate-200 dark:border-slate-700'
                              }`}
                            >
                              NÃO
                            </button>
                          </div>
                        </div>

                        {launchFeeAsExpense && (
                          <div className="pt-2 border-t border-emerald-200/70 dark:border-emerald-800/50 space-y-2 text-[11px]">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-bold text-emerald-900 dark:text-emerald-300">
                                Modo da Despesa no CP:
                              </span>
                              <div className="flex items-center gap-1">
                                <button
                                  type="button"
                                  onClick={() => setCpFeePostingMode('UNIFIED')}
                                  className={`px-2 py-0.5 rounded-md text-[10px] font-extrabold cursor-pointer ${
                                    cpFeePostingMode === 'UNIFIED'
                                      ? 'bg-indigo-600 text-white'
                                      : 'bg-white dark:bg-slate-800 text-slate-600 border border-slate-200 dark:border-slate-700'
                                  }`}
                                >
                                  Única Unificada
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setCpFeePostingMode('INDIVIDUAL')}
                                  className={`px-2 py-0.5 rounded-md text-[10px] font-extrabold cursor-pointer ${
                                    cpFeePostingMode === 'INDIVIDUAL'
                                      ? 'bg-indigo-600 text-white'
                                      : 'bg-white dark:bg-slate-800 text-slate-600 border border-slate-200 dark:border-slate-700'
                                  }`}
                                >
                                  Uma a Uma (1/Pedido)
                                </button>
                              </div>
                            </div>
                          </div>
                        )}
                      </div>
                    </div>

                    <div className="lg:col-span-7 space-y-2">
                      <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 uppercase block">
                        Regra de Data de Pagamento &amp; Baixa no Horus ERP
                      </label>
                      {[
                        {
                          mode: 'CHANNEL_DATE',
                          title: `1. Usar Data de Pagamento da Planilha (${activeTemplate.channel_label})`,
                          desc: 'Gera o Borderô pago (PG) e grava em cada lançamento a data da planilha.',
                        },
                        {
                          mode: 'SPECIFIC_DATE',
                          title: '2. Usar Borderô e Pagar com uma Data Específica',
                          desc: 'Gera o Borderô pago (PG) com uma única data escolhida.',
                        },
                        {
                          mode: 'BORDERO_OPEN',
                          title: '3. Apenas Gerar Borderô em Aberto (Sem Pagar no Horus)',
                          desc: 'Cria o Borderô com status AP mantendo os títulos em aberto (AB).',
                        },
                      ].map((opt) => (
                        <div
                          key={opt.mode}
                          onClick={() => setPaymentDateMode(opt.mode as any)}
                          className={`w-full text-left rounded-xl border p-3 transition-all cursor-pointer ${
                            paymentDateMode === opt.mode
                              ? 'border-indigo-500 bg-indigo-50/70 dark:bg-indigo-950/30 ring-1 ring-indigo-500'
                              : 'border-slate-200 dark:border-slate-700'
                          }`}
                        >
                          <span className="font-extrabold text-xs text-slate-900 dark:text-white block">
                            {opt.title}
                          </span>
                          <span className="text-[11px] text-slate-500 block mt-0.5">
                            {opt.desc}
                          </span>
                          {opt.mode === 'SPECIFIC_DATE' && paymentDateMode === 'SPECIFIC_DATE' && (
                            <div
                              className="mt-2 flex items-center gap-2"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <input
                                type="date"
                                value={specificPaymentDate}
                                onChange={(e) => setSpecificPaymentDate(e.target.value)}
                                className="rounded-lg border border-indigo-300 px-2.5 py-1 text-xs font-mono font-bold"
                              />
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}

              <div className="px-5 py-3 bg-slate-50 dark:bg-slate-800/80 border-t border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3 shrink-0">
                <div className="flex items-center gap-2 text-[11px] text-slate-500">
                  <ShieldCheck className="h-4 w-4 text-emerald-600 shrink-0" />
                  <span>
                    Verifica status <code>AB</code> antes de gravar e salva cópia no Histórico do Cronuz.
                  </span>
                </div>
                <div className="flex items-center gap-2.5">
                  <button
                    type="button"
                    onClick={() => setShowBorderoModal(false)}
                    disabled={creatingBordero}
                    className="rounded-xl px-4 py-2 text-xs font-bold text-slate-600 hover:bg-slate-200/70 cursor-pointer"
                  >
                    Cancelar
                  </button>
                  <button
                    type="button"
                    onClick={handleConfirmBordero}
                    disabled={creatingBordero || Boolean(bankConfig && !bankConfig.is_configured)}
                    className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 px-5 py-2 text-xs font-bold text-white shadow-md cursor-pointer"
                  >
                    {creatingBordero ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        Gerando Borderô ({borderoProgress?.percent ?? 0}%)...
                      </>
                    ) : (
                      <>
                        <CheckCircle2 className="h-4 w-4" />
                        Confirmar e Gerar Borderô (R${' '}
                        {formatBRL(
                          launchFeeAsExpense ? totalSelectedBrutoAmount : totalSelectedAmount
                        )}
                        )
                      </>
                    )}
                  </button>
                </div>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* ABA 2: HISTÓRICO DE BORDERÔS (DATASHEET INLINE COM OPÇÃO DE ESTORNO)  */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {(activeMainTab === 'HISTORY' || showHistoryModal) && (
        <div className="rounded-xl border border-slate-300 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xs overflow-hidden flex flex-col">
          {/* Cabeçalho Estilo Datasheet Compras */}
          <div className="bg-slate-100/90 dark:bg-slate-950 border-b border-slate-300 dark:border-slate-800 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setShowHistoryModal(false);
                  setSelectedClosingDetail(null);
                  setActiveMainTab('DESK');
                }}
                className="px-2.5 py-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 font-bold text-[11px] text-slate-700 dark:text-slate-300 hover:bg-slate-50 cursor-pointer"
              >
                ← Voltar à Mesa
              </button>
              <History className="h-4 w-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
              <div>
                <h3 className="text-xs font-extrabold text-slate-900 dark:text-white uppercase tracking-wider">
                  Histórico de Fechamentos &amp; Borderôs Gerados no Cronuz B2B
                </h3>
                <p className="text-[10px] text-slate-500">
                  Auditoria permanente dos borderôs gerados no Horus com opção de exportação e estorno seguro
                </p>
              </div>
            </div>

            <button
              type="button"
              onClick={loadClosingsList}
              disabled={loadingClosings}
              className="inline-flex items-center gap-1 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 hover:bg-slate-50 px-2.5 py-1 text-[11px] font-bold text-slate-700 dark:text-slate-200 cursor-pointer"
            >
              <RefreshCw className={`h-3 w-3 ${loadingClosings ? 'animate-spin' : ''}`} />
              Atualizar Lista
            </button>
          </div>

          <div className="p-3.5 space-y-3 text-xs">
            {selectedClosingDetail ? (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-slate-200 dark:border-slate-800">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setSelectedClosingDetail(null)}
                      className="px-2.5 py-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-100 dark:bg-slate-800 font-bold text-[11px] text-slate-700 dark:text-slate-300 cursor-pointer"
                    >
                      ← Todos os Borderôs
                    </button>
                    <div>
                      <span className="font-extrabold text-xs text-slate-900 dark:text-white">
                        Borderô Horus #{selectedClosingDetail.cod_bordero} •{' '}
                        {selectedClosingDetail.profile_name}
                      </span>
                      <span className="block text-[10px] text-slate-500">
                        Gerado em {selectedClosingDetail.created_at} por{' '}
                        {selectedClosingDetail.created_by_name} • Banco{' '}
                        {selectedClosingDetail.banco} / Ag {selectedClosingDetail.agencia} / CC{' '}
                        {selectedClosingDetail.conta} (Forma {selectedClosingDetail.forma_pagto})
                      </span>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => handleRevertClosingBordero(selectedClosingDetail)}
                      disabled={revertingClosingId === selectedClosingDetail.id}
                      className="px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 disabled:opacity-50 text-white text-[11px] font-extrabold flex items-center gap-1.5 cursor-pointer shadow-2xs"
                    >
                      {revertingClosingId === selectedClosingDetail.id ? (
                        <>
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          Estornando no Horus...
                        </>
                      ) : (
                        <>
                          <RefreshCw className="h-3.5 w-3.5" />
                          Desfazer / Estornar Borderô no Horus
                        </>
                      )}
                    </button>
                    <button
                      type="button"
                      onClick={() => exportClosingDetailToCsv(selectedClosingDetail)}
                      className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-extrabold flex items-center gap-1.5 cursor-pointer shadow-2xs"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Exportar Fechamento (Excel/CSV)
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                  <div className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-800 bg-slate-50 dark:bg-slate-950">
                    <span className="text-[10px] font-bold uppercase text-slate-500 block">
                      Títulos Conciliados
                    </span>
                    <b className="text-sm font-mono text-slate-900 dark:text-white">
                      {selectedClosingDetail.total_titles}
                    </b>
                  </div>
                  <div className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-800 bg-slate-50 dark:bg-slate-950">
                    <span className="text-[10px] font-bold uppercase text-slate-500 block">
                      Valor Bruto Títulos
                    </span>
                    <b className="text-sm font-mono text-slate-900 dark:text-white">
                      R$ {formatBRL(selectedClosingDetail.valor_bruto_total)}
                    </b>
                  </div>
                  <div className="px-3 py-2 rounded-xl border border-purple-300 dark:border-purple-900/50 bg-purple-50/40 dark:bg-purple-950/20">
                    <span className="text-[10px] font-bold uppercase text-purple-700 block">
                      Taxas / Tarifas
                    </span>
                    <b className="text-sm font-mono text-purple-700 dark:text-purple-300">
                      -R$ {formatBRL(selectedClosingDetail.valor_taxa_total)}
                    </b>
                  </div>
                  <div className="px-3 py-2 rounded-xl border border-emerald-300 dark:border-emerald-900/50 bg-emerald-50/40 dark:bg-emerald-950/20">
                    <span className="text-[10px] font-bold uppercase text-emerald-700 block">
                      Valor Baixado no Borderô
                    </span>
                    <b className="text-sm font-mono text-emerald-700 dark:text-emerald-300">
                      R$ {formatBRL(selectedClosingDetail.valor_liquido_bordero)}
                    </b>
                  </div>
                </div>

                <div className="overflow-x-auto max-h-[460px] rounded-xl border border-slate-300 dark:border-slate-800">
                  <table className="w-full text-left border-collapse text-[11px]">
                    <thead className="sticky top-0 bg-slate-100 dark:bg-slate-800 text-[10px] font-bold uppercase text-slate-600 dark:text-slate-300 border-b border-slate-300 dark:border-slate-700">
                      <tr className="divide-x divide-slate-200 dark:divide-slate-700">
                        <th className="py-2 px-2.5">Pedido / Chave</th>
                        <th className="py-2 px-2.5">Pedido Tray</th>
                        <th className="py-2 px-2.5">Ped. Horus</th>
                        <th className="py-2 px-2.5">Lanç.</th>
                        <th className="py-2 px-2.5">NF</th>
                        <th className="py-2 px-2.5">Cliente</th>
                        <th className="py-2 px-2.5 text-right">Bruto</th>
                        <th className="py-2 px-2.5 text-right">Taxa</th>
                        <th className="py-2 px-2.5 text-right">Líq. Baixado</th>
                        <th className="py-2 px-2.5 text-right">Créd. Maior</th>
                        <th className="py-2 px-2.5">Data Pagto</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200 dark:divide-slate-800 font-mono text-[11px]">
                      {(selectedClosingDetail.items || []).map((it: any, i: number) => (
                        <tr
                          key={i}
                          className={`divide-x divide-slate-200/60 dark:divide-slate-800/60 ${
                            i % 2 === 1 ? 'bg-slate-50/60 dark:bg-slate-900/40' : ''
                          } hover:bg-indigo-50/40 dark:hover:bg-slate-800/40`}
                        >
                          <td className="py-1.5 px-2.5 font-bold">
                            {it.pedido_canal || it.pedido_web}
                          </td>
                          <td className="py-1.5 px-2.5 text-violet-700 dark:text-violet-300">
                            {it.pedido_tray ? `#${it.pedido_tray}` : '—'}
                          </td>
                          <td className="py-1.5 px-2.5 text-indigo-700 dark:text-indigo-300">
                            {it.cod_ped_venda ? `#${it.cod_ped_venda}` : '—'}
                          </td>
                          <td className="py-1.5 px-2.5">#{it.nro_lancamento}</td>
                          <td className="py-1.5 px-2.5">{it.nro_nota_fiscal || '—'}</td>
                          <td className="py-1.5 px-2.5 font-sans max-w-[180px] truncate">
                            {it.cliente_nome || '—'}
                          </td>
                          <td className="py-1.5 px-2.5 text-right">
                            R$ {formatBRL(it.valor_bruto)}
                          </td>
                          <td className="py-1.5 px-2.5 text-right text-purple-600">
                            {(it.taxa || 0) > 0 ? `-R$ ${formatBRL(it.taxa)}` : '—'}
                          </td>
                          <td className="py-1.5 px-2.5 text-right font-bold text-emerald-700 dark:text-emerald-400">
                            R$ {formatBRL(it.valor_liquido)}
                          </td>
                          <td className="py-1.5 px-2.5 text-right text-amber-700 dark:text-amber-400">
                            {(it.valor_credito_maior || 0) > 0
                              ? `+R$ ${formatBRL(it.valor_credito_maior)} (#${
                                  it.novo_lancamento_credito_maior || 'AB'
                                })`
                              : '—'}
                          </td>
                          <td className="py-1.5 px-2.5">{it.data_pagamento || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : loadingClosings || loadingClosingDetail ? (
              <div className="py-10 flex items-center justify-center gap-2 text-slate-500">
                <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
                <span>Carregando histórico de fechamentos...</span>
              </div>
            ) : closingsList.length === 0 ? (
              <p className="text-center py-10 text-xs text-slate-400">
                Nenhum fechamento registrado até o momento.
              </p>
            ) : (
              <div className="overflow-x-auto rounded-xl border border-slate-300 dark:border-slate-800">
                <table className="w-full text-left border-collapse text-[11px]">
                  <thead className="bg-slate-100 dark:bg-slate-800 text-[10px] font-bold uppercase text-slate-600 dark:text-slate-300 border-b border-slate-300 dark:border-slate-700">
                    <tr className="divide-x divide-slate-200 dark:divide-slate-700">
                      <th className="py-2 px-2.5">Borderô Horus</th>
                      <th className="py-2 px-2.5">Data / Hora</th>
                      <th className="py-2 px-2.5">Modelo</th>
                      <th className="py-2 px-2.5 text-center">Títulos</th>
                      <th className="py-2 px-2.5 text-right">Bruto</th>
                      <th className="py-2 px-2.5 text-right">Taxas</th>
                      <th className="py-2 px-2.5 text-right">Líq. Baixado</th>
                      <th className="py-2 px-2.5 text-right">Ações</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                    {closingsList.map((c, idx) => (
                      <tr
                        key={c.id}
                        className={`divide-x divide-slate-200/60 dark:divide-slate-800/60 transition-colors ${
                          idx % 2 === 1 ? 'bg-slate-50/60 dark:bg-slate-900/40' : ''
                        } hover:bg-indigo-50/40 dark:hover:bg-slate-800/40`}
                      >
                        <td className="py-1.5 px-2.5 font-mono font-extrabold text-indigo-700 dark:text-indigo-300">
                          #{c.cod_bordero || c.bordero_number}{' '}
                          <span className="text-[9px] px-1.5 py-0.2 rounded bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 ml-1">
                            {c.sta_bordero || 'PG'}
                          </span>
                        </td>
                        <td className="py-1.5 px-2.5 font-mono text-slate-500">
                          {c.created_at_br || c.created_at}
                        </td>
                        <td className="py-1.5 px-2.5 font-bold text-slate-800 dark:text-slate-200">
                          {c.profile_name || c.profile_code}
                        </td>
                        <td className="py-1.5 px-2.5 text-center font-mono font-bold">
                          {c.total_titles}
                        </td>
                        <td className="py-1.5 px-2.5 text-right font-mono">
                          R$ {formatBRL(c.valor_bruto_total ?? c.total_net_bordero)}
                        </td>
                        <td className="py-1.5 px-2.5 text-right font-mono text-purple-600">
                          -R$ {formatBRL(c.valor_taxa_total ?? 0)}
                        </td>
                        <td className="py-1.5 px-2.5 text-right font-mono font-extrabold text-emerald-700 dark:text-emerald-400">
                          R$ {formatBRL(c.valor_liquido_bordero ?? c.total_net_bordero)}
                        </td>
                        <td className="py-1.5 px-2.5 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => handleInspectClosingDetail(c.id)}
                              className="px-2 py-1 rounded-md bg-indigo-50 hover:bg-indigo-100 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 font-bold text-[10px] cursor-pointer"
                            >
                              Consultar Itens
                            </button>
                            <button
                              type="button"
                              onClick={() => handleRevertClosingBordero(c)}
                              disabled={revertingClosingId === c.id}
                              className="px-2 py-1 rounded-md bg-rose-50 hover:bg-rose-100 dark:bg-rose-950/60 text-rose-700 dark:text-rose-300 border border-rose-200 dark:border-rose-800 font-bold text-[10px] cursor-pointer disabled:opacity-50"
                              title="Voltar títulos para Aberto (AB) e remover do fechamento bancário no Horus"
                            >
                              {revertingClosingId === c.id ? 'Estornando...' : 'Desfazer'}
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
        </div>
      )}
    </div>
  );
}
